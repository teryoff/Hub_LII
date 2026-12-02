from __future__ import annotations

from pathlib import PurePosixPath
from typing import Callable, Iterable

ExistingTrackLookup = Callable[[Iterable[str]], set[str]]


class MusicLikesStore:
    """Поиск трека выполняет MusicLAN. Восстановление, блокировки и запись выполняет Common."""
    SHORTCUT_TYPES = {"folder", "album", "artist", "playlist"}

    def __init__(self, existing_track_ids: ExistingTrackLookup, transaction):
        self._existing_track_ids = existing_track_ids
        self._transaction = transaction

    def track_ids(self) -> list[str]:
        requested = self._transaction()["tracks"]
        known = self._existing_track_ids(requested)
        # Временно исчезнувшая строка каталога не должна стирать сохранённое предпочтение.
        return [track_id for track_id in requested if track_id in known]

    def set_track_liked(self, track_id: object, liked: bool) -> bool:
        normalized = str(track_id or "").strip()
        if not normalized:
            raise ValueError("invalid_track_id")
        if normalized not in self._existing_track_ids([normalized]):
            raise ValueError("unknown_track_id")
        def change(payload):
            tracks = payload["tracks"]
            if liked and normalized not in tracks:
                tracks.append(normalized)
            elif not liked and normalized in tracks:
                tracks.remove(normalized)
        self._transaction(change)
        return liked

    def shortcuts(self) -> list[dict]:
        return self._transaction()["shortcuts"]

    def set_shortcut_liked(self, shortcut_type: object, identifier: object,
                           name: object = "", liked: bool = True) -> bool:
        shortcut = self._shortcut(shortcut_type, identifier, name)
        def change(payload):
            shortcuts = payload["shortcuts"]
            matching = next((item for item in shortcuts
                if item["type"] == shortcut["type"] and
                item["id"].casefold() == shortcut["id"].casefold()), None)
            if liked and matching is None:
                shortcuts.append(shortcut)
            elif liked:
                matching["name"] = shortcut["name"]
            elif matching is not None:
                shortcuts.remove(matching)
        self._transaction(change)
        return liked

    @classmethod
    def _shortcut(
        cls,
        shortcut_type: object,
        identifier: object,
        name: object,
    ) -> dict:
        kind = str(shortcut_type or "").strip().lower()
        if kind not in cls.SHORTCUT_TYPES:
            raise ValueError("invalid_shortcut_type")
        shortcut_id = cls._shortcut_id(identifier)
        if not shortcut_id:
            raise ValueError("invalid_shortcut_id")
        label = str(name or "").strip() or PurePosixPath(shortcut_id).name
        return {"type": kind, "id": shortcut_id, "name": label}

    @staticmethod
    def _shortcut_id(value: object) -> str:
        normalized = str(value or "").replace("\\", "/").strip("/")
        if not normalized:
            return ""
        path = PurePosixPath(normalized)
        if path.is_absolute() or any(part in {".", ".."} for part in path.parts):
            return ""
        return path.as_posix()
