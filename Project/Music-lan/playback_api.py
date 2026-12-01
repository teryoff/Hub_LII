from __future__ import annotations

from pathlib import Path
from typing import Callable

from flask import Blueprint, Response, jsonify, send_file

from audio_stream import stream_audio_file
from playback_tracks import TrackCatalogResolver


ArtworkReader = Callable[[Path], tuple[bytes, str] | None]


def create_track_playback_blueprint(
    resolver: TrackCatalogResolver,
    artwork_reader: ArtworkReader,
    fallback_artwork_path: str | Path,
) -> Blueprint:
    blueprint = Blueprint("track_playback_api", __name__)
    fallback_path = Path(fallback_artwork_path)

    def missing_track():
        return jsonify({"error": "track_not_found"}), 404

    def fallback_artwork(source: str):
        response = send_file(
            fallback_path,
            conditional=True,
            max_age=300,
        )
        response.headers["Cache-Control"] = "private, max-age=300"
        response.headers["X-Music-Artwork-Source"] = source
        return response

    @blueprint.get("/api/playback/tracks/<track_id>")
    def playback_track_metadata(track_id: str):
        record = resolver.record(track_id)
        if record is None:
            return missing_track()
        return jsonify(resolver.public_record(record))

    @blueprint.route(
        "/api/playback/tracks/<track_id>/audio",
        methods=["GET", "HEAD"],
    )
    def playback_track_audio(track_id: str):
        path = resolver.path(track_id)
        if path is None:
            return missing_track()
        return stream_audio_file(path)

    @blueprint.route(
        "/api/playback/tracks/<track_id>/artwork",
        methods=["GET", "HEAD"],
    )
    def playback_track_artwork(track_id: str):
        path = resolver.path(track_id)
        if path is None:
            return fallback_artwork("fallback-file-not-found")

        artwork = artwork_reader(path)
        if artwork is None:
            return fallback_artwork("fallback-no-apic")

        data, mime = artwork
        response = Response(data, mimetype=mime)
        response.headers["Cache-Control"] = "private, max-age=300"
        response.headers["Content-Length"] = str(len(data))
        response.headers["X-Music-Artwork-Source"] = "embedded-apic"
        return response

    return blueprint
