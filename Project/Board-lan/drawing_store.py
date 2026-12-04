"""Один общий рисунок, атомарные транзакции JSON через Common и упорядоченные обновления."""
from collections import deque
from copy import deepcopy
import json
from threading import Condition
from time import monotonic

from common_config import get_named_config_file, load_named_config, update_named_config
from schemas.board import incoming


class BoardGenerationChanged(ValueError):
    """Штрих, начатый до сброса администратором, не должен восстановить старый рисунок."""


class DrawingStore:
    def __init__(self):
        self.condition = Condition()
        self.document = None
        self.signature = None
        self.history = deque(maxlen=2048)

    def _load(self):
        try:
            stat = get_named_config_file('boardlan_drawing').stat()
            signature = (stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size, stat.st_ino)
        except FileNotFoundError:
            signature = None
        if self.document is None or self.signature != signature:
            document = load_named_config('boardlan_drawing')
            if self.document is not None and self.document['generation'] != document['generation']:
                self.history.clear()
            self.document = document
            self.signature = signature
        return self.document

    def snapshot(self):
        with self.condition:
            return deepcopy(self._load())

    def add(self, raw, *, generation=None):
        stroke = incoming(raw)
        with self.condition:
            self._load()
            added = False
            saved = None

            def change(document):
                nonlocal added, saved
                if generation is not None and generation != document['generation']:
                    raise BoardGenerationChanged('Доска сброшена администратором')
                for existing in document['strokes']:
                    if existing['id'] == stroke['id']:
                        if {key: existing[key] for key in stroke} != stroke:
                            raise ValueError('Этот идентификатор уже использован для другого штриха')
                        saved = existing
                        return
                if (len(document['strokes']) >= 20000 or
                        len(stroke['points']) + sum(len(item['points']) for item in document['strokes']) > 250000):
                    raise ValueError('Доска переполнена. Попросите администратора очистить её')
                document['revision'] += 1
                saved = dict(stroke, revision=document['revision'])
                document['strokes'].append(saved)
                added = True

            document = update_named_config('boardlan_drawing', change)
            if self.document['generation'] != document['generation']:
                self.history.clear()
            self.document = document
            self.signature = None
            if added:
                self.history.append(deepcopy(saved))
                self.condition.notify_all()
            return deepcopy(saved)

    def events(self, cursor, *, generation=None, lifetime=45, heartbeat=15):
        deadline = monotonic() + lifetime
        next_heartbeat = monotonic() + heartbeat
        with self.condition:
            if generation is None:
                generation = self._load()['generation']
        yield ': connected\nretry: 1000\n\n'
        while monotonic() < deadline:
            with self.condition:
                document = self._load()
                latest, current_generation = document['revision'], document['generation']
                events = [stroke for stroke in self.history if stroke['revision'] > cursor]
                reset = generation != current_generation or cursor > latest or (
                    cursor < latest and (not events or events[0]['revision'] != cursor + 1))
                if not events and not reset and monotonic() < next_heartbeat:
                    self.condition.wait(timeout=min(1, max(0, deadline - monotonic()),
                                                    max(0, next_heartbeat - monotonic())))
                    continue
            if reset:
                cursor, generation = latest, current_generation
                yield f'id: {generation}:{cursor}\nevent: reset\ndata: '+json.dumps(
                    {'revision': cursor, 'generation': generation})+'\n\n'
            elif events:
                for stroke in events:
                    cursor = stroke['revision']
                    yield f'id: {generation}:{cursor}\nevent: stroke\ndata: '+json.dumps(stroke, ensure_ascii=False, allow_nan=False, separators=(',', ':'))+'\n\n'
            else:
                next_heartbeat = monotonic() + heartbeat
                yield ': keepalive\n\n'
