from __future__ import annotations

from flask import Blueprint, jsonify, request
from common_config import get_user_config_file
from music_preferences import account
from config_errors import JsonStructureError
from schemas.fields import complete
from schemas.music import EQUALIZER


def create_equalizer_blueprint(*, read_preferences, write_preferences) -> Blueprint:
    blueprint = Blueprint("music_equalizer", __name__)

    @blueprint.get("/api/equalizer")
    def get_equalizer():
        return jsonify(read_preferences())

    @blueprint.post("/api/equalizer")
    def save_equalizer():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(ok=False, error="JSON object required"), 400
        changes = payload.get("equalizer", payload)
        try:
            # Validate the request separately from the persisted config.
            complete(changes, EQUALIZER, get_user_config_file(account()['user_id'], 'musiclan'), '$.equalizer')
        except JsonStructureError as error:
            return jsonify(ok=False, error=str(error)), 400

        return jsonify(ok=True, equalizer=write_preferences(changes))

    return blueprint
