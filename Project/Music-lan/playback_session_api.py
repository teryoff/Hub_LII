from __future__ import annotations

from flask import Blueprint, g, jsonify, request

from playback_session import PlaybackRevisionConflict
from playback_session import PlaybackSessionError
from playback_session import PlaybackSessionManager
from playback_session import PlaybackSessionNotFound


def create_playback_session_blueprint(
    manager: PlaybackSessionManager,
    automatic_tracks=None,
    connect_ticket=None,
) -> Blueprint:
    blueprint = Blueprint("playback_session_api", __name__)

    def error_response(error: PlaybackSessionError):
        if isinstance(error, PlaybackSessionNotFound):
            status = 404
        elif isinstance(error, PlaybackRevisionConflict):
            status = 409
        else:
            status = 400
        return jsonify({"error": str(error)}), status

    @blueprint.route(
        "/api/playback/sessions/<session_id>",
        methods=["GET", "PUT", "DELETE"],
    )
    def playback_session(session_id: str):
        try:
            if request.method == "GET":
                payload = manager.snapshot(session_id)
                if connect_ticket:
                    payload["connect_ticket"] = connect_ticket(g.account["user_id"], payload["session_id"])
                return jsonify(payload)
            if request.method == "DELETE":
                if not manager.delete(session_id):
                    raise PlaybackSessionNotFound("session_not_found")
                return jsonify({"deleted": True})

            payload = request.get_json(silent=True) or {}
            if not isinstance(payload, dict):
                raise PlaybackSessionError("invalid_payload")
            queue = payload.get("queue")
            if not isinstance(queue, list):
                raise PlaybackSessionError("queue_must_be_a_list")
            state = manager.configure(
                session_id,
                queue,
                start_track_id=payload.get("track_id", ""),
                start_index=payload.get("index"),
                source_kind=payload.get("source_kind", ""),
                source_ref=payload.get("source_ref", ""),
                shuffle_enabled=payload.get("shuffle_enabled"),
                repeat_mode=payload.get("repeat_mode"),
                position_seconds=payload.get("position_seconds", 0),
                is_playing=payload.get("is_playing", False),
                restore_from_bookmark=payload.get(
                    "restore_from_bookmark",
                    True,
                ),
                bookmark_activity=payload.get("bookmark_activity", False),
                expected_revision=payload.get("expected_revision"),
                automatic_track_ids=automatic_tracks(queue) if automatic_tracks else None,
            )
            if connect_ticket:
                state["connect_ticket"] = connect_ticket(g.account["user_id"], state["session_id"])
            return jsonify(state)
        except PlaybackSessionError as error:
            return error_response(error)

    @blueprint.post("/api/playback/sessions/<session_id>/control")
    def playback_session_control(session_id: str):
        payload = request.get_json(silent=True) or {}
        try:
            if not isinstance(payload, dict):
                raise PlaybackSessionError("invalid_payload")
            return jsonify(manager.control(
                session_id,
                payload.get("action", ""),
                track_id=payload.get("track_id", ""),
                track_ids=(automatic_tracks(payload['queue'])
                    if automatic_tracks and payload.get('action') == 'queue_after_current'
                    and isinstance(payload.get('queue'), list) else payload.get('queue')),
                queue_index=payload.get("index"),
                position_seconds=payload.get("position_seconds"),
                repeat_mode=payload.get("repeat_mode"),
                shuffle_enabled=payload.get("shuffle_enabled"),
                is_playing=payload.get("is_playing"),
                expected_revision=payload.get("expected_revision"),
            ))
        except PlaybackSessionError as error:
            return error_response(error)

    @blueprint.get("/api/playback/state/<profile_id>")
    def playback_saved_state(profile_id: str):
        try:
            return jsonify(manager.restored_state(profile_id))
        except PlaybackSessionError as error:
            return error_response(error)

    return blueprint
