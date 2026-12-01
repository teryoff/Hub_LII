"""Admin-only reset of the shared drawing, including when BoardLAN is stopped."""
from flask import abort, g, jsonify
from common_config import update_named_config


def install_board_routes(app):
    @app.post('/api/board/reset')
    def reset_board():
        if not g.account['is_admin']:
            abort(404)

        def clear(document):
            document['generation'] += 1
            document['revision'] = 0
            document['strokes'] = []

        update_named_config('boardlan_drawing', clear)
        g.auth_audit = {'action': 'BOARD_RESET', 'target_id': 'boardlan'}
        return jsonify(success=True)
