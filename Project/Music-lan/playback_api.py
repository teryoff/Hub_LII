from __future__ import annotations

from flask import Blueprint, jsonify

from audio_stream import stream_audio_file
from playback_tracks import TrackCatalogResolver


def create_track_playback_blueprint(resolver: TrackCatalogResolver) -> Blueprint:
    blueprint = Blueprint("track_playback_api", __name__)

    @blueprint.route(
        "/api/playback/tracks/<track_id>/audio",
        methods=["GET", "HEAD"],
    )
    def playback_track_audio(track_id: str):
        path = resolver.path(track_id)
        if path is None:
            return jsonify({"error": "track_not_found"}), 404
        return stream_audio_file(path)

    return blueprint
