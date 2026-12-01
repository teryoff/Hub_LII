"""Avoid duplicate starts while a newly launched service is binding its port."""
from functools import wraps
from threading import Lock, RLock
from time import monotonic

from flask import g, jsonify

lifecycle_lock = RLock()


def serialize_lifecycle(handler):
    @wraps(handler)
    def guarded(*args, **kwargs):
        with lifecycle_lock:
            return handler(*args, **kwargs)
    return guarded


def serialize_starts(handler):
    lock = Lock()
    pending = {}

    @wraps(handler)
    def guarded(site_id):
        with lifecycle_lock, lock:
            now = monotonic()
            for key in list(pending):
                if pending[key] <= now:
                    del pending[key]
            if not g.account["is_admin"] and site_id in pending:
                return jsonify(success=True, message="ALREADY STARTING")
            response = handler(site_id)
            if not g.account["is_admin"] and hasattr(response, "get_json") and (response.get_json(silent=True) or {}).get("success"):
                pending[site_id] = monotonic() + 30
            return response
    return guarded
