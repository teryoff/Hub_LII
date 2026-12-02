import os
import sys
from flask import Flask
from flask import abort
from flask import render_template
from flask import request
from flask import send_file
from flask import send_from_directory
from pathlib import Path

sys.path.append(
    str(
        Path(__file__).resolve().parents[2]
        / "Common"
    )
)

from common_config import get_service_config
from video_catalog import VideoLibrary
from media_page_routes import install_media_pages, video_page
from service_folders import resolve_folders, fallback_path
from service_links import install_service_links
from service_auth import install_service_auth
from audio_tracks import install_audio_routes
from common_config import get_service_port
from common_config import get_service_title
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_service_started
from media_filename_sort import sort_media_items
from media_filename_sort import sort_media_names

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

SERVICE_ID = "youtubelan"
install_service_links(app)
catalog_csrf_token = install_service_auth(app, SERVICE_ID, admin_endpoints={'api_video_library_rescan'})

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

config = get_service_config(
    SERVICE_ID
)

MEDIA_FOLDER_CONFIG_KEYS = {
    "animelan": "anime_folders",
    "filmlan": "film_folders",
    "youtubelan": "youtube_folders"
}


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


def normalize_media_path(path):

    return Path(os.path.abspath(Path(str(path))))


def unique_media_paths(paths):

    result = []
    seen = set()

    for path in paths:
        normalized = normalize_media_path(path)
        key = os.path.normcase(str(normalized))

        if key in seen:
            continue

        seen.add(key)
        result.append(normalized)

    return tuple(result)


configured_media_folders = config.get(
    MEDIA_FOLDER_CONFIG_KEYS[SERVICE_ID],
    []
)
MEDIA_FOLDERS = unique_media_paths(
    as_config_path_list(configured_media_folders)
)

hidden_folders = []
for configured_hidden_folder in as_config_path_list(config.get("hidden_folders", [])):
    candidate = Path(configured_hidden_folder)

    if candidate.is_absolute():
        hidden_folders.append(candidate)
    else:
        hidden_folders.append(fallback_path(SERVICE_ID) / candidate)
        hidden_folders.extend(
            root / candidate
            for root in MEDIA_FOLDERS
        )

HIDDEN_FOLDERS = unique_media_paths(hidden_folders)


def active_media_roots():
    return resolve_folders(SERVICE_ID, MEDIA_FOLDERS)


def is_hidden_media_path(path):

    candidate = normalize_media_path(path)

    return any(
        candidate == hidden or hidden in candidate.parents
        for hidden in HIDDEN_FOLDERS
    )


VIDEO_EXTENSIONS = {
    ".mp4",
    ".m4v",
    ".webm",
    ".ogv",
    ".ogg",
    ".mov",
    ".mkv",
    ".avi",
    ".wmv",
    ".flv",
    ".ts",
    ".m2ts",
    ".mts",
    ".3gp",
    ".3g2",
    ".mpeg",
    ".mpg",
    ".mpe",
    ".mp2",
    ".m2v",
    ".vob",
    ".divx",
    ".xvid",
    ".asf"
}

VIDEO_MIME_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".ogv": "video/ogg",
    ".ogg": "video/ogg",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".avi": "video/x-msvideo",
    ".wmv": "video/x-ms-wmv",
    ".flv": "video/x-flv",
    ".ts": "video/mp2t",
    ".m2ts": "video/mp2t",
    ".mts": "video/mp2t",
    ".3gp": "video/3gpp",
    ".3g2": "video/3gpp2",
    ".mpeg": "video/mpeg",
    ".mpg": "video/mpeg",
    ".mpe": "video/mpeg",
    ".mp2": "video/mpeg",
    ".m2v": "video/mpeg",
    ".vob": "video/dvd",
    ".divx": "video/divx",
    ".xvid": "video/x-msvideo",
    ".asf": "video/x-ms-asf"
}

IMAGE_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".avif",
    ".gif",
    ".bmp",
    ".jfif",
    ".svg"
)
ICONS_FOLDER = Path(app.root_path) / "static" / "icons"



def is_video_file(file):

    return file.suffix.lower() in VIDEO_EXTENSIONS


def find_named_image(name):

    if not name or Path(name).name != name:
        return None

    normalized_name = Path(name).stem.casefold()
    images = {
        file.stem.casefold(): file
        for extension in reversed(IMAGE_EXTENSIONS)
        for file in ICONS_FOLDER.glob(f"*{extension}")
    }

    return images.get(normalized_name)








def safe_relative_folder(folder):

    path = Path(
        str(folder or "")
    )

    if (
        path.is_absolute() or
        any(part in {"", ".", ".."} for part in path.parts)
    ):
        abort(400)

    return path


def resolve_media_folders(folder):

    relative_folder = safe_relative_folder(folder)
    paths = [
        root / relative_folder
        for root in active_media_roots()
    ]
    paths = [
        path
        for path in paths
        if not is_hidden_media_path(path) and path.is_dir()
    ]

    if not paths:
        abort(404)

    return paths


def resolve_video_file(folder, episode):

    episode_path = Path(
        str(episode or "")
    )

    if episode_path.name != episode:
        abort(400)

    for media_folder in resolve_media_folders(folder):
        file = media_folder / episode_path

        if file.is_file() and is_video_file(file):
            return file

    abort(404)


def resolve_video_route_file(folder, episode):

    relative_file = safe_relative_folder(
        f"{folder}/{episode}"
    )

    for media_root in active_media_roots():
        file = media_root / relative_file

        if (
            not is_hidden_media_path(file) and
            file.is_file() and
            is_video_file(file)
        ):
            return file

    abort(404)
















@app.route("/media-icon/<path:name>")
def media_icon(name):

    image = find_named_image(name)

    if image is None:
        abort(404)

    return send_file(image)


@app.route("/folder-preview/<path:folder>")
def folder_preview(folder):
    safe_relative_folder(folder)
    return VIDEO_LIBRARY.folder_preview(folder)


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/yt.ico"
    )

@app.route("/")
def index(page_path=''):

    return render_template(
        "index.html",
        media_route=video_page(VIDEO_LIBRARY, page_path) if page_path else None,
        page_title=get_service_title(
            SERVICE_ID,
            "YOUTUBELAN"
        )
    )

@app.route("/api/folders")
def api_folders():
    return VIDEO_LIBRARY.folders()




@app.route("/api/browse/<path:folder>")
def api_browse(folder):
    safe_relative_folder(folder)
    return VIDEO_LIBRARY.browse(folder)


@app.route("/api/video-metadata")
def api_video_metadata():
    folder = request.args.get('folder', '')
    episode = request.args.get('episode', '')
    safe_relative_folder(folder)
    if not episode or Path(episode).name != episode or '\\' in episode:
        abort(400)
    return VIDEO_LIBRARY.metadata(folder, episode)

@app.route(
    "/video/<path:folder>/<path:episode>"
)
def video(
    folder,
    episode
):

    file = resolve_video_route_file(folder, episode)
    mime_type = VIDEO_MIME_TYPES.get(
        file.suffix.lower()
    )

    return send_from_directory(
        file.parent,
        file.name,
        conditional=True,
        mimetype=mime_type
    )

audio_renditions = install_audio_routes(app, config, SERVICE_ID, resolve_video_file)
VIDEO_LIBRARY = VideoLibrary(
    SERVICE_ID, active_media_roots, lambda: (MEDIA_FOLDERS, HIDDEN_FOLDERS),
    lambda: (audio_renditions.encoder, audio_renditions.probe), sort_media_names, sort_media_items)
VIDEO_LIBRARY.install(app, catalog_csrf_token)
install_media_pages(app, lambda path: video_page(VIDEO_LIBRARY, path))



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
