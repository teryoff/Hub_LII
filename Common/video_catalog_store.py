"""Постоянный индекс видеопапок. Завершённое сканирование сохраняем одной транзакцией."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
from threading import Lock

SERVICES = frozenset({'animelan', 'filmlan', 'youtubelan'})


class VideoCatalogStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = self.directory / (self.directory.name + '.sqlite3')
        self._schema_lock = Lock()
        self._initialized = False

    def connect(self):
        self.directory.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self.path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA busy_timeout=15000')
        connection.execute('PRAGMA journal_mode=WAL')
        with self._schema_lock:
            if not self._initialized:
                connection.executescript('''
            CREATE TABLE IF NOT EXISTS entries (
                kind TEXT NOT NULL, key TEXT NOT NULL, parent TEXT NOT NULL,
                name TEXT NOT NULL, source TEXT NOT NULL, size INTEGER NOT NULL,
                modified_ns INTEGER NOT NULL, duration REAL, preview TEXT NOT NULL,
                relative TEXT NOT NULL,
                PRIMARY KEY(kind, key));
            CREATE INDEX IF NOT EXISTS entries_parent ON entries(parent, kind);
            CREATE TABLE IF NOT EXISTS catalog_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                ''')
                self._initialized = True
        return connection

    def signature(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT value FROM catalog_meta WHERE key='signature'").fetchone()
            return json.loads(row[0]) if row else None

    def entries(self, parent=None):
        with closing(self.connect()) as db:
            query = 'SELECT * FROM entries'
            return [dict(row) for row in (db.execute(query) if parent is None else
                    db.execute(query + ' WHERE parent=?', (parent,)))]

    def get(self, kind, key):
        with closing(self.connect()) as db:
            row = db.execute('SELECT * FROM entries WHERE kind=? AND key=?', (kind, key)).fetchone()
            return dict(row) if row else None

    def search(self, query, offset=0, limit=120):
        # Ищем только по опубликованному индексу без открытия и обхода каталогов медиа.
        words = query.casefold().replace('_', ' ').split()
        if not words:
            return [], 0
        condition = "kind='video' AND " + ' AND '.join(
            '(instr(catalog_fold(name), ?) > 0 OR instr(catalog_fold(relative), ?) > 0)'
            for _ in words)
        parameters = [word for word in words for _ in range(2)]
        with closing(self.connect()) as db:
            db.create_function('catalog_fold', 1, lambda text: text.casefold().replace('_', ' '), deterministic=True)
            db.execute('BEGIN')
            total = db.execute('SELECT COUNT(*) FROM entries WHERE ' + condition, parameters).fetchone()[0]
            rows = db.execute('SELECT * FROM entries WHERE ' + condition +
                ' ORDER BY catalog_fold(relative), relative LIMIT ? OFFSET ?', parameters + [limit, offset])
            return [dict(row) for row in rows], total

    def counts(self):
        with closing(self.connect()) as db:
            return {row[0]: row[1] for row in db.execute('SELECT kind, COUNT(*) FROM entries GROUP BY kind')}

    def publish(self, entries, signature):
        with closing(self.connect()) as db, db:
            db.execute('DELETE FROM entries')
            db.executemany('INSERT INTO entries VALUES (:kind,:key,:parent,:name,:source,:size,:modified_ns,:duration,:preview,:relative)', entries)
            db.execute("INSERT OR REPLACE INTO catalog_meta VALUES ('signature',?)", (json.dumps(signature),))
