"""Фоновый мониторинг NETLAN внутри процесса WhoLAN."""
from threading import Event, Lock, Thread
from time import monotonic, time

from netlan_probes import probe
from who_scanner import PeriodicScanner


WORKERS = 16


def signals_for(resource, results):
    states = {}
    for result in results:
        reasons = {}
        kind = result['check_type']
        if result['ok'] is False:
            reason = 'dns_error' if result.get('error_type', '').startswith('dns_') else f'{kind}_error'
            reasons[reason] = result['error']
        delay = result.get('latency_avg_ms')
        threshold = resource['latency_threshold_ms']
        if delay is not None and threshold is not None and delay > threshold:
            reasons['latency'] = 'Задержка выше заданного порога'
        sent = result.get('packets_sent')
        threshold = resource['loss_threshold_percent']
        if sent and threshold is not None and 100 * result['packets_lost'] / sent > threshold:
            reasons['loss'] = 'Потери пакетов выше заданного порога'
        states[kind] = (result, reasons)
    fully_down = all(result['ok'] is False for result in results)
    any_up = any(result['ok'] is True for result in results)
    maximum = max((value for result in results if (value := result.get('latency_max_ms')) is not None), default=None)
    states['resource'] = ({
        'ok': True if any_up else False if fully_down else None,
        'latency_max_ms': maximum,
        **next(({key: result[key] for key in ('packets_sent', 'packets_lost')}
                for result in results if result.get('packets_sent')), {}),
    }, {'unavailable': 'Все настроенные проверки завершились ошибкой'} if fully_down else {})
    return states


def resource_status(resource, latest, now=None):
    if not resource['enabled']:
        return 'disabled'
    now = time() if now is None else now
    max_age = max(2 * resource['interval_seconds'],
                  resource['interval_seconds'] + len(resource['checks']) * resource['timeout_seconds'] + 2)
    if any(check not in latest or now - latest[check]['checked_at'] > max_age for check in resource['checks']):
        return 'pending'
    signals = signals_for(resource, list(latest.values()))
    if signals['resource'][0]['ok'] is False:
        return 'down'
    if signals['resource'][0]['ok'] is None:
        return 'pending'
    if any(result['ok'] is not True or reasons for result, reasons in signals.values()):
        return 'unstable'
    return 'up'


class NetlanMonitor:
    def __init__(self, catalog, resources, logger):
        self.catalog = catalog
        self._initialized = set()
        self.resources = resources
        self.logger = logger
        self.guard = Lock()
        self._stop = Event()
        self._wake = Event()
        self._ready = Event()
        self._running = set()
        self._rejected = set()
        self._due = {}
        self._previous = {}
        self._thread = None
        self._maintenance = PeriodicScanner(self._compact, lambda: 60 if self._compact_pending else 900)
        self._compact_pending = True
        self._warning_at = {}

    def _warn(self, context, error):
        last = self._warning_at.get(context, float('-inf'))
        if monotonic() - last >= 60:
            self._warning_at[context] = monotonic()
            self.logger.warning('NETLAN %s: %s', context, type(error).__name__)

    def start(self):
        self._thread = Thread(target=self._loop, name='netlan-monitor', daemon=True)
        self._thread.start()
        self._maintenance.start()

    def stop(self):
        self._stop.set()
        self._wake.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._maintenance.stop()

    def changed(self, resource_id):
        # Вызывается под guard. Активная проверка не сможет записать результат прежней версии.
        self._due.pop(resource_id, None)
        self._previous.pop(resource_id, None)
        if resource_id in self._running:
            self._rejected.add(resource_id)
        self._wake.set()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            try:
                if not self._ready.is_set():
                    self.catalog.initialize()
                    self._ready.set()
                self._dispatch()
            except Exception as error:
                self._warn('background scheduler', error)
                self._stop.wait(5)
            self._wake.wait(1)

    def _compact(self):
        if not self._ready.is_set() or self._stop.is_set():
            return
        pending = False
        resources = {row['id']: row for row in self.resources()}
        for resource_id in self.catalog.stored_ids():
            if self._stop.is_set():
                break
            try:
                store = self.catalog.for_resource(resource_id)
                with self.guard:
                    self._initialize_store(resource_id, store)
                    store.reconcile_incidents(resource_id, resources.get(resource_id))
                pending |= store.compact()
            except Exception as error:
                pending = True
                self._warn('compaction', error)
        self._compact_pending = pending

    def _initialize_store(self, resource_id, store):
        if resource_id not in self._initialized or not store.path.is_file():
            store.initialize()
            self._initialized.add(resource_id)

    def _dispatch(self):
        with self.guard:
            active = [resource for resource in self.resources() if resource['enabled']]
            ids = {resource['id'] for resource in active}
            now = monotonic()
            self._due = {key: value for key, value in self._due.items() if key in ids}
            self._previous = {key: value for key, value in self._previous.items() if key in ids}
            for key in ids:
                self._due.setdefault(key, now)
            for resource in sorted(active, key=lambda row: self._due[row['id']]):
                if len(self._running) >= WORKERS or self._stop.is_set():
                    break
                key = resource['id']
                if key in self._running or self._due[key] > now:
                    continue
                self._running.add(key)
                self._due[key] = now + resource['interval_seconds']
                Thread(target=self._measure, args=(resource,), name='netlan-probe', daemon=True).start()

    def _measure(self, resource):
        key = resource['id']
        try:
            results = []
            for kind in resource['checks']:
                if self._stop.is_set():
                    return
                result = probe(resource, kind)
                results.append({**result, 'checked_at': time()})
            stamp = time()
            with self.guard:
                current = next((row for row in self.resources() if row['id'] == key), None)
                if self._stop.is_set() or key in self._rejected or current != resource:
                    return
                store = self.catalog.for_resource(key)
                self._initialize_store(key, store)
                store.record(key, stamp, results, signals_for(resource, results),
                             self._previous.get(key), resource['interval_seconds'], resource['changed_at'])
                self._previous[key] = stamp
        except Exception as error:
            self._warn('measurement', error)
        finally:
            with self.guard:
                self._running.discard(key)
                self._rejected.discard(key)
            self._wake.set()
