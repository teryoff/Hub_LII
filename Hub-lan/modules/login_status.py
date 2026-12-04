"""Публичные итоговые счётчики для табло на экране входа."""

from threading import Lock
from time import monotonic

from flask import jsonify


def install_login_status(app, load_sites, is_site_running):
    lock = Lock()
    expires_at = 0.0
    counts = {}

    @app.get('/api/login-status')
    def api_login_status():
        nonlocal counts, expires_at
        with lock:
            if monotonic() >= expires_at:
                sites = load_sites()
                online = sum(bool(is_site_running(site)) for site in sites)
                counts = {'online': online, 'offline': len(sites) - online}
                expires_at = monotonic() + 10
            return jsonify(counts)
