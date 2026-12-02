"""Измерения устройств хранятся в журнале HomeLAN отдельно от журнала действий Hub."""
from contextlib import closing
import json
from pathlib import Path
from queue import Empty, Full, Queue
import sqlite3
from threading import Event, RLock, Thread

from common_config import HOMELAN_HISTORY_DIR


class DeviceHistory:
    def __init__(self, core, path=None):
        self.core = core
        self.path = Path(path) if path else HOMELAN_HISTORY_DIR / 'devices.sqlite3'
        self.lock = RLock()
        self.state_lock = RLock()
        self.stopped = Event()
        self.worker = None
        self.writer = None
        self.records = Queue(maxsize=2048)
        self.statuses = {}
        self.error = ''

    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            connection.execute('CREATE TABLE IF NOT EXISTS events '
                '(id INTEGER PRIMARY KEY, timestamp REAL NOT NULL, device_id TEXT NOT NULL, '
                'name TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL)')
            connection.execute('CREATE INDEX IF NOT EXISTS events_device ON events(device_id, id)')
            return connection
        except Exception:
            connection.close()
            raise

    def append(self, device, kind, data):
        try:
            record = (self.core.clock(), device['id'], device['name'], kind,
                      json.dumps(data, ensure_ascii=False, allow_nan=False))
        except (ValueError, TypeError) as error:
            self.error = 'Не удалось записать историю: некорректное значение.'
            self.core.diagnostics.changed('history-storage','error',type(error).__name__)
            return False
        if self.writer is not None:
            # Обработчик MQTT и отправка команд не захватывают файловые блокировки или SQLite.
            # В очереди хранится неизменяемая сериализованная запись вместе со временем события.
            with self.state_lock:
                if self.stopped.is_set():return False
                try:
                    self.records.put_nowait(record)
                    return True
                except Full:
                    self.error = 'Очередь истории устройств заполнена. Проверьте скорость диска.'
                    self.core.diagnostics.changed('history-storage','error','QueueFull')
                    return False
        return self._append_records([record])

    def _append_records(self, records):
        try:
            with self.lock, closing(self._connect()) as connection, connection:
                connection.executemany('INSERT INTO events(timestamp,device_id,name,kind,data) VALUES (?,?,?,?,?)', records)
                self.error = ''
                self.core.diagnostics.recovered('history-storage')
                return True
        except (OSError, sqlite3.Error, ValueError) as error:
            self.error = 'Не удалось записать историю устройств. Проверьте права и свободное место в Config.'
            self.core.diagnostics.changed('history-storage','error',type(error).__name__)
            return False

    def report(self, device, state, previous):
        from .presentation import localize_device
        public = localize_device(dict(id=device['id'], metadata={}, state=state,
                                     capabilities=device['capabilities']), [device])
        capabilities = {cap['id']: cap for cap in public['capabilities']}
        changes = {}
        for key, value in state.items():
            cap = capabilities[key]
            if key not in previous or previous[key] != value or cap['event_only'] or cap['type'] == 'event':
                if cap['type'] == 'boolean' and 'boolean_labels' in cap:
                    value = cap['boolean_labels'][int(value)]
                elif cap['type'] == 'enum' and value in cap['values']:
                    value = cap['value_labels'][cap['values'].index(value)]
                changes[key] = {'name': cap['name'], 'value': value}
        if changes:
            self.append(device, 'state', changes)

    def availability(self, device, value):
        with self.state_lock:
            previous = self.statuses.get(device['id'])
            if previous != value:
                if self.append(device, 'availability', {'previous': previous, 'value': value}):
                    self.statuses[device['id']] = value

    def tick(self):
        config, runtime = self.core.store.config('devices'), self.core.runtime()
        for device in config['devices']:
            self.availability(device, self.core.device_status(device, runtime))
        with self.state_lock:
            self.statuses = {key: value for key, value in self.statuses.items()
                             if key in {device['id'] for device in config['devices']}}

    def read(self, *, device_id='', before=0, limit=100, allowed_devices=None):
        filters, parameters = [], []
        if allowed_devices is not None:
            filters.append('device_id IN (SELECT value FROM json_each(?))')
            parameters.append(json.dumps(allowed_devices))
        if device_id:
            filters.append('device_id = ?')
            parameters.append(device_id)
        if before:
            filters.append('id < ?')
            parameters.append(before)
        where = ' WHERE ' + ' AND '.join(filters) if filters else ''
        try:
            with self.lock, closing(self._connect()) as connection:
                rows = connection.execute('SELECT id,timestamp,device_id,name,kind,data FROM events'
                    + where + ' ORDER BY id DESC LIMIT ?', (*parameters, limit + 1)).fetchall()
            items = [dict(id=row[0], timestamp=row[1], device_id=row[2], name=row[3],
                          kind=row[4], data=json.loads(row[5])) for row in rows[:limit]]
            return dict(events=items, next_before=items[-1]['id'] if len(rows) > limit else None,
                        error=self.error)
        except (OSError, sqlite3.Error, ValueError):
            return dict(events=[], next_before=None,
                        error='Не удалось прочитать историю устройств. Проверьте Config/homelan_history.')

    def start(self):
        if self.worker and self.worker.is_alive():return
        self.stopped.clear()
        self.writer = Thread(target=self._write, name='homelan-history-writer', daemon=True)
        self.writer.start()
        self.worker = Thread(target=self._run, name='homelan-device-history', daemon=True)
        self.worker.start()

    def _write(self):
        while not self.stopped.is_set() or not self.records.empty():
            try:batch = [self.records.get(timeout=.1)]
            except Empty:continue
            while len(batch) < 64:
                try:batch.append(self.records.get_nowait())
                except Empty:break
            try:
                self._append_records(batch)
            finally:
                for _ in batch:self.records.task_done()

    def _run(self):
        while not self.stopped.is_set():
            try:
                self.tick()
                self.core.diagnostics.recovered('history-worker')
            except Exception as error:
                self.error = 'Не удалось обновить историю доступности устройств. Проверьте конфиги HomeLAN.'
                self.core.diagnostics.changed('history-worker','error',type(error).__name__)
            self.stopped.wait(5)

    def stop(self):
        with self.state_lock:self.stopped.set()
        if self.worker:self.worker.join(timeout=6)
        if self.writer:self.writer.join(timeout=6)
        if self.writer and self.writer.is_alive():
            self.core.diagnostics.changed('history-storage','error','ShutdownFlushTimeout')
