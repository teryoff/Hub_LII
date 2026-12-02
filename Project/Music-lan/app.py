import sys
import os
import re
import random
from gzip import compress as gzip_compress
from flask import request
from flask import jsonify
from flask import Flask
from flask import g
from flask import Response
from flask import abort
from flask import render_template
from flask import send_file
from pathlib import Path
from flask import url_for
import time
from threading import Lock
from threading import Thread

try:
    from mutagen import File as MutagenFile
except Exception:
    MutagenFile = None

app = Flask(__name__)
MUSIC_PLACEHOLDER = "icons/icon/music-placeholder.png"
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

sys.path.append(
    str(
        Path(__file__).resolve().parents[2]
        / "Common"
    )
)

from common_config import CONFIG_DIR
from service_links import install_service_links
from common_config import get_service_config
from common_config import get_user_config_file, load_user_config, MUSICLAN_USER_CONFIG_DEFAULT
from service_folders import LiveFolder, fallback_path
from common_config import get_service_port
from common_config import get_service_title
from common_config import install_flask_error_logging
from audit_logging import install_flask_action_logging, log_event, log_service_started
from track_files import resolve_track_identifier
from track_files import resolve_track_path
from track_files import MusicLibraries
from catalog_artwork import MusicArtworkStore
from library_catalog import MusicLibraryCatalog
from catalog_database import MusicCatalogDatabase
from catalog_database import scan_music_catalog
from playback_api import create_track_playback_blueprint
from playback_session import PlaybackSessionManager
from playback_session_api import create_playback_session_blueprint
from playback_stream import ContinuousMp3PlaybackStream
from playback_stream_api import create_playback_stream_blueprint
from playback_tracks import TrackCatalogResolver
from track_metadata import read_track_duration
from track_metadata import read_track_metadata
from catalog_profiles import scan_profiles, search_words
from equalizer_api import create_equalizer_blueprint
from likes_store import MusicLikesStore
from music_connect import MusicConnect, create_music_connect_blueprint
from service_auth import install_service_auth
import music_preferences

SERVICE_ID = "musiclan"
catalog_csrf_token = install_service_auth(app, SERVICE_ID,
    admin_endpoints={'api_music_library_rescan'})
install_service_links(app)
app.register_blueprint(create_equalizer_blueprint(
    read_preferences=music_preferences.equalizer,
    write_preferences=music_preferences.update_equalizer))

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

TRACKS_CACHE = None
TITLE_CACHE = {}
GENERIC_TRACK_NAME_RE = re.compile(
    r"^(?:track|трек)\s*(?:no\.?|number|#|№)?\s*\d+$|^\d+$",
    re.IGNORECASE
)

config = get_service_config(
    SERVICE_ID
)

MUSIC_FOLDER = MusicLibraries(
    LiveFolder(SERVICE_ID, config.get("music_folder", "")),
    config["extra_folders"],
)


LIBRARY_FOLDER_KEYS = (
    "albums_folder",
    "artists_folder",
    "playlists_folder",
    "podcasts_books_folder",
)


def configured_music_folder(value):
    folder = str(value or "").replace("\\", "/").strip("/")
    parts = [part for part in folder.split("/") if part]
    if not parts or any(part in {".", ".."} for part in parts):
        return ""
    return "/".join(parts)


def configured_music_folders(values):
    if not isinstance(values, (list, tuple)):
        return []

    folders = []
    seen = set()
    for value in values:
        folder = configured_music_folder(value)
        key = folder.casefold()
        if not folder or key in seen:
            continue
        seen.add(key)
        folders.append(folder)
    return folders


LIBRARY_CONFIG = {
    key: configured_music_folder(config.get(key, ""))
    for key in LIBRARY_FOLDER_KEYS
}

CATALOG_DIRECTORY = CONFIG_DIR / "musiclan_catalog"
CATALOG_PATH = CATALOG_DIRECTORY / "musiclan_catalog.sqlite3"
CATALOG_DATABASE = MusicCatalogDatabase(CATALOG_PATH)
ARTWORK_STORE = MusicArtworkStore(CATALOG_DATABASE,MUSIC_FOLDER)


LIKES_STORE = MusicLikesStore(
    CATALOG_DATABASE.existing_track_ids,
    music_preferences.likes_transaction,
)


def liked_track_records():
    blacklist = blacklisted_track_files()
    records = []
    for track_id in LIKES_STORE.track_ids():
        track = CATALOG_DATABASE.get_track_by_id(track_id)
        if track and resolve_track_file(track.get("file", "")):
            records.append({
                **track,
                "blacklisted": track["file"] in blacklist,
            })
    return records


admin_music_config = get_user_config_file('admin', SERVICE_ID)
admin_shortcuts = (load_user_config('admin', SERVICE_ID, MUSICLAN_USER_CONFIG_DEFAULT)['likes']['shortcuts']
                   if admin_music_config.is_file() else [])
extra_relative_folders = configured_music_folders(MUSIC_FOLDER.relative)
extra_library_labels = {
    **{folder: folder.rsplit('/', 1)[-1] for folder in extra_relative_folders},
    **{key: path.name or path.anchor for key, path in MUSIC_FOLDER.extra.items()},
}
MUSIC_FOLDERS = configured_music_folders([
    *(LIBRARY_CONFIG[key] for key in LIBRARY_FOLDER_KEYS),
    *extra_relative_folders,
    *(shortcut['id'] for shortcut in admin_shortcuts if shortcut['id'].partition('/')[0] not in MUSIC_FOLDER.extra),
])

PLAYBACK_TRACK_RESOLVER = TrackCatalogResolver(
    CATALOG_DATABASE,
    MUSIC_FOLDER,
)


def default_cover_path():
    return Path(app.static_folder) / MUSIC_PLACEHOLDER


app.register_blueprint(
    create_track_playback_blueprint(
        PLAYBACK_TRACK_RESOLVER,
        ARTWORK_STORE.read_track,
        default_cover_path(),
    )
)
PLAYBACK_SESSION_MANAGER = PlaybackSessionManager(
    CATALOG_DATABASE.existing_track_ids,
    CATALOG_DATABASE,
)
MUSIC_CONNECT = MusicConnect(playback_snapshot=PLAYBACK_SESSION_MANAGER.snapshot)
app.register_blueprint(create_music_connect_blueprint(MUSIC_CONNECT))


def automatic_playback_tracks(track_ids):
    hidden_ids = {record['track_id'] for file in blacklisted_track_files()
        if (record := CATALOG_DATABASE.get_track_by_file(file))}
    return [track_id for track_id in track_ids if str(track_id).strip() not in hidden_ids]


app.register_blueprint(
    create_playback_session_blueprint(
        PLAYBACK_SESSION_MANAGER,
        automatic_tracks=automatic_playback_tracks,
        connect_ticket=MUSIC_CONNECT.playback_ticket,
    )
)
PLAYBACK_STREAM_TRANSPORT = ContinuousMp3PlaybackStream(
    PLAYBACK_SESSION_MANAGER,
    PLAYBACK_TRACK_RESOLVER,
)
app.register_blueprint(
    create_playback_stream_blueprint(
        PLAYBACK_SESSION_MANAGER,
        PLAYBACK_STREAM_TRANSPORT,
        on_change=MUSIC_CONNECT.playback_changed,
    )
)
CATALOG_SCAN_LOCK = Lock()
CATALOG_SCAN_STATE = {
    "status": "idle",
    "tracks": CATALOG_DATABASE.count(),
    "skipped": 0,
    "message": "",
}

LIBRARY_CATALOG = MusicLibraryCatalog(
    MUSIC_FOLDER,
    [*MUSIC_FOLDERS, *MUSIC_FOLDER.extra],
    LIBRARY_CONFIG,
    extra_library_labels,
)

def is_generic_track_name(stem):

    normalized = re.sub(
        r"[_\-.]+",
        " ",
        str(
            stem
        )
    ).strip()

    return bool(
        GENERIC_TRACK_NAME_RE.match(
            normalized
        )
    )


def clean_track_title(value):

    if isinstance(
        value,
        (
            list,
            tuple
        )
    ):

        value = (
            value[0]
            if value
            else ""
        )

    title = re.sub(
        r"\s+",
        " ",
        str(
            value or ""
        ).replace(
            "\x00",
            ""
        )
    ).strip()

    return title


def read_id3v1_title(file_path):

    try:

        if file_path.stat().st_size < 128:

            return ""

        with file_path.open(
            "rb"
        ) as handle:

            handle.seek(
                -128,
                os.SEEK_END
            )

            tag = handle.read(
                128
            )

        if tag[:3] != b"TAG":

            return ""

        return clean_track_title(
            tag[3:33].rstrip(
                b"\x00 "
            ).decode(
                "latin-1",
                "ignore"
            )
        )

    except Exception:

        return ""


def syncsafe_to_int(data):

    value = 0

    for byte in data:

        value = (
            value << 7
        ) | (
            byte & 0x7F
        )

    return value


def decode_id3_text(data):

    if not data:

        return ""

    encoding = data[0]
    body = data[1:]

    codecs = {
        0: "latin-1",
        1: "utf-16",
        2: "utf-16-be",
        3: "utf-8"
    }

    return clean_track_title(
        body.decode(
            codecs.get(
                encoding,
                "utf-8"
            ),
            "ignore"
        )
    )


def read_id3v2_title(file_path):

    try:

        with file_path.open(
            "rb"
        ) as handle:

            header = handle.read(
                10
            )

            if (
                len(
                    header
                ) != 10
                or
                header[:3] != b"ID3"
            ):

                return ""

            version = header[3]
            tag_size = syncsafe_to_int(
                header[6:10]
            )

            tag = handle.read(
                tag_size
            )

        offset = 0

        while offset + 10 <= len(
            tag
        ):

            frame_id = tag[
                offset:offset + 4
            ]

            if (
                frame_id == b"\x00\x00\x00\x00"
            ):

                break

            if version == 4:

                frame_size = syncsafe_to_int(
                    tag[offset + 4:offset + 8]
                )

            else:

                frame_size = int.from_bytes(
                    tag[offset + 4:offset + 8],
                    "big"
                )

            if frame_size <= 0:

                break

            frame_data = tag[
                offset + 10:offset + 10 + frame_size
            ]

            if frame_id == b"TIT2":

                return decode_id3_text(
                    frame_data
                )

            offset += 10 + frame_size

    except Exception:

        return ""

    return ""


def read_embedded_track_title(file_path):

    if MutagenFile is not None:

        try:

            audio = MutagenFile(
                file_path,
                easy=True
            )

            if (
                audio is not None
                and
                audio.tags
            ):

                title = clean_track_title(
                    audio.tags.get(
                        "title"
                    )
                )

                if title:

                    return title

        except Exception:

            pass

    if file_path.suffix.lower() == ".mp3":

        title = read_id3v2_title(
            file_path
        )

        if title:

            return title

        return read_id3v1_title(
            file_path
        )

    return ""


def get_track_display_name(file_path):

    fallback = file_path.stem

    if not is_generic_track_name(
        fallback
    ):

        return fallback

    try:

        stat = file_path.stat()

        cache_key = (
            str(
                file_path
            ),
            stat.st_mtime_ns,
            stat.st_size
        )

    except Exception:

        return fallback

    if cache_key not in TITLE_CACHE:

        TITLE_CACHE[cache_key] = (
            read_embedded_track_title(
                file_path
            )
            or
            fallback
        )

    return TITLE_CACHE[cache_key]


def resolve_track_file(track):
    return resolve_track_identifier(
        MUSIC_FOLDER,
        track,
    )


AUDIO_EXTENSIONS = [

    ".mp3",
    ".wav",
    ".flac",
    ".ogg",
    ".m4a"

]

def get_cover():
    return url_for(
        "static",
        filename=MUSIC_PLACEHOLDER
    )


def blacklisted_track_files():
    return {
        resolve_track_file(item)
        for item in music_preferences.blacklist()
    }


def get_catalog_tracks():

    global TRACKS_CACHE

    tracks = TRACKS_CACHE
    if tracks is None:
        tracks = CATALOG_DATABASE.load_tracks()
        TRACKS_CACHE = tracks

    return tracks


def get_tracks():
    tracks = get_catalog_tracks()

    blacklist = blacklisted_track_files()

    categories = {'albums_folder':'Альбомы', 'artists_folder':'Артисты',
                  'playlists_folder':'Плейлисты', 'podcasts_books_folder':'Подкасты и книги'}
    def context(track):
        value = dict(track.get('context') or {})
        value['category'] = 'Папка'
        for key, label in categories.items():
            folder = LIBRARY_CONFIG.get(key, '')
            if folder and track['file'].casefold().startswith(folder.casefold() + '/'):
                value['category'] = label
                break
        return value
    return [
        {
            **track,
            "context": context(track),
            "blacklisted": track["file"] in blacklist,
        }
        for track in tracks
    ]


def invalidate_tracks_cache():
    global TRACKS_CACHE
    TRACKS_CACHE = None


def catalog_scan_snapshot():
    with CATALOG_SCAN_LOCK:
        return dict(CATALOG_SCAN_STATE)


def update_catalog_scan_state(**values):
    with CATALOG_SCAN_LOCK:
        CATALOG_SCAN_STATE.update(values)


def run_catalog_scan(source_ip):
    started_at = time.time()
    try:
        tracks, scan_info = scan_music_catalog(
            MUSIC_FOLDER,
            MUSIC_FOLDERS,
            AUDIO_EXTENSIONS,
            get_track_display_name,
            read_track_duration,
            CATALOG_DATABASE.load_scan_cache(),
            include_root=Path(MUSIC_FOLDER) == fallback_path(SERVICE_ID),
            metadata_reader=read_track_metadata,
        )
        stored_count = CATALOG_DATABASE.replace_tracks(
            tracks,
            MUSIC_FOLDER,
            time.time(),
            folder_profiles=scan_profiles(MUSIC_FOLDER, tracks, LIBRARY_CONFIG.values()),
        )
        invalidate_tracks_cache()
        ARTWORK_STORE.scan(tracks)
        update_catalog_scan_state(
            status="ready",
            tracks=stored_count,
            skipped=scan_info["skipped"],
            reused=scan_info["reused"],
            message="",
            elapsed_seconds=round(time.time() - started_at, 3),
        )
        log_event(
            SERVICE_ID,
            "CATALOG_SCAN_COMPLETED",
            (
                f"tracks={stored_count} skipped={scan_info['skipped']} "
                f"reused={scan_info['reused']}"
            ),
            source_ip,
        )
    except Exception as error:
        update_catalog_scan_state(
            status="error",
            message=str(error),
            elapsed_seconds=round(time.time() - started_at, 3),
        )
        log_event(
            SERVICE_ID,
            "CATALOG_SCAN_FAILED",
            f"error={type(error).__name__}",
            source_ip,
        )


def start_catalog_scan(source_ip):
    with CATALOG_SCAN_LOCK:
        if CATALOG_SCAN_STATE.get("status") == "running":
            return dict(CATALOG_SCAN_STATE), False
        CATALOG_SCAN_STATE.update({
            "status": "running",
            "tracks": CATALOG_DATABASE.count(),
            "skipped": 0,
            "message": "",
            "elapsed_seconds": 0,
        })
        snapshot = dict(CATALOG_SCAN_STATE)

    Thread(
        target=run_catalog_scan,
        args=(source_ip,),
        daemon=True,
        name="musiclan-catalog-scan",
    ).start()
    return snapshot, True


def ensure_catalog_scan(source_ip):
    snapshot = catalog_scan_snapshot()
    if (
        snapshot.get("status") == "idle"
        and (CATALOG_DATABASE.count() == 0 or not CATALOG_DATABASE.profiles_indexed())
    ):
        snapshot, _ = start_catalog_scan(source_ip)
    return snapshot


@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/musik.ico"
    )

def default_playlist_icon_path():
    return default_cover_path()


def default_track_artwork_response(source):
    response = send_file(
        default_cover_path(),
        conditional=True,
        max_age=300,
    )
    response.headers["Cache-Control"] = "private, max-age=300"
    response.headers["X-Music-Artwork-Source"] = source
    response.headers["X-Music-Artwork-Bytes"] = str(
        default_cover_path().stat().st_size
    )
    return response


@app.route("/api/track-artwork", methods=["GET", "HEAD"])
def api_track_artwork():
    file_path = resolve_track_path(MUSIC_FOLDER, request.args.get("track", ""))

    if file_path is None:
        if request.args.get("source_only") == "1":
            return "", 204
        return default_track_artwork_response(
            "fallback-file-not-found"
        )

    artwork = ARTWORK_STORE.read_track(file_path)
    if artwork is None:
        if request.args.get("source_only") == "1":
            return "", 204
        return default_track_artwork_response(
            "fallback-no-apic"
        )

    data, mime = artwork
    response = Response(data, mimetype=mime)
    response.headers["Cache-Control"] = "private, max-age=300"
    response.headers["Content-Length"] = str(len(data))
    response.headers["X-Music-Artwork-Source"] = "embedded-apic"
    response.headers["X-Music-Artwork-Bytes"] = str(len(data))
    return response


@app.route("/api/playlist-icon", methods=["GET", "HEAD"])
def api_playlist_icon():
    artwork=ARTWORK_STORE.read_folder(request.args.get('folder',''))
    if artwork is None:
        if request.args.get("source_only") == "1":
            return "", 204
        return send_file(default_playlist_icon_path(),conditional=True,max_age=300)
    data,mime,etag=artwork
    response=Response(data,mimetype=mime)
    response.headers['Cache-Control']='private, max-age=300'
    response.set_etag(etag)
    return response.make_conditional(request)

LIBRARY_SECTIONS = {
    'tracks': ('Любимое', ''),
    'mix': ('Джем', ''),
    'albums': ('Альбомы', 'albums_folder'),
    'artists': ('Исполнители', 'artists_folder'),
    'playlists': ('Плейлисты', 'playlists_folder'),
    'podcasts_books': ('Подкасты и книги', ''),
}


@app.route("/")
def index(library_section=None, library_folder=''):

    requested_folder = request.args.get('folder')
    if library_folder or requested_folder:
        folder_key = LIBRARY_SECTIONS.get(library_section, ('', ''))[1]
        if not folder_key and not (library_section == 'tracks' and requested_folder):
            abort(404)
        folder = requested_folder or '/'.join((LIBRARY_CONFIG.get(folder_key, '').strip('/'), library_folder))
        folder = folder.replace('\\', '/').strip('/')
        if any(part in ('.', '..') for part in folder.split('/')) or not LIBRARY_CATALOG._is_allowed_folder(folder):
            abort(404)

    return render_template(
        "index.html",
        page_title=get_service_title(
            SERVICE_ID,
            "MUSICLAN"
        ),
        cover=get_cover(),
        library_sections=[{'id': section, 'label': label,
                           'href': url_for('music_section_' + section)}
                          for section, (label, _) in LIBRARY_SECTIONS.items()],
        library_routes={'roots': {section: LIBRARY_CONFIG.get(key, '')
                                 for section, (_, key) in LIBRARY_SECTIONS.items() if key},
                        'folder_labels': extra_library_labels,
                        'favorite_tracks': url_for('music_favorite_tracks'),
                        'search': url_for('music_section_search')}
    )


for _section, (_label, _folder_key) in LIBRARY_SECTIONS.items():
    section_path = '/Микс' if _section == 'mix' else '/' + _label
    app.add_url_rule(section_path, endpoint='music_section_' + _section,
                     view_func=index, defaults={'library_section': _section}, strict_slashes=False)
    if _folder_key:
        app.add_url_rule('/' + _label + '/<path:library_folder>',
                         endpoint='music_folder_' + _section, view_func=index,
                         defaults={'library_section': _section}, strict_slashes=False)
app.add_url_rule('/Поиск', endpoint='music_section_search', view_func=index,
                 defaults={'library_section': 'search'}, strict_slashes=False)
app.add_url_rule('/Любимое/Лайкнутое', endpoint='music_favorite_tracks', view_func=index,
                 defaults={'library_section': 'tracks'}, strict_slashes=False)


@app.get("/api/library-bootstrap")
def api_music_library_bootstrap():
    blacklist = blacklisted_track_files()
    tracks = [
        {
            "track_id": track["track_id"],
            "file": track["file"],
            "folder": track["folder"],
            "blacklisted": track["file"] in blacklist,
        }
        for track in get_catalog_tracks()
    ]
    body = app.json.dumps(tracks, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response = Response(body, mimetype="application/json")
    response.vary.add("Accept-Encoding")
    if len(body) >= 1024 and request.accept_encodings["gzip"] > 0:
        response.set_data(gzip_compress(body, compresslevel=3, mtime=0))
        response.headers["Content-Encoding"] = "gzip"
    return response


@app.route(
    "/api/track-titles",
    methods=["POST"]
)
def api_track_titles():

    payload = request.get_json(
        silent=True
    ) or {}

    requested_files = payload.get(
        "files",
        []
    )

    if not isinstance(
        requested_files,
        list
    ):

        return jsonify({
            "titles": {},
            "metadata": {},
        }), 400

    requested_files = list(
        dict.fromkeys(
            str(item)
            for item in requested_files
            if isinstance(
                item,
                str
            )
        )
    )[:64]

    requested_set = set(
        requested_files
    )

    selected_tracks = {
        track["file"]: track
        for track in get_tracks()
        if track["file"] in requested_set
    }

    titles = {
        file_name: track["name"]
        for file_name, track in selected_tracks.items()
    }

    metadata = {
        file_name: {
            **track,
            "name": track["name"],
            "duration": max(
                0.0,
                float(track.get("duration") or 0.0)
            ),
        }
        for file_name, track in selected_tracks.items()
    }

    return jsonify({
        "titles": titles,
        "metadata": metadata,
    })


@app.route('/api/library-search')
def api_music_library_search():
    query = request.args.get('q', '').strip()[:256]
    terms = query.casefold().split()
    matches = []
    if terms:
        for track in get_tracks():
            words = search_words(track)
            if all(term in words for term in terms):
                matches.append(track)
    offset = max(0, request.args.get('offset', 0, type=int))
    limit = min(100, max(1, request.args.get('limit', 50, type=int)))
    return jsonify(section='search', title='Поиск', items=[dict(track, kind='track')
        for track in matches[offset:offset + limit]], total=len(matches),
        offset=offset, has_more=offset + limit < len(matches),
        scope={'mode': 'files', 'files': [track['file'] for track in matches]})


@app.route("/api/library/<section_name>")
def api_music_library(section_name):
    scan_state = ensure_catalog_scan(
        request.remote_addr or "unknown"
    )
    tracks = (
        []
        if scan_state.get("status") == "running"
        and CATALOG_DATABASE.count() == 0
        else get_catalog_tracks() if section_name in ('albums', 'artists', 'playlists') else get_tracks()
    )

    try:
        preferences = LIKES_STORE if section_name == "tracks" else None
        payload = LIBRARY_CATALOG.section(
            section_name,
            tracks,
            offset=request.args.get("offset", 0, type=int),
            limit=request.args.get("limit", 50 if section_name == 'tracks' else 40, type=int),
            liked_ids=preferences.track_ids() if preferences else (),
            query=request.args.get("q", "").strip()[:256],
        )
    except KeyError:
        abort(404)

    payload["catalog_scan"] = catalog_scan_snapshot()
    return jsonify(payload)


@app.route("/api/library-folder")
def api_music_library_folder():
    try:
        payload = LIBRARY_CATALOG.folder(
            request.args.get("folder", ""),
            get_tracks(),
            offset=request.args.get("offset", 0, type=int),
            limit=request.args.get("limit", 50, type=int) if "limit" in request.args or "offset" in request.args else None,
            query=request.args.get("q", "").strip()[:256],
        )
    except KeyError:
        abort(404)

    return jsonify(payload)


@app.get('/api/client/session')
def api_music_client_session():
    return jsonify(username=g.account['username'], user_id=g.account['user_id'],
                   csrf_token=catalog_csrf_token(), logout_disabled=g.account.get('logout_disabled') is True)


@app.get('/api/client/jam')
def api_music_client_jam():
    folder = LIBRARY_CATALOG.config.get('artists_folder', '')
    limit = min(60, max(1, request.args.get('limit', 24, type=int)))
    if not folder:
        return jsonify(items=[])
    try:
        candidates = [track for track in LIBRARY_CATALOG.folder(folder, get_tracks())['items']
                      if not track.get('blacklisted')]
    except KeyError:
        candidates = []
    return jsonify(items=random.sample(candidates, min(limit, len(candidates))))


@app.route("/api/library/rescan", methods=["GET", "POST"])
def api_music_library_rescan():
    if request.method == "GET":
        return jsonify({**catalog_scan_snapshot(), **CATALOG_DATABASE.summary(),
                        'csrf_token': catalog_csrf_token()})

    payload, started = start_catalog_scan(
        request.remote_addr or "unknown"
    )
    if started:
        log_event(
            SERVICE_ID,
            "CATALOG_SCAN_STARTED",
            ip=request.remote_addr,
        )
    return jsonify({**payload, **CATALOG_DATABASE.summary()}), 202 if started else 200


@app.route(
    "/dislike",
    methods=["POST"]
)

def dislike():

    payload = request.get_json(silent=True)
    track = resolve_track_file(payload.get('track', '')) if isinstance(payload, dict) else ''
    if not track:
        abort(404)

    track_record = CATALOG_DATABASE.get_track_by_file(track)
    if not track_record:
        abort(404)
    music_preferences.set_track_disliked(track_record['track_id'], track)

    invalidate_tracks_cache()
    MUSIC_CONNECT.likes_changed(g.account["user_id"])

    return jsonify(
        {"ok": True}
    )

@app.route(
    "/like",
    methods=["POST"]
)

def like():

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        abort(400)
    track_id = str(payload.get("track_id") or "").strip()
    track_record = (
        CATALOG_DATABASE.get_track_by_id(track_id)
        if track_id
        else CATALOG_DATABASE.get_track_by_file(
            resolve_track_file(payload.get("track", ""))
        )
    )
    if not track_record:
        abort(404)
    track_id = track_record["track_id"]
    track = track_record["file"]

    music_preferences.set_track_liked(track_id, track, True)

    invalidate_tracks_cache()
    MUSIC_CONNECT.likes_changed(g.account["user_id"])

    return jsonify(
        {"ok": True}
    )

@app.route(
    "/unlike",
    methods=["POST"]
)
def unlike():

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        abort(400)
    track_id = str(payload.get("track_id") or "").strip()
    track_record = (
        CATALOG_DATABASE.get_track_by_id(track_id)
        if track_id
        else CATALOG_DATABASE.get_track_by_file(
            resolve_track_file(payload.get("track", ""))
        )
    )
    if not track_record:
        abort(404)
    track_id = track_record["track_id"]
    track = track_record["file"]

    music_preferences.set_track_liked(track_id, track, False)

    invalidate_tracks_cache()
    MUSIC_CONNECT.likes_changed(g.account["user_id"])

    return jsonify(
        {"ok": True}
    )

@app.route("/likes")
def likes():
    tracks = liked_track_records()
    return jsonify({
        "track_ids": [track["track_id"] for track in tracks],
        "tracks": tracks,
    })


@app.route("/api/likes")
def api_likes():
    if request.args.get("ids_only") == "1":
        return jsonify(track_ids=list(LIKES_STORE.track_ids()))
    tracks = liked_track_records()
    return jsonify({
        "track_ids": [track["track_id"] for track in tracks],
        "tracks": tracks,
        "shortcuts": LIKES_STORE.shortcuts(),
    })


@app.route("/api/likes/shortcuts", methods=["GET", "POST"])
def api_like_shortcuts():
    if request.method == "GET":
        return jsonify(LIKES_STORE.shortcuts())

    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        abort(400)
    try:
        liked = LIKES_STORE.set_shortcut_liked(
            payload.get("type"),
            payload.get("id"),
            payload.get("name"),
            payload.get("liked", True) is not False,
        )
    except ValueError as error:
        from config_errors import JsonStructureError
        if isinstance(error, JsonStructureError):
            raise
        return jsonify({"error": str(error)}), 400
    return jsonify({
        "ok": True,
        "liked": liked,
        "shortcuts": LIKES_STORE.shortcuts(),
    })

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
        port=port
    )
