import sys
from io import BytesIO
from pathlib import Path
from subprocess import SubprocessError
from threading import Lock

from flask import Flask
from flask import abort
from flask import jsonify
from flask import render_template
from flask import send_file
from flask import request

sys.path.append(
    str(
        Path(__file__).resolve().parents[2]
        / "Common"
    )
)

from common_config import get_service_config
from media_page_routes import feed_page, install_media_pages
from service_folders import resolve_folders, plain_media_file
from service_links import install_service_links
from service_auth import install_service_auth
from tt_storage import read_preferences, set_liked, dislike_video, browser_storage_prefix
from tt_previews import media_preview
from PIL import Image
from common_config import get_service_port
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

SERVICE_ID = "ttlan"
install_service_auth(app, SERVICE_ID)
install_service_links(app)

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

config = get_service_config(
    SERVICE_ID,
    {
        "tiktok_folders": []
    }
)


def as_config_path_list(value):
    if isinstance(value, (str, Path)):
        value = [value]

    if not isinstance(value, (list, tuple)):
        return []

    return [
        str(path).strip()
        for path in value
        if str(path or "").strip()
    ]


def unique_media_paths(paths):
    result = []
    seen = set()

    for path in paths:
        normalized = Path(path).resolve()
        key = str(normalized).casefold()
        if key in seen:
            continue

        seen.add(key)
        result.append(normalized)

    return tuple(result)


TIKTOK_FOLDERS = unique_media_paths(
    as_config_path_list(config.get("tiktok_folders", []))
)


def active_media_roots():
    return resolve_folders(SERVICE_ID, TIKTOK_FOLDERS)


VIDEOS_CACHE = None
VIDEOS_CACHE_SIGNATURE = None
FOLDERS_AVAILABLE = False
VIDEOS_CACHE_LOCK = Lock()

MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".webm": "video/webm",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def scan_videos():
    global VIDEOS_CACHE
    global FOLDERS_AVAILABLE
    global VIDEOS_CACHE_SIGNATURE

    with VIDEOS_CACHE_LOCK:
        videos_by_name = {}
        try:
            folders = [folder for folder in active_media_roots() if folder.is_dir()]
            signature = tuple((str(folder), folder.stat().st_mtime_ns) for folder in folders)
            if VIDEOS_CACHE is not None and VIDEOS_CACHE_SIGNATURE == signature:
                return VIDEOS_CACHE.copy()
            for folder in folders:
                for file in folder.iterdir():
                    if file.suffix.lower() in MEDIA_TYPES and not file.is_symlink() and file.is_file():
                        videos_by_name.setdefault(file.name.casefold(), file.name)
        except OSError:
            return (VIDEOS_CACHE or []).copy()
        videos = sorted(videos_by_name.values(), key=str.casefold)
        VIDEOS_CACHE = videos
        VIDEOS_CACHE_SIGNATURE = signature
        FOLDERS_AVAILABLE = bool(folders)
        return videos.copy()


scan_videos()

@app.route("/api/videos")
def api_videos():
    videos = scan_videos()
    return jsonify({
        "videos": videos,
        "count": len(videos),
        "folder_available": FOLDERS_AVAILABLE,
    })



@app.route(
    "/api/blacklist",
    methods=["POST"]
)
def api_blacklist():
    filename = request_filename()
    if filename not in scan_videos():
        abort(404)
    dislike_video(filename)

    return {
        "success": True
    }


@app.route(
    "/api/likes",
    methods=["GET", "POST"]
)
def api_likes():
    if request.method == "GET":
        preferences = read_preferences()
        likes = preferences["likes"]
        return jsonify({
            "likes": likes,
            "count": len(likes),
            "blacklist": preferences["blacklist"],
        })

    filename = request_filename()
    liked = request.get_json().get("liked")
    if not isinstance(liked, bool):
        abort(400)
    if liked and filename not in scan_videos():
        abort(404)

    likes = set_liked(filename, liked)
    return jsonify({
        "success": True,
        "liked": liked,
        "count": len(likes),
    })

def request_filename():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400)
    filename = data.get("file")
    if (not isinstance(filename, str) or not filename.strip()
            or Path(filename).name != filename or ":" in filename
            or "/" in filename or "\\" in filename):
        abort(400)
    return filename


@app.route(
    "/video/<path:name>"
)
def video(name):
    mime = MEDIA_TYPES.get(Path(name).suffix.lower())
    if mime is None:
        abort(404)
    return serve_media(name, mime)


def media_path(name):
    if (Path(name).name != name or any(c in name for c in ("/", "\\", ":"))
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        abort(404)

    for root in active_media_roots():
        file_path = plain_media_file(root, name)
        if file_path is not None:
            return file_path
    abort(404)


def serve_media(name, mime, *, attachment=False):
    response = send_file(media_path(name), mimetype=mime, as_attachment=attachment, download_name=name)
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get('/api/preview')
def api_preview():
    name = request.args.get('file', '')
    if Path(name).suffix.lower() not in MEDIA_TYPES:
        abort(404)
    source = media_path(name)
    try:
        preview = media_preview(source)
    except (OSError, ValueError, RuntimeError, ImportError, SubprocessError, Image.DecompressionBombError):
        abort(404)
    response = send_file(BytesIO(preview), mimetype='image/jpeg')
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/TT.ico"
    )

@app.route("/")
def index(page_path=''):

    if page_path.endswith('/'):
        filename = page_path[:-1]
        if Path(filename).suffix.lower() != ".mp4":
            abort(404)
        return serve_media(filename, "video/mp4", attachment=True)

    return render_template(
        "index.html",
        media_route=feed_page(page_path, scan_videos) if page_path else None,
        storage_prefix=browser_storage_prefix(),
        page_title=get_service_title(
            SERVICE_ID,
            "TIKTOKLAN"
        )
    )

install_media_pages(app, lambda path: feed_page(path, scan_videos))

@app.errorhandler(404)
def page_not_found(error):

    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "PAGE NOT FOUND"
        ),
    ), 404

if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(
        host="0.0.0.0",
        port=port
    )
