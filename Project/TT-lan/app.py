import sys
from pathlib import Path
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
from service_folders import resolve_folders
from service_links import install_service_links
from service_auth import install_service_auth
from tt_storage import read_preferences, set_liked, dislike_video, browser_storage_prefix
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

MEDIA_EXTENSIONS = {

    ".mp4",
    ".webm",
    ".mov",
    ".mkv",

    ".jpg",
    ".jpeg",
    ".png",
    ".webp",
    ".gif"

}


def scan_videos():
    global VIDEOS_CACHE
    global FOLDERS_AVAILABLE
    global VIDEOS_CACHE_SIGNATURE

    with VIDEOS_CACHE_LOCK:
        available_folders = [
            folder
            for folder in active_media_roots()
            if folder.is_dir()
        ]
        signature = tuple((str(folder), folder.stat().st_mtime_ns) for folder in available_folders)
        if VIDEOS_CACHE is not None and VIDEOS_CACHE_SIGNATURE == signature:
            return VIDEOS_CACHE.copy()
        VIDEOS_CACHE_SIGNATURE = signature
        FOLDERS_AVAILABLE = bool(available_folders)
        if not available_folders:
            VIDEOS_CACHE = []
            return []

        videos_by_name = {}
        for folder in available_folders:
            for file in folder.iterdir():
                if file.is_file() and file.suffix.lower() in MEDIA_EXTENSIONS:
                    videos_by_name.setdefault(file.name.casefold(), file.name)

        videos = sorted(videos_by_name.values(), key=str.casefold)
        VIDEOS_CACHE = videos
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
    if Path(name).name != name:
        abort(404)

    for root in active_media_roots():
        if not root.is_dir():
            continue

        file_path = (root / name).resolve()
        if file_path.parent == root and file_path.is_file():
            return send_file(file_path)

    abort(404)

def download_video(name):
    if (Path(name).name != name or Path(name).suffix.lower() != ".mp4"
            or any(c in name for c in ("/", "\\", ":"))
            or any(ord(c) < 32 or ord(c) == 127 for c in name)):
        abort(404)

    for root in active_media_roots():
        try:
            root = root.resolve()
            file_path = (root / name).resolve()
            if file_path.parent != root or not file_path.is_file():
                continue
        except (OSError, RuntimeError, ValueError):
            continue
        return send_file(file_path, mimetype="video/mp4", as_attachment=True,
                         download_name=name)

    abort(404)


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/TT.ico"
    )

@app.route("/")
def index(page_path=''):

    if page_path.endswith('/'):
        return download_video(page_path[:-1])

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
