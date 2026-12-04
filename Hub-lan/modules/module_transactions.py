"""Журнал одной локальной операции. В конфигурационный ZIP не входит."""
from contextlib import closing
import json
import os
import sqlite3
import stat


def sync_folder(path):
    if os.name != 'nt':
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def sync_release(root):
    if os.name == 'nt':
        return
    for folder, _, names in os.walk(root, topdown=False):
        for name in names:
            path = os.path.join(folder, name)
            if stat.S_ISREG(os.lstat(path).st_mode):
                with open(path, 'rb') as stream:
                    os.fsync(stream.fileno())
        sync_folder(folder)
    sync_folder(root.parent)
    sync_folder(root.parent.parent)
    sync_folder(root.parent.parent.parent)


class ModuleTransactions:
    def __init__(self, path):
        self.path = path

    def read(self):
        if not self.path.exists():
            return None
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.execute('CREATE TABLE IF NOT EXISTS pending (slot INTEGER PRIMARY KEY, payload TEXT)')
            row = db.execute('SELECT payload FROM pending WHERE slot=1').fetchone()
        return json.loads(row[0]) if row else None

    def write(self, entry):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.execute('PRAGMA synchronous=FULL')
            db.execute('CREATE TABLE IF NOT EXISTS pending (slot INTEGER PRIMARY KEY, payload TEXT)')
            if entry is None:
                db.execute('DELETE FROM pending WHERE slot=1')
            else:
                db.execute('INSERT OR REPLACE INTO pending VALUES (1, ?)', (json.dumps(entry, ensure_ascii=False),))
        sync_folder(self.path.parent)
