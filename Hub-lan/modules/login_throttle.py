"""Потокобезопасная пауза между попытками входа для одного процесса Hub."""
from math import ceil
from threading import RLock
from time import monotonic


class LoginThrottle:
    def __init__(self, seconds=15, clock=monotonic):
        self.seconds = seconds
        self.clock = clock
        self.deadlines = {}
        self.failures = {}
        self.lock = RLock()

    def remaining(self, address):
        with self.lock:
            now = self.clock()
            for ip in list(self.deadlines):
                if self.deadlines[ip] <= now:
                    del self.deadlines[ip]
                    self.failures.pop(ip, None)
            return max(0, ceil(self.deadlines.get(address, now) - now))

    def attempt(self, address, authenticate):
        # Выполняем проверку, вход и учёт ошибки последовательно, чтобы одновременные запросы не нарушили ограничение.
        with self.lock:
            wait = self.remaining(address)
            if wait:
                return None, wait, True
            token = authenticate()
            if token:
                self.failures.pop(address, None)
                return token, 0, False
            self.failures[address] = self.failures.get(address, 0) + 1
            if self.failures[address] < 5:
                return None, 0, False
            self.deadlines[address] = self.clock() + self.seconds
            return None, self.seconds, False
