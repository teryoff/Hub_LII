from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from threading import Event, RLock
from typing import Callable, Iterable, Protocol


TrackIdLookup = Callable[[Iterable[str]], set[str]]
BOOKMARK_PROFILE_ID = "default"


class PlaybackStateStore(Protocol):
    def load_playback_state(self, profile_id: object = "default") -> dict:
        ...

    def save_playback_state(
        self,
        profile_id: object,
        state: dict,
        expected_revision: int | None,
    ) -> dict | None:
        ...


class PlaybackSessionError(ValueError):
    pass


class PlaybackSessionNotFound(PlaybackSessionError):
    pass


class PlaybackRevisionConflict(PlaybackSessionError):
    pass


def queue_key(track_ids: Iterable[str]) -> str:
    digest = hashlib.sha256()
    for track_id in track_ids:
        encoded = str(track_id).encode("utf-8")
        digest.update(len(encoded).to_bytes(4, "big"))
        digest.update(encoded)
    return digest.hexdigest()


@dataclass
class PlaybackSession:
    session_id: str
    queue: tuple[str, ...]
    queue_key: str
    automatic_queue: frozenset[str] | None = None
    current_index: int = 0
    position_seconds: float = 0.0
    is_playing: bool = False
    source_kind: str = ""
    source_ref: str = ""
    shuffle_enabled: bool = False
    repeat_mode: str = "off"
    revision: int = 1
    stream_revision: int = 1
    playback_revision: int = 0
    session_created_at: float = field(default_factory=time.time)
    bookmark_updated_at: float = 0.0
    updated_at: float = field(default_factory=time.time)
    stream_cancel: Event = field(default_factory=Event, repr=False)


class PlaybackSessionManager:
    def __init__(
        self,
        existing_track_ids: TrackIdLookup,
        state_store: PlaybackStateStore | None = None,
        window_size: int = 3,
        max_queue_size: int = 20000,
    ):
        self._existing_track_ids = existing_track_ids
        self._state_store = state_store
        self._window_size = max(1, int(window_size))
        self._max_queue_size = max(1, int(max_queue_size))
        self._sessions: dict[str, PlaybackSession] = {}
        self._lock = RLock()

    @staticmethod
    def normalize_session_id(value: object) -> str:
        session_id = str(value or "").strip()
        if not session_id or len(session_id) > 128:
            raise PlaybackSessionError("invalid_session_id")
        if not all(character.isalnum() or character in "-_." for character in session_id):
            raise PlaybackSessionError("invalid_session_id")
        return session_id

    def configure(
        self,
        session_id: object,
        track_ids: Iterable[object],
        *,
        start_track_id: object = "",
        start_index: int | None = None,
        source_kind: object = "",
        source_ref: object = "",
        shuffle_enabled: bool | None = None,
        repeat_mode: object | None = None,
        position_seconds: float = 0.0,
        is_playing: bool = False,
        restore_from_bookmark: bool = True,
        bookmark_activity: bool = False,
        expected_revision: int | None = None,
        automatic_track_ids: Iterable[str] | None = None,
    ) -> dict:
        key = self.normalize_session_id(session_id)
        requested = tuple(
            str(track_id or "").strip()
            for track_id in track_ids
            if str(track_id or "").strip()
        )
        if not requested:
            raise PlaybackSessionError("empty_queue")
        if len(requested) > self._max_queue_size:
            raise PlaybackSessionError("queue_too_large")

        known = self._existing_track_ids(requested)
        queue = tuple(track_id for track_id in requested if track_id in known)
        if not queue:
            raise PlaybackSessionError("no_known_tracks")

        with self._lock:
            current = self._sessions.get(key)
            self._check_revision(current, expected_revision)
            bookmark = self._load_bookmark()
            selected_id = str(start_track_id or "").strip()
            restored_bookmark = bool(
                current is None and
                restore_from_bookmark and
                bookmark.get("track_id") in queue
            )
            if restored_bookmark:
                selected_id = str(bookmark["track_id"])
                position_seconds = bookmark.get("position_seconds", 0.0)
                source_kind = bookmark.get("source_kind", source_kind)
                source_ref = bookmark.get("source_ref", source_ref)

            if selected_id:
                try:
                    selected_index = queue.index(selected_id)
                except ValueError as error:
                    raise PlaybackSessionError(
                        "start_track_not_in_queue"
                    ) from error
            elif start_index is None:
                selected_index = 0
            else:
                selected_index = max(0, min(int(start_index), len(queue) - 1))

            selected_repeat = repeat_mode
            if selected_repeat is None and restored_bookmark:
                selected_repeat = bookmark.get("repeat_mode", "off")
            repeat = str(selected_repeat or "off").strip().lower()
            if repeat not in {"off", "all", "one"}:
                raise PlaybackSessionError("invalid_repeat_mode")

            selected_shuffle = shuffle_enabled
            if selected_shuffle is None and restored_bookmark:
                selected_shuffle = bookmark.get("shuffle_enabled", False)

            next_revision = (current.revision + 1) if current else 1
            next_stream_revision = (current.stream_revision + 1) if current else 1
            if current is not None:
                current.stream_cancel.set()
            session = PlaybackSession(
                session_id=key,
                queue=queue,
                queue_key=queue_key(queue),
                automatic_queue=frozenset(queue if automatic_track_ids is None else automatic_track_ids),
                current_index=selected_index,
                position_seconds=max(0.0, float(position_seconds or 0)),
                is_playing=bool(is_playing),
                source_kind=str(source_kind or ""),
                source_ref=str(source_ref or ""),
                shuffle_enabled=bool(selected_shuffle),
                repeat_mode=repeat,
                revision=next_revision,
                stream_revision=next_stream_revision,
                playback_revision=max(
                    0,
                    int(bookmark.get("playback_revision") or 0),
                ),
                session_created_at=(
                    current.session_created_at
                    if current is not None
                    else time.time()
                ),
                bookmark_updated_at=max(
                    0.0,
                    float(bookmark.get("updated_at") or 0.0),
                ),
            )
            if bookmark_activity:
                self._persist_bookmark(session)
            self._sessions[key] = session
            snapshot = self._snapshot(session)
            snapshot["dropped_tracks"] = len(requested) - len(queue)
            return snapshot

    def snapshot(self, session_id: object) -> dict:
        key = self.normalize_session_id(session_id)
        with self._lock:
            return self._snapshot(self._require(key))

    def control(
        self,
        session_id: object,
        action: object,
        *,
        track_id: object = "",
        track_ids: Iterable[object] | None = None,
        queue_index: int | None = None,
        position_seconds: float | None = None,
        repeat_mode: object | None = None,
        shuffle_enabled: bool | None = None,
        is_playing: bool | None = None,
        expected_revision: int | None = None,
    ) -> dict:
        key = self.normalize_session_id(session_id)
        command = str(action or "").strip().lower()
        with self._lock:
            session = self._require(key)
            self._check_revision(session, expected_revision)

            reconnect = False
            if command == "next":
                next_index = self._next_index(session, automatic=False)
                reconnect = True
                if next_index is None:
                    session.is_playing = False
                else:
                    session.current_index = next_index
                    session.position_seconds = 0.0
            elif command == "previous":
                session.current_index = (
                    len(session.queue) - 1
                    if session.current_index == 0 and session.repeat_mode == "all"
                    else max(0, session.current_index - 1)
                )
                session.position_seconds = 0.0
                reconnect = True
            elif command == "select":
                selected_id = str(track_id or "").strip()
                if selected_id:
                    try:
                        session.current_index = session.queue.index(selected_id)
                    except ValueError as error:
                        raise PlaybackSessionError("track_not_in_queue") from error
                elif queue_index is not None:
                    index = int(queue_index)
                    if index < 0 or index >= len(session.queue):
                        raise PlaybackSessionError("queue_index_out_of_range")
                    session.current_index = index
                else:
                    raise PlaybackSessionError("missing_track_selection")
                session.position_seconds = 0.0
                if type(is_playing) is bool:
                    session.is_playing = is_playing
                reconnect = True
            elif command == "seek":
                if position_seconds is None:
                    raise PlaybackSessionError("missing_seek_position")
                session.position_seconds = max(0.0, float(position_seconds))
                reconnect = True
            elif command == "play":
                session.is_playing = True
            elif command == "pause":
                session.is_playing = False
            elif command == "repeat":
                repeat = str(repeat_mode or "off").strip().lower()
                if repeat not in {"off", "all", "one"}:
                    raise PlaybackSessionError("invalid_repeat_mode")
                session.repeat_mode = repeat
            elif command == "queue_after_current":
                if not isinstance(track_ids, (list, tuple)):
                    raise PlaybackSessionError("queue_must_be_a_list")
                requested = tuple(
                    str(value or "").strip()
                    for value in (track_ids or ())
                    if str(value or "").strip()
                )
                if len(requested) > self._max_queue_size:
                    raise PlaybackSessionError("queue_too_large")

                known = self._existing_track_ids(requested)
                selected = tuple(
                    value for value in requested if value in known
                )
                if requested and not selected:
                    raise PlaybackSessionError("no_known_tracks")

                current_id = session.queue[session.current_index]
                if current_id in selected:
                    session.queue = selected
                    session.current_index = selected.index(current_id)
                else:
                    prefix = session.queue[:session.current_index + 1]
                    prefix_ids = set(prefix)
                    session.queue = (
                        *prefix,
                        *(value for value in selected if value not in prefix_ids),
                    )
                    session.current_index = len(prefix) - 1
                session.queue_key = queue_key(session.queue)
                session.automatic_queue = frozenset(selected)
                if shuffle_enabled is not None:
                    session.shuffle_enabled = bool(shuffle_enabled)
            else:
                raise PlaybackSessionError("unknown_action")

            self._touch(session, reconnect=reconnect)
            if command != "queue_after_current":
                self._persist_bookmark(session)
            return self._snapshot(session)

    def advance_automatically(self, session_id: object) -> dict:
        key = self.normalize_session_id(session_id)
        with self._lock:
            session = self._require(key)
            next_index = self._next_index(session, automatic=True)
            if next_index is None:
                session.is_playing = False
            else:
                session.current_index = next_index
                session.position_seconds = 0.0
            self._touch(session, reconnect=False)
            self._persist_bookmark(session)
            return self._snapshot(session)

    def report_stream_position(
        self,
        session_id: object,
        track_id: object,
        position_seconds: float,
    ) -> dict:
        key = self.normalize_session_id(session_id)
        reported_track = str(track_id or "").strip()
        with self._lock:
            session = self._require(key)
            if session.queue[session.current_index] != reported_track:
                return self._snapshot(session)
            session.position_seconds = max(0.0, float(position_seconds))
            session.updated_at = time.time()
            self._persist_bookmark(session)
            return self._snapshot(session)

    def restored_state(self, profile_id: object) -> dict:
        self.normalize_session_id(profile_id)
        if self._state_store is None:
            return {
                "profile_id": BOOKMARK_PROFILE_ID,
                "playback_revision": 0,
            }
        return self._load_bookmark()

    def stream_token(self, session_id: object) -> tuple[int, Event]:
        key = self.normalize_session_id(session_id)
        with self._lock:
            session = self._require(key)
            return session.stream_revision, session.stream_cancel

    def delete(self, session_id: object) -> bool:
        key = self.normalize_session_id(session_id)
        with self._lock:
            session = self._sessions.pop(key, None)
            if session is None:
                return False
            session.stream_cancel.set()
            return True

    def _touch(self, session: PlaybackSession, *, reconnect: bool) -> None:
        session.revision += 1
        session.updated_at = time.time()
        if reconnect:
            session.stream_cancel.set()
            session.stream_cancel = Event()
            session.stream_revision += 1

    def _load_bookmark(self) -> dict:
        if self._state_store is None:
            return {
                "profile_id": BOOKMARK_PROFILE_ID,
                "playback_revision": 0,
                "updated_at": 0.0,
            }
        return self._state_store.load_playback_state(BOOKMARK_PROFILE_ID)

    def _persist_bookmark(self, session: PlaybackSession) -> None:
        if self._state_store is None:
            return
        current = self._load_bookmark()
        saved = self._state_store.save_playback_state(
            BOOKMARK_PROFILE_ID,
            {
                "source_kind": session.source_kind,
                "source_ref": session.source_ref,
                "track_id": session.queue[session.current_index],
                "queue_index": session.current_index,
                "position_seconds": session.position_seconds,
                "is_playing": session.is_playing,
                "shuffle_enabled": session.shuffle_enabled,
                "repeat_mode": session.repeat_mode,
                "updated_at": session.updated_at,
            },
            expected_revision=max(
                0,
                int(current.get("playback_revision") or 0),
            ),
        )
        if saved is None:
            raise PlaybackRevisionConflict("stale_playback_state_revision")
        session.playback_revision = max(
            0,
            int(saved.get("playback_revision") or 0),
        )
        session.bookmark_updated_at = max(
            0.0,
            float(saved.get("updated_at") or 0.0),
        )

    @staticmethod
    def _check_revision(
        session: PlaybackSession | None,
        expected_revision: int | None,
    ) -> None:
        if expected_revision is None:
            return
        current_revision = session.revision if session else 0
        if int(expected_revision) != current_revision:
            raise PlaybackRevisionConflict("stale_playback_revision")

    def _require(self, session_id: str) -> PlaybackSession:
        session = self._sessions.get(session_id)
        if session is None:
            raise PlaybackSessionNotFound("session_not_found")
        return session

    @staticmethod
    def _next_index(session: PlaybackSession, *, automatic: bool) -> int | None:
        eligible = session.automatic_queue
        if (automatic and session.repeat_mode == "one"
                and (eligible is None or session.queue[session.current_index] in eligible)):
            return session.current_index
        for offset in range(1, len(session.queue) + 1):
            candidate = session.current_index + offset
            if candidate >= len(session.queue):
                if session.repeat_mode != "all":
                    break
                candidate %= len(session.queue)
            if eligible is None or session.queue[candidate] in eligible:
                return candidate
        return None

    def _window(self, session: PlaybackSession) -> list[str]:
        result = []
        index = session.current_index
        examined = 0
        while len(result) < self._window_size and examined < len(session.queue):
            if index >= len(session.queue):
                if session.repeat_mode != "all":
                    break
                index = 0
            if (index == session.current_index or session.automatic_queue is None
                    or session.queue[index] in session.automatic_queue):
                result.append(session.queue[index])
            index += 1
            examined += 1
            if index == session.current_index:
                break
        return result

    def _snapshot(self, session: PlaybackSession) -> dict:
        return {
            "session_id": session.session_id,
            "queue_key": session.queue_key,
            "queue_length": len(session.queue),
            "current_index": session.current_index,
            "current_track_id": session.queue[session.current_index],
            "position_seconds": session.position_seconds,
            "is_playing": session.is_playing,
            "source_kind": session.source_kind,
            "source_ref": session.source_ref,
            "shuffle_enabled": session.shuffle_enabled,
            "repeat_mode": session.repeat_mode,
            "revision": session.revision,
            "stream_revision": session.stream_revision,
            "playback_revision": session.playback_revision,
            "session_created_at": session.session_created_at,
            "bookmark_updated_at": session.bookmark_updated_at,
            "updated_at": session.updated_at,
            "window": self._window(session),
        }
