from flask import Blueprint, g, jsonify, request
from schemas.home import valid_id
from .models import HomeError
from .access import visible_device_ids


def routes(core):
    api = Blueprint('history', __name__)

    @api.get('/api/history')
    def listing():
        device_id = request.args.get('device_id', '')
        try:
            before = int(request.args.get('before', 0))
            limit = int(request.args.get('limit', 100))
        except (ValueError, TypeError):
            raise HomeError('Некорректная страница истории')
        if (request.args.keys() - {'device_id', 'before', 'limit'} or before < 0
                or before > 2**63 - 1 or not 1 <= limit <= 100 or device_id and not valid_id(device_id)):
            raise HomeError('Некорректный фильтр истории')
        ids = visible_device_ids(g.account, core)
        if ids is None:
            return jsonify(core.history.read(device_id=device_id, before=before, limit=limit))
        return jsonify(core.history.read(device_id=device_id, before=before, limit=limit, allowed_devices=ids))

    return api
