from __future__ import annotations

from pathlib import Path
from typing import Protocol

from track_files import resolve_track_path


class TrackCatalog(Protocol):
    def get_track_by_id(self, track_id: object) -> dict | None:
        ...


class TrackCatalogResolver:
    def __init__(self, catalog: TrackCatalog, music_root: str | Path):
        self.catalog = catalog
        self._music_root = music_root

    @property
    def music_root(self):
        return Path(self._music_root).expanduser()

    @music_root.setter
    def music_root(self, value):
        self._music_root = value

    def record(self, track_id: object) -> dict | None:
        normalized_id = str(track_id or "").strip()
        if not normalized_id:
            return None
        return self.catalog.get_track_by_id(normalized_id)

    def path(self, track_id: object) -> Path | None:
        record = self.record(track_id)
        if record is None:
            return None
        return resolve_track_path(
            self._music_root,
            record.get("file", ""),
        )

    def resolved(self, track_id: object) -> tuple[dict, Path] | None:
        record = self.record(track_id)
        if record is None:
            return None
        path = resolve_track_path(
            self._music_root,
            record.get("file", ""),
        )
        if path is None:
            return None
        return record, path

    @staticmethod
    def public_record(record: dict) -> dict:
        return {
            "track_id": str(record.get("track_id") or ""),
            "name": str(record.get("name") or ""),
            "folder": str(record.get("folder") or ""),
            "duration": max(0.0, float(record.get("duration") or 0)),
            "file_size": max(0, int(record.get("file_size") or 0)),
            "metadata": dict(record.get('metadata') or {}),
        }
