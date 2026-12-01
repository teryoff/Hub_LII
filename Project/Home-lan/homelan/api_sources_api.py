from flask import Blueprint, jsonify, request
from . import api_source_store


def routes(core):
    api = Blueprint('api_sources', __name__)

    @api.get('/api/api-sources')
    def listing(): return jsonify(api_source_store.listing(core))

    @api.post('/api/api-sources')
    def add_source(): return jsonify(source=api_source_store.save(core, request.get_json(silent=True))), 201

    @api.put('/api/api-sources/<identity>')
    def edit_source(identity): return jsonify(source=api_source_store.save(core, request.get_json(silent=True), identity))

    @api.delete('/api/api-sources/<identity>')
    def delete_source(identity):
        api_source_store.delete(core, identity)
        return jsonify(ok=True)

    return api
