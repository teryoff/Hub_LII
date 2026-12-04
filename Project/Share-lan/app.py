import sys
import unicodedata
from flask import Flask
from flask import abort
from flask import g
from flask import render_template
from flask import send_file
from pathlib import Path
from datetime import datetime
from flask import request
from flask import jsonify
from threading import BoundedSemaphore
from time import time
from werkzeug.exceptions import RequestEntityTooLarge

sys.path.append(
    str(
        Path(__file__).resolve().parents[2]
        / "Common"
    )
)

from common_config import get_service_port
from service_links import install_service_links
from share_access import install_share_access
from share_download_feedback import install_download_feedback
from share_storage import ArchiveSpaceError, directory_archive, is_link, share_path
from share_quota import QuotaExceeded, save_upload, storage_lock, upload_body_limit
from common_config import get_service_config
from share_trash import TrashError, move_to_trash, remove_permanently
from service_folders import resolve_folder
from common_config import get_service_title
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_service_started

app = Flask(__name__)
# Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
try:
    from pathlib import Path as _ThemePath
    _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
    if _theme_file.is_file():
        from runpy import run_path as _theme_run
        _theme_run(str(_theme_file))['install'](app)
except Exception as _theme_error:
    app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
# Конец подключения необязательной темы.

SERVICE_ID = "sharelan"
install_service_links(app)
RECENT_FILE_SECONDS = 60 * 60
UPLOAD_SLOT = BoundedSemaphore(1)
ARCHIVE_SLOT = BoundedSemaphore(1)



def resolve_share_folder():
    """ShareLAN остаётся доступен, даже если съёмный или сетевой диск отсутствует."""
    config = get_service_config(SERVICE_ID)
    return resolve_folder(SERVICE_ID, config.get('share_folder'), writable=True)


def share_folder():
    if not hasattr(g, 'share_folder'):
        g.share_folder = resolve_share_folder()
    return g.share_folder


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(_error):
    return jsonify(success=False, code="UPLOAD_TOO_LARGE",
                   error="ФАЙЛ НЕ ПОМЕЩАЕТСЯ В КВОТУ ИЛИ НА ДИСК"), 413


def prepare_upload():
    if not UPLOAD_SLOT.acquire(blocking=False):
        return jsonify(success=False, code="UPLOAD_BUSY",
                       error="ДРУГАЯ ЗАГРУЗКА ЕЩЁ НЕ ЗАВЕРШЕНА. ПОВТОРИТЕ ПОЗЖЕ"), 503
    g.share_upload_slot = True
    try:
        limit = upload_body_limit(share_folder())
    except QuotaExceeded:
        abort(413)
    except (OSError, TimeoutError):
        return jsonify(success=False, code="STORAGE_UNAVAILABLE",
                       error="ХРАНИЛИЩЕ SHARELAN НЕДОСТУПНО. ПОВТОРИТЕ ПОЗЖЕ"), 503
    request.max_content_length = limit
    if not limit or request.content_length is not None and request.content_length > limit:
        abort(413)


@app.teardown_request
def release_upload_slot(_error):
    if g.pop('share_upload_slot', False):
        UPLOAD_SLOT.release()


install_share_access(app, prepare_upload)
install_download_feedback(app)
install_flask_error_logging(app, SERVICE_ID)
install_flask_action_logging(app, SERVICE_ID)


def filename_component(value, fallback):
    value = unicodedata.normalize("NFKC", str(value or "")).strip()
    cleaned = "".join(
        "_" if character in '/\\:' or unicodedata.category(character).startswith("C")
        else character
        for character in value
    ).strip(" .")
    return cleaned or fallback


def uploaded_filename(original_name, username, uploaded_at=None):
    original = Path(str(original_name or ""))
    suffix = original.suffix
    stem = original.name[:-len(suffix)] if suffix else original.name
    stem = filename_component(stem, "file")
    account = filename_component(username, "unknown")
    timestamp = (uploaded_at or datetime.now()).strftime("%Y-%m-%d_%H-%M-%S")

    ending = f"-{timestamp}-{account}{suffix}"
    max_stem_bytes = max(1, 240 - len(ending.encode("utf-8")))
    encoded = stem.encode("utf-8")[:max_stem_bytes]
    while encoded:
        try:
            stem = encoded.decode("utf-8")
            break
        except UnicodeDecodeError:
            encoded = encoded[:-1]
    return f"{stem or 'file'}{ending}"


def path_size(path):

    total = 0
    pending = [path]

    while pending:

        current = pending.pop()

        try:

            if is_link(current):
                continue

            if current.is_file():

                total += current.stat().st_size
                continue

            if current.is_dir():

                pending.extend(
                    current.iterdir()
                )

        except OSError:
            continue

    return total


def scan_files():

    files = []
    items = list(
        share_folder().iterdir()
    )

    for item in items:
        if is_link(item):
            continue

        try:
            info = item.stat()
            is_dir = item.is_dir()
        except FileNotFoundError:
            # Файлы могут быть удалены извне во время чтения списка.
            continue

        files.append({
            "name": item.name,
            "is_dir": is_dir,
            "size": path_size(item) if is_dir else info.st_size,
            "uploaded_at": info.st_mtime
        })

    files.sort(
        key=lambda x: x["name"].lower()
    )

    return files

@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/share.ico"
    )

@app.route("/")
def index():

    return render_template(
        "index.html",
        page_title=get_service_title(
            SERVICE_ID,
            "SHARELAN"
        )
    )

@app.route("/api/files")
def api_files():

    # При открытии, ручном обновлении и завершении действия читаем текущую папку по одному разу.
    # Фоновый опрос и постоянно устаревающий кеш списка или размера не используются.
    files = scan_files()

    current_time = time()

    for item in files:

        uploaded_at = float(
            item.get("uploaded_at", 0)
        )
        recent_until = (
            uploaded_at + RECENT_FILE_SECONDS
            if uploaded_at > 0 and not item.get("is_dir")
            else 0
        )

        item["recent_until"] = recent_until
        item["is_recent"] = (
            uploaded_at <= current_time < recent_until
        )

    return jsonify(
        files
    )


@app.route(
    "/api/upload",
    methods=["POST"]
)
def api_upload():

    file = request.files.get(
        "file"
    )
    g.audit_files = {"file": file}

    if not file:

        return jsonify({
            "success": False
        })

    original = share_path(share_folder(), file.filename).name
    stored_name = uploaded_filename(
        original,
        getattr(g, "account", {}).get("username", "unknown")
    )
    if request.form.get('clipboard_text') == '1':
        stored_name = datetime.now().strftime('скопированный текст (%Y-%m-%d_%H-%M-%S).txt')
    try:
        path = save_upload(file, share_folder(), stored_name)
    except QuotaExceeded:
        return jsonify({
            "success": False,
            "code": "QUOTA_EXCEEDED",
            "error": "ПРЕВЫШЕН ЛИМИТ ОБЩЕГО ОБЪЁМА SHARELAN"
        }), 413
    except TimeoutError:
        return jsonify({
            "success": False,
            "code": "UPLOAD_BUSY",
            "error": "ДРУГАЯ ЗАГРУЗКА ЕЩЁ НЕ ЗАВЕРШЕНА. ПОВТОРИТЕ ПОЗЖЕ"
        }), 503
    except PermissionError:
        return jsonify({
            "success": False,
            "code": "STORAGE_PERMISSION",
            "error": "НЕТ ПРАВА ЗАПИСИ В ПАПКУ SHARELAN"
        }), 503
    except OSError:
        return jsonify({
            "success": False,
            "code": "STORAGE_WRITE_FAILED",
            "error": "НЕ УДАЛОСЬ СОХРАНИТЬ ФАЙЛ"
        }), 503

    return jsonify({
        "success": True,
        "name": path.name
    })

@app.route(
    "/api/delete",
    methods=["POST"]
)
def api_delete():

    data = request.get_json(silent=True)
    disposition = "already_absent"
    try:
        with storage_lock():
            path = share_path(share_folder(), data.get("name") if isinstance(data, dict) else None)
            config = get_service_config(SERVICE_ID)
            skip_trash = config['skip_trash']
            if data.get('skip_trash', False) is not skip_trash:
                return jsonify(success=False, error="РЕЖИМ УДАЛЕНИЯ ИЗМЕНИЛСЯ. ПОДТВЕРДИТЕ ДЕЙСТВИЕ ЕЩЁ РАЗ"), 409
            if path.exists():
                if skip_trash:
                    remove_permanently(path)
                    disposition = "permanent"
                else:
                    move_to_trash(path, config.get('trash_folder', ''))
                    disposition = "trash"
    except TrashError as error:
        return jsonify({"success": False, "error": str(error)}), error.status
    except TimeoutError:
        return jsonify({"success": False, "error": "ЗАГРУЗКА ЕЩЁ НЕ ЗАВЕРШЕНА. ПОВТОРИТЕ ПОЗЖЕ"}), 503

    return jsonify({
        "success": True,
        "disposition": disposition
    })

@app.get('/api/delete-policy')
def api_delete_policy():
    return jsonify(skip_trash=get_service_config(SERVICE_ID)['skip_trash'])


@app.route("/download/<filename>")
def download_file(filename):

    path = share_path(share_folder(), filename)

    if not path.exists():

        return "NOT FOUND", 404

    if path.is_dir():
        if not ARCHIVE_SLOT.acquire(blocking=False):
            return "ДРУГАЯ ПАПКА ЕЩЁ УПАКОВЫВАЕТСЯ ИЛИ СКАЧИВАЕТСЯ", 503
        archive_file = None
        response_owns_slot = False
        try:
            archive_file = directory_archive(path)
            response = send_file(archive_file, as_attachment=True, download_name=f"{filename}.zip")
            response.direct_passthrough = False
            response.call_on_close(ARCHIVE_SLOT.release)
            response_owns_slot = True
            return response
        except ArchiveSpaceError:
            return "ДЛЯ АРХИВА НЕ ХВАТАЕТ МЕСТА НА ВРЕМЕННОМ ДИСКЕ", 507
        except OSError:
            return "НЕ УДАЛОСЬ ПОДГОТОВИТЬ АРХИВ", 503
        finally:
            if not response_owns_slot:
                try:
                    if archive_file is not None:
                        archive_file.close()
                finally:
                    ARCHIVE_SLOT.release()

    if not path.is_file():
        return "NOT FOUND", 404
    return send_file(
        path,
        as_attachment=True
    )

@app.errorhandler(404)
def page_not_found(error):

    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404

if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(
        host="0.0.0.0",
        port=port,
        threaded=True
    )
