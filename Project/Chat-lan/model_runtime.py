"""Start one local llama-server instance for the selected GGUF file."""
from contextlib import closing
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
from threading import Lock
from time import monotonic
from typing import NamedTuple

from common_config import CONFIG_DIR
from runtime_bundle import RuntimeUnavailable, resolve_runtime


class ModelError(RuntimeError):
    pass


class ToolsUnavailable(ModelError):
    pass


class ToolRequest(NamedTuple):
    name: str
    arguments: str


SHARD = re.compile(r'-(\d{5})-of-\d{5}\.gguf$', re.IGNORECASE)


def list_models(config):
    root = Path(config['models_folder']).expanduser() if config['models_folder'] else CONFIG_DIR / 'chatlan_catalog' / 'models'
    if not root.is_absolute():
        root = CONFIG_DIR / root
    try:
        entries = sorted(root.iterdir(), key=lambda entry: entry.name.casefold())
    except OSError:
        return {}
    models = {}
    for entry in entries:
        shard = SHARD.search(entry.name)
        if (entry.suffix.lower() != '.gguf' or entry.name.lower().startswith('mmproj-') or entry.is_symlink()
                or shard and shard[1] != '00001'
                or not entry.is_file() or len(entry.name) > 255 or any(ord(char) < 32 for char in entry.name)):
            continue
        try:
            with entry.open('rb') as file:
                if file.read(4) == b'GGUF':
                    models[entry.name] = entry
        except OSError:
            continue
    return models


class LocalModel:
    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.signature = None
        self.port = None
        self.api_key = None

    def _stop(self):
        process = self.process
        self.process = self.signature = None
        if process is None or process.poll() is not None:
            return
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=2)

    def close(self):
        with self.lock:
            self._stop()

    def activate(self, model, config, stop):
        try:
            executable, environment = resolve_runtime(config)
        except RuntimeUnavailable as error:
            raise ModelError(str(error)) from error
        stat = model.stat()
        signature = (str(model), stat.st_size, stat.st_mtime_ns, executable, config['context_tokens'],
                     config['gpu_layers'], tuple(config['devices']), tuple(config['gpu_split']))
        with self.lock:
            if stop.is_set():
                return
            if self.signature == signature and self.process is not None and self.process.poll() is None:
                return
            self._stop()
            with closing(socket.socket()) as reserved:
                reserved.bind(('127.0.0.1', 0))
                self.port = reserved.getsockname()[1]
            self.api_key = secrets.token_urlsafe(32)
            args = [str(executable), '--model', str(model), '--host', '127.0.0.1', '--port', str(self.port),
                    '--api-key', self.api_key, '--ctx-size', str(config['context_tokens']), '--parallel', '1',
                    '--n-gpu-layers', str(config['gpu_layers']), '--no-webui', '--jinja']
            if config['devices']:
                args.extend(['--device', ','.join(config['devices'])])
            if config['gpu_split']:
                args.extend(['--split-mode', 'layer', '--tensor-split', ','.join(map(str, config['gpu_split']))])
            try:
                process = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL, cwd=executable.parent, env=environment,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            except OSError as error:
                if getattr(error, 'winerror', None) == 1260:
                    raise ModelError('Запуск llama-server заблокирован политикой Windows.') from error
                raise ModelError('Не удалось запустить llama-server.') from error
            self.process = process

        deadline = monotonic() + 120
        while monotonic() < deadline and not stop.is_set():
            if process.poll() is not None:
                raise ModelError('llama-server завершился при загрузке модели. Проверь файл и настройки GPU.')
            try:
                with closing(HTTPConnection('127.0.0.1', self.port, timeout=1)) as conn:
                    conn.request('GET', '/health', headers={'Authorization': f'Bearer {self.api_key}'})
                    with conn.getresponse() as response:
                        if response.status == 200:
                            with self.lock:
                                if not stop.is_set() and self.process is process:
                                    self.signature = signature
                            return
            except (OSError, HTTPException):
                pass
            stop.wait(0.2)
        if not stop.is_set():
            self.close()
            raise ModelError('Модель не загрузилась за 120 секунд.')

    def generate(self, messages, max_tokens, stop, *, temperature=0.6, tools=()):
        if stop.is_set():
            return
        request = {'messages': messages, 'max_tokens': max_tokens, 'temperature': temperature, 'stream': True}
        if tools:
            request.update(tools=list(tools), tool_choice='auto')
        data = json.dumps(request, ensure_ascii=False).encode()
        calls = {}
        with closing(HTTPConnection('127.0.0.1', self.port, timeout=120)) as conn:
            conn.request('POST', '/v1/chat/completions', data, headers={
                'Content-Type': 'application/json', 'Authorization': f'Bearer {self.api_key}'})
            with conn.getresponse() as response:
                if response.status != 200:
                    if response.status in {400, 422} and tools:
                        raise ToolsUnavailable('Выбранная модель не приняла веб-инструмент.')
                    raise ModelError('Модель отклонила запрос. Проверь размер контекста и совместимость GGUF.')
                while not stop.is_set():
                    line = response.readline(262144)
                    if not line:
                        break
                    if not line.startswith(b'data:'):
                        continue
                    payload = line[5:].strip()
                    if payload == b'[DONE]':
                        for name, arguments in calls.values():
                            if name and arguments:
                                yield ToolRequest(name, arguments)
                        return
                    packet = json.loads(payload)
                    if packet.get('error'):
                        raise ModelError('Движок вернул ошибку генерации.')
                    for choice in packet.get('choices', []):
                        delta = choice.get('delta', {})
                        content = delta.get('content')
                        if isinstance(content, str) and content:
                            yield content
                        if not tools:
                            continue
                        for call in delta.get('tool_calls', []):
                            index = call.get('index', 0)
                            if index not in (0, 1):
                                continue
                            current = calls.setdefault(index, ['', ''])
                            function = call.get('function') or {}
                            current[0] = (current[0] + (function.get('name') or ''))[:64]
                            current[1] = (current[1] + (function.get('arguments') or ''))[:4096]
                if not stop.is_set():
                    raise ModelError('Ответ модели оборвался.')
