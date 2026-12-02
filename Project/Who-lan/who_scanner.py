"""Один периодический сканер в процессе WhoLAN независимо от вкладок."""
from threading import Event, Lock, Thread
from time import monotonic


class PeriodicScanner:
    def __init__(self, scan, interval):
        self.scan = scan
        self.interval = interval
        self._stop = Event()
        self._guard = Lock()
        self._thread = None

    def start(self):
        with self._guard:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._run, name='wholan-scanner', daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=3)

    def _run(self):
        last_started = None
        while not self._stop.is_set():
            try:
                seconds = max(1, float(self.interval()))
            except Exception:
                self._stop.wait(30)
                continue
            remaining = 0 if last_started is None else seconds - (monotonic() - last_started)
            if remaining > 0:
                self._stop.wait(min(1, remaining))
                continue
            last_started = monotonic()
            try:
                self.scan()
            except Exception:
                # После сбоя сканирование можно повторить по следующему расписанию.
                pass
            # Длительные сканирования не перекрываются и не запускают подряд все пропущенные опросы.
            if monotonic() - last_started >= seconds:
                last_started = monotonic()
