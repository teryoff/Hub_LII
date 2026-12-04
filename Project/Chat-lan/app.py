import atexit
import json
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
from threading import Event, Lock
from time import monotonic
from http.client import HTTPException

from flask import Flask, Response, g, jsonify, render_template, request

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'Common'))
from audit_logging import install_flask_action_logging, log_event, log_service_started
from common_config import get_service_port, get_service_title, install_flask_error_logging, load_named_config
from service_auth import install_service_auth
from service_links import install_service_links
from chat_storage import ChatQuotaExceeded, ChatStore
from chat_files import message_with_files, uploaded_files
from model_runtime import LocalModel, ModelError, ToolRequest, ToolsUnavailable, list_models
from runtime_bundle import RuntimeUnavailable, resolve_runtime
from skills.context_summary import SYSTEM_PROMPT_FILE, build_context
from skills import weather, web_search

SERVICE_ID = 'chatlan'
CHAT_ID = re.compile('[0-9a-f]{32}')
app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 128 * 1024
install_service_auth(app, SERVICE_ID)
install_service_links(app)
install_flask_error_logging(app, SERVICE_ID)
install_flask_action_logging(app, SERVICE_ID)

store = ChatStore()
try:
    with SYSTEM_PROMPT_FILE.open('x', encoding='utf-8'):
        pass
except FileExistsError:
    pass
runtime = LocalModel()
atexit.register(runtime.close)
turn_lock = Lock()
active_turn = None


@app.get('/')
def index():
    return render_template('index.html', page_title=get_service_title(SERVICE_ID),
                           web_search_available=load_named_config(SERVICE_ID)['web_search'])


@app.errorhandler(404)
def not_found(_):
    if request.path.startswith('/api/'):
        return jsonify(error='Диалог не найден'), 404
    return render_template('404.html', page_title=get_service_title('chatlan_404')), 404


@app.get('/api/chats')
def chats():
    config = load_named_config(SERVICE_ID)
    models = list_models(config)
    return jsonify(chats=store.chats(g.account['user_id']), models=list(models),
                   default_model=config['default_model'] if config['default_model'] in models else next(iter(models), ''))


@app.route('/api/chats/<chat>', methods=['GET', 'DELETE'])
def chat_detail(chat):
    owner = g.account['user_id']
    if request.method == 'DELETE':
        with turn_lock:
            if active_turn and active_turn['chat'] == chat and active_turn['owner'] == owner:
                return jsonify(error='Сначала останови ответ.'), 409
            deleted = store.delete(owner, chat)
        if not deleted:
            return jsonify(error='Диалог не найден'), 404
        log_event(SERVICE_ID, 'CHAT_DELETED', f'chat_id={chat} actor={owner}', request.remote_addr)
        return '', 204
    before = request.args.get('before', type=int, default=2**63-1)
    result = store.page(owner, chat, min(max(before, 0), 2**63-1))
    return jsonify(result) if result is not None else (jsonify(error='Диалог не найден'), 404)


def event(kind, **values):
    return json.dumps({'event': kind, **values}, ensure_ascii=False) + '\n'


def answer_stream(chat, draft, config, stop, search_text, weather_place):
    if weather_place:
        yield 'searching', ''
        try:
            answer = weather.current_conditions(weather_place, stop)
        except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
            answer = 'Не удалось получить погоду из Open-Meteo. Попробуй ещё раз чуть позже.'
        if not stop.is_set():
            yield 'delta', answer
        return
    limit = config['response_tokens']
    prompt = build_context(store, runtime, chat, draft, config, stop)
    if not search_text:
        for part in runtime.generate(prompt, limit, stop):
            yield 'delta', part
        return

    tool_prompt = [
        {'role': 'system', 'content': web_search.POLICY},
        {'role': 'user', 'content': search_text},
    ]
    search_request = None
    started = False
    try:
        for part in runtime.generate(tool_prompt, limit, stop, tools=(web_search.TOOL,)):
            if isinstance(part, ToolRequest):
                if search_request is None and part.name == web_search.TOOL_NAME:
                    search_request = part
            else:
                started = True
                yield 'delta', part
    except ToolsUnavailable:
        for part in runtime.generate(prompt, limit, stop):
            yield 'delta', part
        return
    if search_request is None or stop.is_set():
        return

    yield 'searching', ''
    try:
        results = web_search.search(search_request.arguments)
    except web_search.SearchError as error:
        if not stop.is_set():
            yield 'delta', ('\n\n' if started else '') + str(error)
        return
    if stop.is_set():
        return
    if started:
        yield 'delta', '\n\n'
    researched = build_context(store, runtime, chat, draft, config, stop, extra_system=web_search.evidence(results))
    for part in runtime.generate(researched, limit, stop):
        yield 'delta', part
    if not stop.is_set():
        yield 'delta', web_search.source_links(results)


def generate(owner, chat, turn, model, message, attachments, models, config, search_text, weather_place):
    global active_turn
    stop = Event()
    with turn_lock:
        busy = active_turn is not None
        if not busy:
            active_turn = {'owner': owner, 'chat': chat, 'id': turn, 'stop': stop, 'uses_model': not weather_place}
    if busy:
        yield event('error', message='Модель сейчас отвечает. Попробуй ещё раз чуть позже.')
        return

    draft = None
    answer = ''
    state = 'stopped'
    error = None
    phase = 'history'
    try:
        with turn_lock:
            started = store.begin(owner, chat, model, message, attachments)
            if started is not None:
                chat, draft = started
                active_turn['chat'] = chat
        if started is None:
            yield event('error', message='Диалог не найден.')
            return
        yield event('started', chat=chat, text=message)
        if not weather_place:
            phase = 'model_start'
            runtime.activate(models[model], config, stop)
        phase = 'generation'
        if not stop.is_set():
            last_checkpoint = monotonic()
            for kind, part in answer_stream(chat, draft, config, stop, search_text, weather_place):
                if kind == 'searching':
                    yield event('searching')
                    continue
                if len(answer) + len(part) > 65536:
                    raise ModelError('Ответ модели превысил допустимый размер.')
                answer += part
                if monotonic() - last_checkpoint >= 1:
                    store.save_answer(draft, answer, 'streaming')
                    last_checkpoint = monotonic()
                yield event('delta', text=part)
        if not stop.is_set():
            if not answer.strip():
                raise ModelError('Модель вернула пустой ответ.')
            state = 'done'
    except (ModelError, OSError, ValueError, HTTPException, sqlite3.Error) as exc:
        if not stop.is_set():
            state = 'error'
            error = str(exc) if isinstance(exc, (ModelError, ChatQuotaExceeded)) else 'Не удалось получить ответ модели.'
            log_event(SERVICE_ID, 'CHAT_GENERATION_FAILED', f'phase={phase} exception={type(exc).__name__} level=ERROR')
    finally:
        try:
            if draft is not None:
                store.save_answer(draft, answer, state)
        finally:
            with turn_lock:
                active_turn = None
    if error:
        yield event('error', message=error)
    else:
        yield event('done', state=state)


@app.post('/api/chats/generate')
def stream_chat():
    attachments = []
    if request.mimetype == 'multipart/form-data':
        payload = request.form
        try:
            attachments = uploaded_files(request.files.getlist('files'))
        except ValueError as error:
            return jsonify(error=str(error)), 400
    else:
        payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify(error='Некорректное сообщение'), 400
    chat, turn, model, message = (payload.get(key) for key in ('chat', 'turn', 'model', 'message'))
    chat = None if chat == '' else chat
    if (chat is not None and (not isinstance(chat, str) or not CHAT_ID.fullmatch(chat))
            or not isinstance(turn, str) or not CHAT_ID.fullmatch(turn)
            or not isinstance(message, str) or not (message.strip() or attachments)
            or not isinstance(model, str) or any(0xd800 <= ord(char) <= 0xdfff for char in message)):
        return jsonify(error='Некорректное или слишком длинное сообщение'), 400
    user_message = message
    message = message_with_files(message, attachments)
    if len(message.encode('utf-8')) > 32768:
        return jsonify(error='Сообщение вместе с файлами должно занимать до 32 КБ.'), 400
    config = load_named_config(SERVICE_ID)
    models = list_models(config)
    if model not in models:
        return jsonify(error='Выбранная модель недоступна'), 400
    requested_search = payload.get('web_search') == 'true' if request.mimetype == 'multipart/form-data' else payload.get('web_search') is True
    search_text = user_message.strip() if config['web_search'] and requested_search else ''
    weather_place = weather.current_location(search_text) if search_text else None
    return Response(generate(g.account['user_id'], chat, turn, model, message, attachments, models, config,
                             search_text, weather_place),
                    mimetype='application/x-ndjson', headers={'X-Accel-Buffering': 'no', 'Cache-Control': 'no-transform'})


@app.post('/api/chats/stop/<turn>')
def stop_chat(turn):
    with turn_lock:
        if active_turn and active_turn['owner'] == g.account['user_id'] and active_turn['id'] == turn:
            active_turn['stop'].set()
            if active_turn['uses_model']:
                runtime.close()
    return '', 204


def serve(host='0.0.0.0'):
    def stop_service(signum, frame):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop_service)
    config = load_named_config(SERVICE_ID)
    try:
        resolve_runtime(config)
    except RuntimeUnavailable as error:
        app.logger.warning('ChatLAN: %s', error)
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, host, port)
    app.run(host=host, port=port, debug=False, threaded=True)


if __name__ == '__main__':
    serve()
