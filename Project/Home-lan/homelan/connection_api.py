"""Administrator-owned coordinator endpoint and defaults for new LAN connections."""
from flask import Blueprint, jsonify, request
from . import coordinator


def routes(core):
    api = Blueprint('connections', __name__)

    @api.get('/api/zigbee/coordinator')
    def get_coordinator():
        return jsonify(settings=coordinator.public_settings(core))

    @api.patch('/api/zigbee/coordinator')
    def save_coordinator():
        return jsonify(coordinator.save_settings(core, request.get_json(silent=True)))

    @api.get('/api/lan/settings')
    def get_lan():
        settings = core.store.config()['integrations']['lan']
        return jsonify(settings={key: settings[key] for key in ('device_http_port', 'discovery_port')})

    return api
