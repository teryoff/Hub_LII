"""Поддерживаем автозапуск сервисов, пока работает Hub, с учётом ручной остановки."""
from threading import Event
from time import monotonic

from modules.start_guard import lifecycle_lock


class AutostartSupervisor:
    def __init__(self, *, sites, online, project_path, startup_files, has_process,
                 launch, log, reap, clock=monotonic, interval=5, stable_seconds=60):
        self.sites, self.online = sites, online
        self.project_path, self.startup_files = project_path, startup_files
        self.has_process, self.launch, self.log = has_process, launch, log
        self.reap = reap
        self.clock, self.interval, self.stable_seconds = clock, interval, stable_seconds
        self.paused, self.states = set(), {}
        self.closed = Event()

    def pause(self, site_id):
        with lifecycle_lock:
            self.paused.add(site_id)

    def resume(self, site_id):
        with lifecycle_lock:
            self.paused.discard(site_id)
            self.states.pop(site_id, None)

    def _defer(self, state):
        state['failures'] += 1
        delay = min(300, 5 * 2 ** min(state['failures'] - 1, 6))
        state['next_attempt'] = self.clock() + delay
        state['healthy_since'] = None
        return delay

    def _log(self, action, text):
        try:
            self.log(action, text)
        except Exception:
            # Переполненный или недоступный для записи журнал не должен отключать восстановление других сервисов.
            pass

    def _check(self, site, state):
        if self.online(site):
            now = self.clock()
            state['observed'] = True
            if state['healthy_since'] is None:
                state['healthy_since'] = now
            if now - state['healthy_since'] >= self.stable_seconds:
                state['failures'] = 0
                state['next_attempt'] = 0
            return
        state['healthy_since'] = None
        if self.clock() < state['next_attempt']:
            return
        path = self.project_path(site)
        if path is None:
            raise ValueError('No project path')
        files = self.startup_files(site)
        # Процесс, занявший свой порт, ещё работает. Его нельзя завершать или запускать второй раз.
        if self.has_process(path, files):
            state['observed'] = True
            return
        delay = self._defer(state)
        recovery = state['observed']
        try:
            success, _ = self.launch(str(path), files, service_id=site['id'])
        except Exception as error:
            self._log('ACTION_FAILED', f"operation=AUTOSTART service_id={site['id']} "
                     f'retry_in={delay} reason={type(error).__name__}')
            return
        if success:
            state['observed'] = True
            self._log('SERVICE_AUTO_RESTART' if recovery else 'AUTOSTART_RESULT',
                     f"service_id={site['id']} result=started")
        else:
            self._log('ACTION_FAILED', f"operation=AUTOSTART service_id={site['id']} "
                     f'retry_in={delay} reason=launch_failed')

    def tick(self):
        with lifecycle_lock:
            self.reap()
            sites = [site for site in self.sites()
                     if site.get('enabled', True) and site.get('autostart', False)]
            active = {site['id'] for site in sites}
            self.paused.intersection_update(active)
            self.states = {key: value for key, value in self.states.items() if key in active}
            for site in sites:
                if self.closed.is_set():
                    return
                site_id = site['id']
                if site_id in self.paused:
                    continue
                signature = repr(tuple(site.get(key) for key in
                                       ('path', 'folder', 'port', 'startup_files', 'entry')))
                state = self.states.get(site_id)
                if state is None or state['signature'] != signature:
                    state = dict(signature=signature, failures=0, next_attempt=0,
                                 healthy_since=None, observed=False)
                    self.states[site_id] = state
                try:
                    self._check(site, state)
                except Exception as error:
                    if self.clock() >= state['next_attempt']:
                        delay = self._defer(state)
                        self._log('ACTION_FAILED', f'operation=AUTOSTART service_id={site_id} '
                                 f'retry_in={delay} reason={type(error).__name__}')

    def run(self, initial_delay=5):
        if self.closed.wait(initial_delay):
            return
        failure = None
        while not self.closed.is_set():
            try:
                self.tick()
                failure = None
            except Exception as error:
                reason = type(error).__name__
                if reason != failure:
                    self._log('ACTION_FAILED', f'operation=AUTOSTART_MONITOR reason={reason}')
                    failure = reason
            self.closed.wait(self.interval)

    def stop(self):
        # Остановка наблюдателя не останавливает процессы сервисов.
        self.closed.set()
