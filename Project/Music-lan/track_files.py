from __future__ import annotations

from hashlib import sha256
from os.path import abspath, normcase
from pathlib import Path, PureWindowsPath
from typing import Any


TRACK_IDENTIFIER_KEYS = (
    "file",
    "path",
    "track",
)


class MusicLibraries:
    """Сохраняем идентификаторы основной библиотеки. У каждой дополнительной библиотеки свой префикс."""
    def __init__(self, primary, folders):
        self.primary = primary
        self.extra = {}
        self.relative = []
        for value in folders:
            try:
                path = Path(value.strip()).expanduser()
            except RuntimeError:
                continue
            if path.is_absolute():
                path = Path(abspath(path))
                key = '@music-' + sha256(normcase(str(path)).encode()).hexdigest()[:16]
                self.extra[key] = path
            elif not PureWindowsPath(value).drive:
                self.relative.append(value)

    def __fspath__(self):
        return str(Path(self.primary))


def track_library(root, identifier):
    prefix, _, relative = identifier.partition('/')
    if isinstance(root, MusicLibraries) and prefix in root.extra:
        return root.extra[prefix], relative, prefix + '/'
    return root, identifier, ''


def extract_track_identifier(value: Any) -> str:
    if isinstance(value, str):
        return value

    if isinstance(value, dict):
        for key in TRACK_IDENTIFIER_KEYS:
            candidate = value.get(key)
            if isinstance(candidate, str):
                return candidate

    return ""


def resolve_track_path(
    root: str | Path,
    value: Any,
) -> Path | None:
    candidate = resolve_catalog_track_candidate(
        root,
        value,
    )
    if candidate is None:
        return None

    try:
        resolved = candidate.resolve()
        library, _, _ = track_library(root, extract_track_identifier(value))
        root_path = Path(library).expanduser().resolve()
        resolved.relative_to(root_path)
    except (OSError, RuntimeError, ValueError):
        return None

    if resolved.is_file():
        return resolved

    return None


def resolve_catalog_track_candidate(
    root: str | Path,
    value: Any,
) -> Path | None:
    library, identifier, _ = track_library(root, extract_track_identifier(value))
    if not identifier or "\x00" in identifier:
        return None

    root_path = Path(library).expanduser().absolute()
    relative_path = Path(identifier)
    if (
        relative_path.is_absolute()
        or PureWindowsPath(identifier).drive
        or '..' in PureWindowsPath(identifier).parts
        or ".." in relative_path.parts
    ):
        return None

    try:
        candidate = (root_path / relative_path).absolute()
        candidate.relative_to(root_path)
    except (OSError, RuntimeError, ValueError):
        return None

    return candidate


def track_identifier_for_path(
    root: str | Path,
    path: str | Path,
) -> str:
    root_path = Path(root).expanduser().resolve()
    resolved = Path(path).resolve()
    return resolved.relative_to(root_path).as_posix()


def resolve_track_identifier(
    root: str | Path,
    value: Any,
) -> str:
    path = resolve_track_path(
        root,
        value,
    )
    if path is None:
        return ""

    library, _, prefix = track_library(root, extract_track_identifier(value))
    return prefix + track_identifier_for_path(library, path)
