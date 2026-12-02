"""Остановка HomeLAN с ограничением времени. Обмен через Config локальный и без маршрута браузера."""
import os
import signal
from threading import Condition, Event, Thread, current_thread, main_thread
from time import monotonic

import psutil
from flask import g, jsonify
from werkzeug.serving import make_server

from common_config import load_named_config, update_named_config
from config_errors import ConfigReadError, JsonStructureError
from audit_logging import log_event, log_service_started
from .integrations import running


class HomeLifecycle:
    def __init__(self, app, *, drain_seconds=3):
        self.app = app
        self.core = app.extensions['homelan_core']
        self.drain_seconds = drain_seconds
        self.stop_event, self.closed = Event(), Event()
        self.condition = Condition()
        self.active = 0
        self.server = self.worker = None
        self.signals = {}
        self.identity = dict(boot_id=self.core.boot_id, pid=os.getpid(),
                             create_time=psutil.Process().create_time())
        self.app.before_request(self.before_request)
        self.app.teardown_request(self.after_request)

    def before_request(self):
        with self.condition:
            if self.stop_event.is_set():
                return jsonify(error='HomeLAN останавливается', code='STOPPING'), 503
            self.active += 1
            g.home_lifecycle_active = True

    def after_request(self, error=None):
        with self.condition:
            if g.pop('home_lifecycle_active', False):
                self.active -= 1
                self.condition.notify_all()

    def request_stop(self):
        self.core.stopping = True
        self.stop_event.set()

    def _owned(self, record):
        return all(record.get(k) == v for k,v in self.identity.items())

    def _publish(self, state):
        def change(data):
            if state == 'running':
                data['lifecycle'] = dict(self.identity, state=state, stop_requested=False)
            elif self._owned(data.get('lifecycle', {})):
                data['lifecycle']['state'] = state
        try:
            update_named_config('homelan_runtime', change)
        except (JsonStructureError, ConfigReadError, OSError):
            # При повреждении состояния остаётся ответ CONFIG_INVALID. В Hub доступна принудительная остановка.
            pass

    def _watch(self):
        while not self.closed.wait(.25):
            if not self.stop_event.is_set():
                try:
                    record = load_named_config('homelan_runtime').get('lifecycle', {})
                    if self._owned(record) and record.get('stop_requested'):
                        self.request_stop()
                except (JsonStructureError, ConfigReadError, OSError):
                    pass
            if self.stop_event.is_set():
                self._publish('stopping')
                self.server.shutdown()
                return

    def start(self, server):
        self.server = server
        self._publish('running')
        if current_thread() is main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                self.signals[sig] = signal.getsignal(sig)
                signal.signal(sig, lambda *_:self.request_stop())
        self.worker = Thread(target=self._watch, name='home-lifecycle', daemon=True)
        self.worker.start()

    def drain(self):
        self.request_stop()
        deadline = monotonic() + self.drain_seconds
        with self.condition:
            while self.active and monotonic() < deadline:
                self.condition.wait(max(0, deadline-monotonic()))

    def close(self):
        self.closed.set()
        if self.worker:
            self.worker.join(timeout=1)
        # Внешние брокеры и координаторы не входят в дерево этого процесса.
        try:
            children = psutil.Process().children(recursive=True)
            for child in reversed(children):
                try:
                    child.terminate()
                except psutil.Error:
                    pass
            _, remaining = psutil.wait_procs(children, timeout=1)
            for child in remaining:
                try:
                    child.kill()
                except psutil.Error:
                    pass
            _, remaining = psutil.wait_procs(remaining, timeout=1)
            self._publish('stopping' if remaining else 'stopped')
            if remaining:
                log_event('homelan', 'STOP_INCOMPLETE', 'owned_children_remaining')
        finally:
            for sig, previous in self.signals.items():
                signal.signal(sig, previous)


def serve(app, host, port):
    life = HomeLifecycle(app)
    try:
        with running(life.core):
            server = make_server(host, port, app, threaded=True)
            try:
                life.start(server)
                log_service_started('homelan', host, server.server_port)
                server.serve_forever(poll_interval=.1)
            finally:
                life.drain()
                server.server_close()
    finally:
        life.close()
