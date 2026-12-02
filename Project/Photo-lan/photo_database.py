"""Одна база SQLite на альбом. В ней нет содержимого медиафайлов или паролей."""
from contextlib import contextmanager
import sqlite3
from photo_paths import plain

APP_ID = 0x50484f54
AUDIO_SCHEMA = '''CREATE TABLE IF NOT EXISTS audio_metadata(
 photo_id TEXT PRIMARY KEY REFERENCES photos(id) ON DELETE CASCADE,
 data TEXT NOT NULL, cover_key TEXT NOT NULL);'''
SHARING_SCHEMA = '''CREATE TABLE IF NOT EXISTS sharing(
 id INTEGER PRIMARY KEY CHECK(id=1), upload INTEGER NOT NULL DEFAULT 0,
 "delete" INTEGER NOT NULL DEFAULT 0);'''
SCHEMA = '''
CREATE TABLE album(id TEXT PRIMARY KEY, name TEXT NOT NULL, owner TEXT NOT NULL,
 scope TEXT NOT NULL CHECK(scope IN ('personal','all')), created REAL NOT NULL);
CREATE TABLE photos(id TEXT PRIMARY KEY, name TEXT NOT NULL, uploader TEXT NOT NULL,
 bytes INTEGER NOT NULL, width INTEGER NOT NULL, height INTEGER NOT NULL,
 mime TEXT NOT NULL, taken TEXT NOT NULL, added REAL NOT NULL, modified_ns INTEGER NOT NULL,
 state TEXT NOT NULL, deleted REAL, kind TEXT NOT NULL DEFAULT 'photo',
 payload TEXT NOT NULL DEFAULT '{}');
CREATE UNIQUE INDEX active_name ON photos(name COLLATE NOCASE) WHERE state='active';
CREATE INDEX uploader_usage ON photos(uploader);
'''


@contextmanager
def connect(path, *, create=False):
    if not create:
        plain(path, False)
    db = sqlite3.connect(path, timeout=20)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA busy_timeout=20000')
        db.execute('PRAGMA foreign_keys=ON')
        if not create and db.execute('PRAGMA application_id').fetchone()[0] != APP_ID:
            raise sqlite3.DatabaseError('Unknown album database')
        with db:
            if not create and db.execute('PRAGMA user_version').fetchone()[0] < 3:
                db.execute('BEGIN IMMEDIATE')
                db.execute(AUDIO_SCHEMA)
                db.execute(SHARING_SCHEMA)
                # Права отдельных пользователей не должны превращаться в разрешение для всех.
                db.execute('INSERT OR IGNORE INTO sharing(id) VALUES(1)')
                db.execute('PRAGMA user_version=3')
            yield db
    finally:
        db.close()


def initialize(path, album, sharing=None):
    with connect(path, create=True) as db:
        db.executescript(SCHEMA)
        db.execute(AUDIO_SCHEMA)
        db.execute(SHARING_SCHEMA)
        sharing=sharing or {}
        db.execute('INSERT INTO sharing VALUES(1,?,?)',(int(sharing.get('upload',False)),int(sharing.get('delete',False))))
        db.execute(f'PRAGMA application_id={APP_ID}')
        db.execute('PRAGMA user_version=3')
        db.execute('INSERT INTO album VALUES(?,?,?,?,?)', album)


def read(path):
    with connect(path) as db:
        row = db.execute('SELECT * FROM album').fetchone()
        return dict(row) if row else None
