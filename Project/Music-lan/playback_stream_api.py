from __future__ import annotations

from flask import Blueprint, Response, g, jsonify, request, stream_with_context

from playback_session import PlaybackSessionError
from playback_session import PlaybackSessionManager
from playback_stream import ContinuousMp3PlaybackStream


def create_playback_stream_blueprint(
    manager: PlaybackSessionManager,
    transport: ContinuousMp3PlaybackStream,
    on_change=None,
) -> Blueprint:
    blueprint = Blueprint("playback_stream_api", __name__)

    @blueprint.get("/api/playback/sessions/<session_id>/stream")
    def playback_session_stream(session_id: str):
        try:
            current_revision, cancel_event = manager.stream_token(session_id)
            requested_revision = request.args.get("v", type=int)
            if (
                requested_revision is not None
                and requested_revision != current_revision
            ):
                return jsonify({
                    "error": "stale_stream_revision",
                    "stream_revision": current_revision,
                }), 409

            options = {}
            if on_change:
                account = g.account["user_id"]
                options["on_change"] = lambda state: on_change(account, state)
            generator = transport.iter_session(
                session_id,
                current_revision,
                cancel_event,
                **options,
            )
            response = Response(
                stream_with_context(generator),
                status=200,
                mimetype="audio/mpeg",
                direct_passthrough=True,
            )
            response.headers["Accept-Ranges"] = "none"
            response.headers["Cache-Control"] = "no-store, no-transform"
            response.headers["X-Accel-Buffering"] = "no"
            response.headers["X-Playback-Stream-Revision"] = str(
                current_revision
            )
            return response
        except PlaybackSessionError as error:
            return jsonify({"error": str(error)}), 404

    return blueprint
