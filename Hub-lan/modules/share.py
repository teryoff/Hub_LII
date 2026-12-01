"""Admin maintenance without starting or importing the ShareLAN web application."""
from pathlib import Path
import sys

from flask import abort, g, jsonify
from audit_logging import log_event


def install_share_routes(app):
    source = str(Path(__file__).resolve().parents[2] / 'Project/Share-lan')
    if source not in sys.path:
        sys.path.append(source)
    from share_reset import ResetError, reset_files

    @app.post('/api/share/reset')
    def reset_share():
        if not g.account['is_admin']:
            abort(404)
        try:
            count = reset_files()
        except ResetError as error:
            log_event('sharelan', 'FILES_RESET_FAILED', f'removed={error.removed}')
            return jsonify(success=False, error=str(error), removed=error.removed), error.status
        g.auth_audit = {'action': 'SHARE_RESET', 'target_id': 'sharelan'}
        log_event('sharelan', 'FILES_RESET', f'removed={count}')
        return jsonify(success=True, removed=count)
