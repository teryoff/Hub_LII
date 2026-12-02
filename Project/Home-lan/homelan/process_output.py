"""Постоянно читаем stderr дочернего процесса и держим в памяти только ограниченный хвост диагностики."""
import re
from threading import Lock, Thread


LIMIT = 16 * 1024
ANSI = re.compile(r'\x1b\[[0-?]*[ -/]*[@-~]')
SECRETS = re.compile(r'\b(?:password|passwd|(?:client[_-]?)?secret|'
                     r'(?:(?:access|refresh|oauth|auth|id)[_-]?)?token|authorization|credentials?|'
                     r'network_?key|api_?key|access_?key|private_?key)\b', re.I)
USERINFO = re.compile(r'([a-z][a-z0-9+.-]*://)[^/\s@]+@', re.I)


class StderrTail:
    def __init__(self, stream):
        self.stream = stream
        self.lock = Lock()
        self.tail = b''
        self.truncated = False
        self.worker = Thread(target=self._read, name='homelan-component-stderr', daemon=True)
        self.worker.start()

    def _read(self):
        try:
            while chunk := self.stream.read(4096):
                with self.lock:
                    self.truncated |= len(self.tail) + len(chunk) > LIMIT
                    self.tail = (self.tail + chunk)[-LIMIT:]
        except (OSError, ValueError):
            pass
        finally:
            self.stream.close()

    def finish(self):
        # Дочерний процесс может унаследовать канал, поэтому ожидание EOF не должно блокировать восстановление.
        self.worker.join(timeout=.3)

    def snapshot(self):
        with self.lock:
            raw, truncated = self.tail, self.truncated
        text = USERINFO.sub(r'\1***@', ANSI.sub('', raw.decode('utf-8', errors='replace')))
        if SECRETS.search(text):
            return ['Аварийный вывод скрыт: содержит поля с секретами'], truncated
        text = ''.join(c for c in text if c in '\n\t' or ord(c) >= 32 and ord(c) != 127)
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        return [line[:360] for line in lines[-32:]], truncated or len(lines) > 32
