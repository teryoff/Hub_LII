from __future__ import annotations

from datetime import datetime
from hashlib import sha256
from pathlib import Path
import re

from camera_config import load_camera_config
from service_folders import resolve_folder


RECORDING_SUFFIX = ".mp4"


def _safe_camera_name(value: object) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", str(value))
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ._")
    return cleaned[:80].rstrip(" ._") or "camera"


def recording_folder() -> Path:
    return resolve_folder('camlan', load_camera_config().get('detecter_folder'), writable=True)


def recording_camera_id(filename):
    match = re.fullmatch(r'motion-([0-9a-f]+)--\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}\.mp4', filename)
    if match:
        try:
            return bytes.fromhex(match[1]).decode('utf-8')
        except ValueError:
            pass
    return None


def list_recordings(*, camera_ids=None) -> list[dict[str, object]]:
    config = load_camera_config()
    folder = resolve_folder('camlan', config.get('detecter_folder'), writable=True)
    if not folder.is_dir():
        return []

    camera_names = [
        (_safe_camera_name(camera.get("name")), camera['id'])
        for camera in config.get("ip_cameras", [])
        if isinstance(camera, dict)
    ]
    camera_names.sort(key=lambda item: len(item[0]), reverse=True)
    by_id = {camera['id']: camera['name'] for camera in config['ip_cameras']}

    try:
        paths = list(folder.iterdir())
    except OSError:
        return []

    recordings: list[dict[str, object]] = []
    for path in paths:
        if not path.is_file() or path.suffix.lower() != RECORDING_SUFFIX:
            continue
        camera_id = recording_camera_id(path.name)
        if camera_ids is not None and camera_id not in camera_ids:
            continue
        try:
            stat = path.stat()
        except OSError:
            continue
        stem = path.stem
        legacy_camera = next((identity for prefix, identity in camera_names
                              if stem == prefix or stem.startswith(prefix + "_")), None)
        camera_name = by_id.get(camera_id) or by_id.get(legacy_camera) or "OTHER"
        recordings.append({
            "id": sha256(path.name.encode('utf-8')).hexdigest(),
            "name": path.name,
            "camera": camera_name,
            "camera_id": camera_id or legacy_camera or "other",
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
        })

    recordings.sort(key=lambda item: str(item["modified"]), reverse=True)
    return recordings


def resolve_recording(filename: str, *, camera_ids=None) -> Path | None:
    if not filename or Path(filename).name != filename:
        return None
    if camera_ids is not None and recording_camera_id(filename) not in camera_ids:
        return None

    folder = recording_folder()
    target = (folder / filename).resolve()
    try:
        target.relative_to(folder)
    except ValueError:
        return None

    if target.suffix.lower() != RECORDING_SUFFIX or not target.is_file():
        return None
    return target
