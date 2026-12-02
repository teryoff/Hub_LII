"""Общий опрос API с ограничениями и тайм-аутами. Дочерние процессы принадлежат опросчику. При запуске ввода-вывода нет."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryFile
from threading import Event, Lock, Thread
from time import monotonic
from home_documents import read
from .scenario_store import version


def fingerprint(source, headers):
    return version({'source': source, 'headers': headers})


class Probe:
    def __init__(self, source, headers):
        self.output = TemporaryFile()
        self.job = None
        try:
            with TemporaryFile() as incoming:
                incoming.write(json.dumps(dict(source=source, headers=headers), allow_nan=False).encode()); incoming.seek(0)
                options = dict(stdin=incoming, stdout=self.output, stderr=subprocess.DEVNULL, shell=False, close_fds=True)
                if os.name == 'nt':
                    from .windows_job import Job
                    self.job = Job()
                    options['creationflags'] = subprocess.CREATE_NO_WINDOW
                self.process = subprocess.Popen([sys.executable, '-B', str(Path(__file__).with_name('api_probe.py'))], **options)
                if self.job: self.job.assign(self.process)
        except Exception:
            self.close()
            raise

    def poll(self): return self.process.poll()

    def result(self):
        self.output.seek(0)
        try:
            data = json.loads(self.output.read(16384))
            if self.process.returncode != 0 or type(data.get('valid')) is not bool: raise ValueError()
            return data
        except (ValueError, TypeError): return dict(valid=False, error='Не удалось выполнить проверку API')

    def close(self):
        if hasattr(self, 'process'):
            if self.process.poll() is None: self.process.kill()
            self.process.wait(timeout=2)
        if self.job: self.job.close()
        self.output.close()


class APISources:
    def __init__(self, core, *, timer=monotonic, factory=Probe):
        self.core, self.timer, self.factory = core, timer, factory
        self.closed = Event()
        self.lock = Lock()
        self.worker = None
        self.active, self.schedule, self.fresh_until = {}, {}, {}
        self.error = ''

    def start(self):
        self.worker = Thread(target=self._loop, name='homelan-api-sources', daemon=True)
        self.worker.start()

    def stop(self):
        self.closed.set()
        if self.worker: self.worker.join(timeout=3)
        with self.lock:
            for task in self.active.values(): task['probe'].close()
            self.active.clear()

    def observation(self, source, *, doc=None, headers=None):
        row = (doc or self.core.store.runtime('api_sources'))['api_sources'].get(source['id'], {})
        credentials = headers if headers is not None else read('homelan_secrets', 'api_headers')['api_headers']
        fresh = (not self.closed.is_set() and not self.core.stopping and source['enabled'] and row.get('boot_id') == self.core.boot_id
                 and row.get('version') == fingerprint(source, credentials.get(source['id'], {}))
                 and 0 <= self.core.clock()-row.get('observed_at', 0) <= source['poll_seconds']*2+source['timeout_seconds']
                 and self.timer() <= self.fresh_until.get(source['id'], -1))
        status = 'disabled' if not source['enabled'] else 'waiting' if not row else 'stale' if not fresh else 'error' if row.get('error') else 'ready'
        result = dict(valid=bool(fresh and row.get('valid')), status=status,
                      observed_at=row.get('observed_at'), error=row.get('error', ''))
        if 'value' in row: result['value'] = deepcopy(row['value'])
        return result

    def value(self, identity):
        source = next((s for s in self.core.store.config('api_sources')['api_sources'] if s['id'] == identity), None)
        if not source: return None
        row = self.observation(source)
        return row.get('value') if row['valid'] else None

    def _commit(self, source, digest, result, scenarios):
        config = self.core.store.config('api_sources')
        current = next((s for s in config['api_sources'] if s['id'] == source['id']), None)
        headers = read('homelan_secrets', 'api_headers')['api_headers'].get(source['id'], {})
        if self.closed.is_set() or not current or not current['enabled'] or fingerprint(current, headers) != digest: return
        previous = []
        def change(doc):
            old = doc['api_sources'].get(source['id'], {})
            if old.get('boot_id') == self.core.boot_id and old.get('version') == digest and old.get('valid'):
                previous.append(old.get('value'))
            row = dict(boot_id=self.core.boot_id, version=digest, observed_at=self.core.clock(),
                       valid=result['valid'], error=result.get('error', ''))
            if 'value' in result: row['value'] = result['value']
            elif 'value' in old: row['value'] = old['value']
            doc['api_sources'] = {k:v for k,v in doc['api_sources'].items() if any(s['id'] == k for s in config['api_sources'])}
            doc['api_sources'][source['id']] = row
        self.core.store.update_runtime(change)
        self.fresh_until[source['id']] = self.timer()+source['poll_seconds']*2+source['timeout_seconds']
        if not result['valid']:
            self.core.scenarios.conditions.changed_api(source['id'],None,scenarios)
        if result['valid'] and previous:
            self.core.scenarios.observe_api(source['id'], result['value'], previous[0], digest, scenarios)
            try:self.core.automation.observe_api(source['id'],result['value'],previous[0])
            except Exception as error:self.core.diagnostics.changed('graph-api','error',type(error).__name__)

    def tick(self):
        if self.closed.is_set() or self.core.stopping: return
        with self.lock:
            config = self.core.store.config('api_sources', 'scenarios')
            sources = {s['id']:s for s in config['api_sources'] if s['enabled']}
            headers = read('homelan_secrets', 'api_headers')['api_headers']
            now = self.timer()
            for identity, task in list(self.active.items()):
                source = sources.get(identity)
                if not source or fingerprint(source, headers.get(identity, {})) != task['version']:
                    task['probe'].close(); self.active.pop(identity); continue
                done = task['probe'].poll() is not None
                if not done and now < task['deadline']: continue
                try:
                    result = task['probe'].result() if done else dict(valid=source['mode']=='http', error='Истёк полный таймаут проверки API',
                            **({'value':False} if source['mode']=='http' else {}))
                    self._commit(source, task['version'], result, task['scenarios'])
                finally:
                    task['probe'].close(); self.active.pop(identity)
                    self.schedule[identity] = (task['version'], now+source['poll_seconds'])
            self.schedule = {k:v for k,v in self.schedule.items() if k in sources}
            self.fresh_until = {k:v for k,v in self.fresh_until.items() if k in sources}
            def due(item):
                identity, source = item
                slot = self.schedule.get(identity)
                return slot[1] if slot and slot[0] == fingerprint(source, headers.get(identity, {})) else float('-inf')
            for identity, source in sorted(sources.items(), key=due):
                if self.closed.is_set() or len(self.active) >= 4: break
                digest = fingerprint(source, headers.get(identity, {}))
                schedule = self.schedule.get(identity)
                if identity in self.active or schedule and schedule[0] == digest and now < schedule[1]: continue
                try:
                    probe = self.factory(source, headers.get(identity, {}))
                    self.active[identity] = dict(probe=probe, version=digest, deadline=now+source['timeout_seconds'], scenarios=deepcopy(config['scenarios']))
                except Exception:
                    self.schedule[identity] = (digest, now+source['poll_seconds'])
                    # Локальная ошибка подготовки не говорит о недоступности удалённого сервера.
                    self._commit(source, digest, dict(valid=False, error='Не удалось запустить проверку API'), config['scenarios'])

    def _loop(self):
        while not self.closed.wait(.25):
            try:
                self.tick(); self.error = ''
                self.core.diagnostics.recovered('api-worker')
            except Exception as error:
                self.error = 'Не удалось проверить API; проверьте конфиги и Python-окружение'
                self.core.diagnostics.changed('api-worker','error',type(error).__name__)
