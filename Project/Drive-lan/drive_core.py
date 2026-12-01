import mimetypes
import os
import re
import stat
import tempfile
import threading
import uuid
import zipfile
from common_config import DRIVELAN_CONFIG_DEFAULT as DEFAULT_CONFIG
from config_errors import JsonStructureError
from drive_file_time import creation_timestamp
from schemas.drive import PINS
from schemas.fields import complete
from datetime import datetime
from pathlib import Path
from service_folders import prepare_primary, ensure_fallback

FALLBACK_ROOT_ID = '__drivelan_fallback__'


TEXT_EXTENSIONS = {
    ".txt", ".md", ".log", ".json", ".csv", ".ini", ".cfg", ".conf",
    ".py", ".js", ".html", ".css", ".xml", ".yaml", ".yml", ".bat",
    ".cmd", ".ps1", ".lock",
}

NATURAL_SORT_PARTS = re.compile(r"(\d+)")


def natural_sort_key(value):
    return tuple(
        (1, int(part)) if part.isdigit() else (0, part.casefold())
        for part in NATURAL_SORT_PARTS.split(str(value))
    )
IMAGE_EXTENSIONS = {".avif", ".bmp", ".gif", ".ico", ".jpeg", ".jpg", ".png", ".svg", ".webp"}
VIDEO_EXTENSIONS = {
    ".3g2", ".3gp", ".asf", ".avi", ".divx", ".flv", ".m2ts", ".m2v",
    ".m4v", ".mkv", ".mov", ".mp2", ".mpe", ".mpeg", ".mpg", ".mts",
    ".ogv", ".ts", ".vob", ".webm", ".wmv", ".xvid", ".mp4",
}
AUDIO_EXTENSIONS = {".aac", ".flac", ".m4a", ".mp3", ".ogg", ".opus", ".wav", ".weba"}
HTML_EXTENSIONS = {".htm", ".html"}


class DriveError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def positive_int(value, fallback):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        return fallback


class DriveStorage:
    def __init__(self, config, load_config=None):
        self._config = config if isinstance(config, dict) else DEFAULT_CONFIG.copy()
        self.load_config = load_config

    @property
    def config(self):
        return self.load_config() if self.load_config is not None else self._config

    @property
    def read_only(self):
        return self.config.get("read_only") is True

    @property
    def skip_trash(self):
        return self.config.get("skip_trash", DEFAULT_CONFIG["skip_trash"]) is True

    @staticmethod
    def _path_key(path):
        return os.path.normcase(os.path.abspath(str(path)))

    @classmethod
    def system_drive_path(cls):
        if os.name != "nt":
            return Path("/").resolve()
        drive = str(os.environ.get("SystemDrive") or "").strip()
        if not drive:
            drive = Path(os.environ.get("SystemRoot") or "C:\\Windows").drive or "C:"
        drive = drive.rstrip("\\/")
        return Path(drive + "\\").resolve()

    @classmethod
    def is_system_root(cls, root):
        return cls._path_key(root["path"]) == cls._path_key(cls.system_drive_path())

    def configured_roots(self):
        roots = []
        seen_ids = set()
        for item in self.config.get("roots", []):
            if not isinstance(item, dict):
                continue

            root_id = str(item.get("id", "")).strip().lower()
            raw_path = str(item.get("path", "")).strip()

            if not root_id or not raw_path or root_id in seen_ids:
                continue

            path = prepare_primary(raw_path)
            if path is None:
                continue
            path = path.resolve()

            seen_ids.add(root_id)
            roots.append(
                {
                    "id": root_id,
                    "label": str(item.get("label") or root_id).strip(),
                    "path": path,
                }
            )

        if not roots:
            roots.append({'id': FALLBACK_ROOT_ID, 'label': 'Локальная папка',
                          'path': ensure_fallback('drivelan')})
        return roots

    @staticmethod
    def normalize_taskbar_pins(value):
        try:
            value = complete(value, PINS, Path('drivelan.json'), '$.taskbar_pins')
        except JsonStructureError as error:
            raise DriveError(str(error), 400) from error

        pins = []
        seen = set()
        for item in value:
            root_id = str(item.get("rootId") or "").strip().lower()
            path = str(item.get("path") or "").replace("\\", "/").strip("/")
            key = (root_id, path.casefold())
            if key in seen:
                continue
            seen.add(key)
            pins.append(
                {
                    **item,
                    "rootId": root_id,
                    "path": path,
                    "name": str(item.get("name") or path.rsplit("/", 1)[-1]).strip(),
                    "kind": str(item.get("kind") or "folder").strip().lower(),
                    "isDir": item.get("isDir") is True,
                    "extension": str(item.get("extension") or "").strip().lower(),
                }
            )
        return pins

    def get_root(self, root_id):
        requested_id = str(root_id or "").strip().lower()

        for root in self.configured_roots():
            if root["id"] == requested_id:
                return root

        raise DriveError("Configured drive root not found", 404)

    def safe_target(self, root, raw_path="", *, must_exist=False, allow_root=True, reject_links=False):
        raw_path = str(raw_path or "").strip().replace("/", os.sep)
        relative = Path(raw_path) if raw_path else Path(".")

        if relative.is_absolute() or relative.drive or ".." in relative.parts:
            raise DriveError("Invalid path")

        unresolved = root["path"] / relative
        if reject_links:
            for path in (unresolved, *unresolved.parents):
                if path == root["path"]:
                    break
                if self.is_link_like(path):
                    raise DriveError("Удаление ссылок и путей через ссылки запрещено", 400)

        try:
            target = unresolved.resolve()
            target.relative_to(root["path"])
        except (OSError, ValueError) as error:
            raise DriveError("Path is outside of the configured root", 403) from error

        if not allow_root and target == root["path"]:
            raise DriveError("Root folder cannot be changed", 403)

        if must_exist and not target.exists():
            raise DriveError("Path not found", 404)

        return target

    @staticmethod
    def safe_name(value):
        name = str(value or "").strip()

        if not name or name in {".", ".."} or Path(name).name != name or "\x00" in name:
            raise DriveError("Invalid name")

        return name

    @staticmethod
    def relative_path(root, target):
        return target.relative_to(root["path"]).as_posix()

    @staticmethod
    def is_link_like(path):
        try:
            is_junction = getattr(path, "is_junction", lambda: False)()
            return path.is_symlink() or is_junction
        except OSError:
            return True

    @staticmethod
    def file_kind(path):
        if path.is_dir():
            return "folder"

        mime = mimetypes.guess_type(path.name)[0] or ""
        extension = path.suffix.lower()

        if mime.startswith("image/") or extension in IMAGE_EXTENSIONS:
            return "image"
        if mime.startswith("video/") or extension in VIDEO_EXTENSIONS:
            return "video"
        if mime.startswith("audio/") or extension in AUDIO_EXTENSIONS:
            return "audio"
        if extension == ".pdf":
            return "pdf"
        if extension in HTML_EXTENSIONS:
            return "html"
        if mime.startswith("text/") or extension in TEXT_EXTENSIONS:
            return "text"

        return "file"

    def entry_data(self, root, path):
        metadata = path.stat()
        is_dir = stat.S_ISDIR(metadata.st_mode)
        created = creation_timestamp(path, metadata)

        return {
            "name": path.name,
            "path": self.relative_path(root, path),
            "is_dir": is_dir,
            "kind": "folder" if is_dir else self.file_kind(path),
            "size": 0 if is_dir else metadata.st_size,
            "modified": datetime.fromtimestamp(metadata.st_mtime).isoformat(timespec="seconds"),
            "created": datetime.fromtimestamp(created).isoformat(timespec="seconds") if created is not None else None,
            "extension": "" if is_dir else path.suffix.lower(),
        }

    @staticmethod
    def unique_path(path):
        if not path.exists():
            return path

        stem = path.stem
        suffix = path.suffix
        index = 2

        while True:
            candidate = path.with_name(f"{stem} ({index}){suffix}")
            if not candidate.exists():
                return candidate
            index += 1

    def ensure_writable(self):
        if self.read_only:
            raise DriveError("DriveLAN is read-only", 403)

    def build_archive(self, source):
        archive_dir = Path(tempfile.gettempdir()) / "drivelan"
        archive_dir.mkdir(parents=True, exist_ok=True)
        archive_path = archive_dir / f"{source.name}-{uuid.uuid4().hex}.zip"

        compression = zipfile.ZIP_DEFLATED if source.is_dir() else zipfile.ZIP_STORED
        with zipfile.ZipFile(archive_path, "w", compression=compression) as archive:
            if source.is_file():
                archive.write(source, source.name)
            else:
                for item in source.rglob("*"):
                    try:
                        if item.is_file() and not self.is_link_like(item):
                            archive.write(item, item.relative_to(source.parent))
                    except OSError:
                        continue

        cleanup_timer = threading.Timer(1800, lambda: archive_path.unlink(missing_ok=True))
        cleanup_timer.daemon = True
        cleanup_timer.start()
        return archive_path
