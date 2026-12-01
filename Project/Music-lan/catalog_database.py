from __future__ import annotations

import os
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path, PurePosixPath
from threading import Lock
from typing import Callable, Iterable
from audit_logging import log_event
from service_folders import volume_available
from track_files import MusicLibraries
from track_metadata import METADATA_VERSION


SCHEMA_VERSION = 4


def _normalized_relative(value: object) -> str:
    normalized = str(value or "").replace("\\", "/").strip("/")
    if not normalized:
        return ""

    path = PurePosixPath(normalized)
    if path.is_absolute() or ".." in path.parts:
        return ""

    return path.as_posix()


def stable_track_id(value: object) -> str:
    relative_file = _normalized_relative(value)
    if not relative_file:
        return ""

    digest = hashlib.sha256(
        relative_file.casefold().encode("utf-8")
    ).hexdigest()
    return f"trk_{digest}"


class MusicCatalogDatabase:
    def __init__(self, database_path: str | Path):
        self.path = Path(database_path)
        self._connection_status_lock = Lock()
        self._connection_error = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = None
        try:
            connection = sqlite3.connect(self.path, timeout=10)
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA busy_timeout = 10000")
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
        except sqlite3.Error as error:
            if connection is not None:
                connection.close()
            failure = getattr(error, "sqlite_errorname", None) or type(error).__name__
            with self._connection_status_lock:
                if self._connection_error != failure:
                    log_event("musiclan", "MUSIC_DB_UNAVAILABLE",
                              f"database={self.path.name} code={failure} level=ERROR")
                self._connection_error = failure
            error.project_logged = True
            raise
        with self._connection_status_lock:
            if self._connection_error is not None:
                log_event("musiclan", "MUSIC_DB_RECOVERED", f"database={self.path.name}")
                self._connection_error = None
        return connection

    def _initialize(self) -> None:
        with closing(self._connect()) as connection:
            with connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS tracks (
                        file TEXT PRIMARY KEY,
                        track_id TEXT,
                        name TEXT NOT NULL,
                        folder TEXT NOT NULL,
                        duration REAL NOT NULL DEFAULT 0,
                        file_size INTEGER NOT NULL DEFAULT 0,
                        modified_ns INTEGER NOT NULL DEFAULT 0,
                        metadata_json TEXT NOT NULL DEFAULT '{}',
                        metadata_version INTEGER NOT NULL DEFAULT 0
                    );

                    CREATE INDEX IF NOT EXISTS tracks_folder_idx
                    ON tracks(folder);

                    CREATE TABLE IF NOT EXISTS catalog_meta (
                        key TEXT PRIMARY KEY,
                        value TEXT NOT NULL
                    );

                    CREATE TABLE IF NOT EXISTS playback_state (
                        profile_id TEXT PRIMARY KEY,
                        source_kind TEXT NOT NULL DEFAULT '',
                        source_ref TEXT NOT NULL DEFAULT '',
                        track_id TEXT NOT NULL DEFAULT '',
                        queue_index INTEGER NOT NULL DEFAULT 0,
                        position_seconds REAL NOT NULL DEFAULT 0,
                        is_playing INTEGER NOT NULL DEFAULT 0,
                        shuffle_enabled INTEGER NOT NULL DEFAULT 0,
                        repeat_mode TEXT NOT NULL DEFAULT 'off',
                        updated_at REAL NOT NULL DEFAULT 0,
                        playback_revision INTEGER NOT NULL DEFAULT 0
                    );

                    """
                )
                from catalog_artwork import initialize_artwork
                initialize_artwork(connection)
                connection.execute('''CREATE TABLE IF NOT EXISTS folder_profiles (
                    folder TEXT PRIMARY KEY, data TEXT NOT NULL)''')
                connection.execute(
                    """
                    CREATE UNIQUE INDEX IF NOT EXISTS tracks_track_id_idx
                    ON tracks(track_id)
                    """
                )
                connection.execute(
                    """
                    INSERT INTO catalog_meta(key, value)
                    VALUES('schema_version', ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (str(SCHEMA_VERSION),),
                )
                connection.execute(
                    f"PRAGMA user_version = {SCHEMA_VERSION}"
                )

    def load_tracks(self) -> list[dict]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT track_id, file, name, folder, duration, file_size, modified_ns, metadata_json
                FROM tracks
                ORDER BY file COLLATE NOCASE
                """
            ).fetchall()

            profiles = {row['folder']: json.loads(row['data']) for row in
                        connection.execute('SELECT folder, data FROM folder_profiles')}
        from catalog_profiles import track_context
        return [{**self._track_row(row), 'context': track_context(row['file'], profiles)}
                for row in rows]

    def get_track_by_id(self, track_id: object) -> dict | None:
        normalized_id = str(track_id or "").strip()
        if not normalized_id:
            return None

        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT track_id, file, name, folder, duration,
                       file_size, modified_ns, metadata_json
                FROM tracks
                WHERE track_id = ?
                """,
                (normalized_id,),
            ).fetchone()
        return self._track_row(row) if row else None

    def get_track_by_file(self, relative_file: object) -> dict | None:
        normalized_file = _normalized_relative(relative_file)
        if not normalized_file:
            return None

        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                SELECT track_id, file, name, folder, duration,
                       file_size, modified_ns, metadata_json
                FROM tracks
                WHERE file = ?
                """,
                (normalized_file,),
            ).fetchone()
        return self._track_row(row) if row else None

    def existing_track_ids(self, track_ids: Iterable[object]) -> set[str]:
        normalized = list(dict.fromkeys(
            str(track_id or "").strip()
            for track_id in track_ids
            if str(track_id or "").strip()
        ))
        if not normalized:
            return set()

        existing: set[str] = set()
        with closing(self._connect()) as connection:
            for offset in range(0, len(normalized), 900):
                chunk = normalized[offset:offset + 900]
                placeholders = ",".join("?" for _ in chunk)
                rows = connection.execute(
                    f"SELECT track_id FROM tracks WHERE track_id IN ({placeholders})",
                    chunk,
                ).fetchall()
                existing.update(str(row["track_id"]) for row in rows)
        return existing

    @staticmethod
    def _track_row(row: sqlite3.Row) -> dict:
        return {
            "track_id": str(row["track_id"] or ""),
            "file": str(row["file"] or ""),
            "name": str(row["name"] or ""),
            "folder": str(row["folder"] or ""),
            "duration": max(0.0, float(row["duration"] or 0)),
            "file_size": max(0, int(row["file_size"] or 0)),
            "modified_ns": max(0, int(row["modified_ns"] or 0)),
            "metadata": json.loads(row['metadata_json']),
        }

    def count(self) -> int:
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total FROM tracks"
            ).fetchone()
        return int(row["total"] if row else 0)

    def profiles_indexed(self) -> bool:
        with closing(self._connect()) as connection:
            row = connection.execute("SELECT value FROM catalog_meta WHERE key='profile_index_version'").fetchone()
        return row is not None and row['value'] == '1'

    def summary(self) -> dict[str, int]:
        """Count committed tracks and their directories using only catalog rows."""
        with closing(self._connect()) as connection:
            row = connection.execute(
                """
                WITH RECURSIVE directories(path, remainder) AS (
                    SELECT '', file FROM tracks
                    UNION ALL
                    SELECT CASE WHEN path = ''
                                THEN substr(remainder, 1, instr(remainder, '/') - 1)
                                ELSE path || '/' || substr(remainder, 1, instr(remainder, '/') - 1)
                           END,
                           substr(remainder, instr(remainder, '/') + 1)
                    FROM directories WHERE instr(remainder, '/') > 0
                )
                SELECT (SELECT COUNT(*) FROM tracks) AS tracks,
                       COUNT(DISTINCT NULLIF(path, '')) AS folders
                FROM directories
                """
            ).fetchone()
        return {key: int(row[key]) for key in ('tracks', 'folders')}

    def load_scan_cache(self) -> dict[str, dict]:
        with closing(self._connect()) as connection:
            rows = connection.execute(
                """
                SELECT file, name, duration, file_size, modified_ns, metadata_json, metadata_version
                FROM tracks
                """
            ).fetchall()

        return {
            row["file"]: {
                "name": row["name"],
                "duration": float(row["duration"] or 0),
                "file_size": int(row["file_size"] or 0),
                "modified_ns": int(row["modified_ns"] or 0),
                "metadata": json.loads(row['metadata_json']),
                "metadata_version": int(row['metadata_version']),
            }
            for row in rows
        }

    def replace_tracks(
        self,
        tracks: Iterable[dict],
        source_root: str | Path,
        scanned_at: float,
        *,
        folder_profiles: dict | None = None,
    ) -> int:
        rows = []
        for track in tracks:
            relative_file = _normalized_relative(track.get("file"))
            if not relative_file:
                continue
            rows.append(
                (
                    stable_track_id(relative_file),
                    relative_file,
                    str(track.get("name") or PurePosixPath(relative_file).stem),
                    _normalized_relative(track.get("folder")),
                    max(0.0, float(track.get("duration") or 0)),
                    max(0, int(track.get("file_size") or 0)),
                    max(0, int(track.get("modified_ns") or 0)),
                    json.dumps(track.get('metadata') or {},ensure_ascii=False,allow_nan=False),
                    max(0,int(track.get('metadata_version') or 0)),
                )
            )

        with closing(self._connect()) as connection:
            with connection:
                connection.execute("DELETE FROM tracks")
                connection.execute('DELETE FROM folder_profiles')
                connection.executemany('INSERT INTO folder_profiles(folder, data) VALUES (?, ?)',
                    ((folder, json.dumps(data, ensure_ascii=False, allow_nan=False))
                     for folder, data in (folder_profiles or {}).items()))
                if folder_profiles is not None:
                    connection.execute("""INSERT INTO catalog_meta(key, value) VALUES('profile_index_version','1')
                        ON CONFLICT(key) DO UPDATE SET value=excluded.value""")
                connection.executemany(
                    """
                    INSERT INTO tracks(
                        track_id,
                        file,
                        name,
                        folder,
                        duration,
                        file_size,
                        modified_ns, metadata_json, metadata_version
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                connection.executemany(
                    """
                    INSERT INTO catalog_meta(key, value)
                    VALUES(?, ?)
                    ON CONFLICT(key) DO UPDATE SET value = excluded.value
                    """,
                    (
                        ("source_root", str(Path(source_root))),
                        ("scanned_at", str(float(scanned_at))),
                        ("track_count", str(len(rows))),
                    ),
                )

        return len(rows)

    def load_playback_state(self, profile_id: object = "default") -> dict:
        key = str(profile_id or "default").strip() or "default"
        with closing(self._connect()) as connection:
            row = connection.execute(
                "SELECT * FROM playback_state WHERE profile_id = ?",
                (key,),
            ).fetchone()

        if row is None:
            return {
                "profile_id": key,
                "source_kind": "",
                "source_ref": "",
                "track_id": "",
                "queue_index": 0,
                "position_seconds": 0.0,
                "is_playing": False,
                "shuffle_enabled": False,
                "repeat_mode": "off",
                "updated_at": 0.0,
                "playback_revision": 0,
            }
        return self._playback_state_row(row)

    def save_playback_state(
        self,
        profile_id: object,
        state: dict,
        expected_revision: int | None,
    ) -> dict | None:
        key = str(profile_id or "default").strip() or "default"
        payload = state if isinstance(state, dict) else {}

        with closing(self._connect()) as connection:
            with connection:
                connection.execute("BEGIN IMMEDIATE")
                current = connection.execute(
                    "SELECT playback_revision FROM playback_state WHERE profile_id = ?",
                    (key,),
                ).fetchone()
                current_revision = int(
                    current["playback_revision"] if current else 0
                )
                if (
                    expected_revision is not None and
                    int(expected_revision) != current_revision
                ):
                    return None

                next_revision = current_revision + 1
                values = (
                    key,
                    str(payload.get("source_kind") or ""),
                    str(payload.get("source_ref") or ""),
                    str(payload.get("track_id") or ""),
                    max(0, int(payload.get("queue_index") or 0)),
                    max(0.0, float(payload.get("position_seconds") or 0)),
                    1 if payload.get("is_playing") else 0,
                    1 if payload.get("shuffle_enabled") else 0,
                    str(payload.get("repeat_mode") or "off"),
                    max(0.0, float(payload.get("updated_at") or 0)),
                    next_revision,
                )
                connection.execute(
                    """
                    INSERT INTO playback_state(
                        profile_id, source_kind, source_ref, track_id,
                        queue_index, position_seconds, is_playing,
                        shuffle_enabled, repeat_mode, updated_at,
                        playback_revision
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(profile_id) DO UPDATE SET
                        source_kind = excluded.source_kind,
                        source_ref = excluded.source_ref,
                        track_id = excluded.track_id,
                        queue_index = excluded.queue_index,
                        position_seconds = excluded.position_seconds,
                        is_playing = excluded.is_playing,
                        shuffle_enabled = excluded.shuffle_enabled,
                        repeat_mode = excluded.repeat_mode,
                        updated_at = excluded.updated_at,
                        playback_revision = excluded.playback_revision
                    """,
                    values,
                )
                row = connection.execute(
                    "SELECT * FROM playback_state WHERE profile_id = ?",
                    (key,),
                ).fetchone()
        return self._playback_state_row(row)

    @staticmethod
    def _playback_state_row(row: sqlite3.Row) -> dict:
        return {
            "profile_id": str(row["profile_id"]),
            "source_kind": str(row["source_kind"] or ""),
            "source_ref": str(row["source_ref"] or ""),
            "track_id": str(row["track_id"] or ""),
            "queue_index": max(0, int(row["queue_index"] or 0)),
            "position_seconds": max(0.0, float(row["position_seconds"] or 0)),
            "is_playing": bool(row["is_playing"]),
            "shuffle_enabled": bool(row["shuffle_enabled"]),
            "repeat_mode": str(row["repeat_mode"] or "off"),
            "updated_at": max(0.0, float(row["updated_at"] or 0)),
            "playback_revision": max(0, int(row["playback_revision"] or 0)),
        }


def scan_music_catalog(
    music_root: str | Path,
    allowed_folders: Iterable[str],
    audio_extensions: Iterable[str],
    title_reader: Callable[[Path], str],
    duration_reader: Callable[[Path], float],
    existing_tracks: dict[str, dict] | None = None,
    *, include_root: bool = False,
    metadata_reader: Callable[[Path], dict] | None = None,
) -> tuple[list[dict], dict]:
    root = Path(music_root).expanduser().resolve()
    if not root.is_dir():
        raise FileNotFoundError(f"Music folder is unavailable: {root}")

    extensions = {
        str(extension).lower()
        for extension in audio_extensions
    }
    scan_roots = []
    seen_roots = set()

    for value in allowed_folders:
        folder = _normalized_relative(value)
        if not folder:
            continue
        try:
            candidate = (root / Path(folder)).resolve()
            candidate.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            continue
        key = str(candidate).casefold()
        if key in seen_roots or not candidate.is_dir():
            continue
        seen_roots.add(key)
        scan_roots.append((root, candidate, ''))

    if include_root:
        scan_roots = [(root, root, '')]
    extra = music_root.extra if isinstance(music_root, MusicLibraries) else {}
    library_paths = {root}
    for key, path in extra.items():
        try:
            library = path.resolve()
            if library in library_paths or not volume_available(path) or not library.is_dir():
                continue
        except (OSError, RuntimeError, ValueError):
            continue
        library_paths.add(library)
        scan_roots.append((library, library, key + '/'))
    if not scan_roots:
        raise FileNotFoundError("No configured music folders are available")

    tracks = []
    seen_files = set()
    skipped = 0
    reused = 0
    existing_tracks = existing_tracks or {}

    for library_root, scan_root, prefix in scan_roots:
        for directory, _, file_names in os.walk(scan_root):
            directory_path = Path(directory)
            for file_name in file_names:
                file_path = directory_path / file_name
                if file_path.suffix.lower() not in extensions:
                    continue
                try:
                    file_path.resolve().relative_to(library_root)
                    relative_file = prefix + file_path.relative_to(library_root).as_posix()
                    if not prefix and relative_file.partition('/')[0] in extra:
                        continue
                    stat = file_path.stat()
                except (OSError, RuntimeError, ValueError):
                    skipped += 1
                    continue

                file_key = relative_file.casefold()
                if file_key in seen_files:
                    continue
                seen_files.add(file_key)

                cached = existing_tracks.get(relative_file)
                if (
                    cached and
                    int(cached.get("file_size") or 0) == stat.st_size and
                    int(cached.get("modified_ns") or 0) == stat.st_mtime_ns and
                    (metadata_reader is None or cached.get('metadata_version') == METADATA_VERSION)
                ):
                    display_name = cached.get("name") or file_path.stem
                    duration = cached.get("duration") or 0.0
                    metadata = cached.get('metadata') or {}
                    reused += 1
                else:
                    try: metadata = metadata_reader(file_path) if metadata_reader else {}
                    except Exception: metadata = {}
                    if not isinstance(metadata,dict): metadata = {}
                    try:
                        display_name = title_reader(file_path)
                    except Exception:
                        display_name = file_path.stem
                    try:
                        duration = metadata.get('duration') or duration_reader(file_path)
                    except Exception:
                        duration = 0.0

                tracks.append(
                    {
                        "file": relative_file,
                        "name": str(display_name or file_path.stem),
                        "folder": relative_file.split("/", 1)[0]
                        if "/" in relative_file
                        else "",
                        "duration": max(0.0, float(duration or 0)),
                        "file_size": stat.st_size,
                        "modified_ns": stat.st_mtime_ns,
                        "metadata": metadata,
                        "metadata_version": METADATA_VERSION if metadata else 0,
                    }
                )

    tracks.sort(key=lambda item: item["file"].casefold())
    return tracks, {
        "roots": len(scan_roots),
        "tracks": len(tracks),
        "skipped": skipped,
        "reused": reused,
    }
