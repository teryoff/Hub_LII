from __future__ import annotations

import time
from dataclasses import dataclass
from threading import Event
from typing import Callable, Iterator

from mp3_frames import Mp3TrackProbe
from mp3_frames import iter_mp3_chunks
from mp3_frames import probe_mp3
from mp3_frames import seek_frame_offset
from playback_session import PlaybackSessionManager
from playback_tracks import TrackCatalogResolver


@dataclass(frozen=True)
class PreparedTrack:
    track_id: str
    duration_seconds: float
    probe: Mp3TrackProbe


class ContinuousMp3PlaybackStream:
    def __init__(
        self,
        manager: PlaybackSessionManager,
        resolver: TrackCatalogResolver,
        *,
        max_ahead_seconds: float = 1.5,
    ):
        self.manager = manager
        self.resolver = resolver
        self.max_ahead_seconds = max(0.25, float(max_ahead_seconds))

    def prepare(self, track_id: object) -> PreparedTrack | None:
        resolved = self.resolver.resolved(track_id)
        if resolved is None:
            return None
        record, path = resolved
        probe = probe_mp3(path)
        if probe is None:
            return None
        return PreparedTrack(
            track_id=str(record.get("track_id") or ""),
            duration_seconds=max(0.0, float(record.get("duration") or 0)),
            probe=probe,
        )

    def iter_session(
        self,
        session_id: str,
        stream_revision: int,
        cancel_event: Event,
        *,
        on_change: Callable[[dict], None] | None = None,
    ) -> Iterator[bytes]:
        media_deadline = time.monotonic()
        prepared_next: PreparedTrack | None = None
        last_position_report = time.monotonic()
        consecutive_unplayable = 0

        while not cancel_event.is_set():
            state = self.manager.snapshot(session_id)
            if int(state["stream_revision"]) != int(stream_revision):
                break
            if not state.get("is_playing"):
                if cancel_event.wait(0.05):
                    return
                continue

            current_id = str(state["current_track_id"])
            if prepared_next is not None and prepared_next.track_id == current_id:
                current = prepared_next
            else:
                current = self.prepare(current_id)
            prepared_next = self._prepare_next(state, current_id)

            if current is None:
                consecutive_unplayable += 1
                if consecutive_unplayable >= int(state.get("queue_length") or 1):
                    paused = self.manager.control(session_id, "pause")
                    if on_change:
                        on_change(paused)
                    break
                advanced = self.manager.advance_automatically(session_id)
                if on_change:
                    on_change(advanced)
                if advanced["current_track_id"] == current_id:
                    break
                continue

            consecutive_unplayable = 0

            start_offset = seek_frame_offset(
                current.probe,
                float(state.get("position_seconds") or 0),
                current.duration_seconds,
            )
            if start_offset is None:
                break

            yielded_audio = False
            streamed_position = float(state.get("position_seconds") or 0)
            for chunk in iter_mp3_chunks(
                current.probe,
                start_offset=start_offset,
            ):
                if cancel_event.is_set():
                    return
                while not cancel_event.is_set():
                    live_state = self.manager.snapshot(session_id)
                    if int(live_state["stream_revision"]) != int(stream_revision):
                        return
                    if live_state.get("is_playing"):
                        break
                    if cancel_event.wait(0.05):
                        return
                wait_for = media_deadline - self.max_ahead_seconds - time.monotonic()
                if wait_for > 0 and cancel_event.wait(wait_for):
                    return
                yield chunk.data
                yielded_audio = True
                streamed_position += chunk.duration_seconds
                media_deadline = max(media_deadline, time.monotonic())
                media_deadline += chunk.duration_seconds
                now = time.monotonic()
                if now - last_position_report >= 5.0:
                    self.manager.report_stream_position(
                        session_id,
                        current_id,
                        streamed_position,
                    )
                    last_position_report = now

            if cancel_event.is_set():
                return
            self.manager.report_stream_position(
                session_id,
                current_id,
                streamed_position,
            )
            advanced = self.manager.advance_automatically(session_id)
            if on_change:
                on_change(advanced)
            if (
                not yielded_audio
                or advanced["current_track_id"] == current_id
                and advanced["repeat_mode"] != "one"
            ):
                return

    def _prepare_next(
        self,
        state: dict,
        current_id: str,
    ) -> PreparedTrack | None:
        window = [str(value) for value in state.get("window", [])]
        for track_id in window:
            if track_id != current_id:
                return self.prepare(track_id)
        if state.get("repeat_mode") == "one":
            return self.prepare(current_id)
        return None
