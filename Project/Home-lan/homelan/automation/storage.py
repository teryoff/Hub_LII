"""Локальный журнал SQLite. Каждый переход сохраняется короткой транзакцией."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3
from threading import RLock
from common_config import HOMELAN_HISTORY_DIR


def encode(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,separators=(',',':'))


class Journal:
    def __init__(self,path=None):
        self.path = Path(path) if path else HOMELAN_HISTORY_DIR / 'homelan_automation.sqlite3'
        self.lock=RLock()
        self.ready=False

    @contextmanager
    def transaction(self):
        with self.lock:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            db=sqlite3.connect(self.path,timeout=5)
            db.row_factory=sqlite3.Row
            try:
                db.execute('PRAGMA foreign_keys=ON')
                db.execute('PRAGMA synchronous=FULL')
                if not self.ready:
                    db.execute('PRAGMA journal_mode=WAL')
                    db.executescript('''
                        CREATE TABLE IF NOT EXISTS runs(
                            id TEXT PRIMARY KEY, graph_id TEXT NOT NULL, actor TEXT NOT NULL,
                            request TEXT NOT NULL, created REAL NOT NULL, status TEXT NOT NULL,
                            document TEXT NOT NULL, UNIQUE(actor,request));
                        CREATE INDEX IF NOT EXISTS runs_active ON runs(status,created);
                        CREATE TABLE IF NOT EXISTS variables(key TEXT PRIMARY KEY,type TEXT NOT NULL,value TEXT NOT NULL);
                        CREATE TABLE IF NOT EXISTS node_state(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                        CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,created REAL NOT NULL,processed INTEGER NOT NULL DEFAULT 0,document TEXT NOT NULL);
                        CREATE TABLE IF NOT EXISTS schedule(key TEXT PRIMARY KEY,due REAL NOT NULL,document TEXT NOT NULL);
                        CREATE TABLE IF NOT EXISTS intents(id TEXT PRIMARY KEY,run_id TEXT NOT NULL,
                            status TEXT NOT NULL,document TEXT NOT NULL);
                        CREATE INDEX IF NOT EXISTS intents_pending ON intents(status);
                        CREATE TABLE IF NOT EXISTS trace(id INTEGER PRIMARY KEY AUTOINCREMENT,
                            run_id TEXT NOT NULL,time REAL NOT NULL,node TEXT NOT NULL,status TEXT NOT NULL,document TEXT NOT NULL);
                        CREATE INDEX IF NOT EXISTS trace_run ON trace(run_id,id);
                    ''')
                    self.ready=True
                db.execute('BEGIN IMMEDIATE')
                yield db
                db.commit()
            except BaseException:
                db.rollback()
                raise
            finally: db.close()

    @staticmethod
    def write_run(db,run):
        db.execute('UPDATE runs SET status=?,document=? WHERE id=?',(run['status'],encode(run),run['id']))

    @staticmethod
    def trace(db,run,node,status,data=None):
        document=encode(data or {})
        if len(document.encode())>8192:
            document=encode({'truncated':True,'message':'Большие данные доступны в сохранённом состоянии запуска'})
        db.execute('INSERT INTO trace(run_id,time,node,status,document) VALUES(?,?,?,?,?)',
                   (run['id'],run['now'],node,status,document))
        # Ограничиваем объём диагностики. Активное состояние хранится в запусках и намерениях команд.
        db.execute('DELETE FROM trace WHERE id <= (SELECT max(id)-50000 FROM trace)')

    def get(self,run_id):
        with self.transaction() as db:
            row=db.execute('SELECT document FROM runs WHERE id=?',(run_id,)).fetchone()
            return json.loads(row['document']) if row else None

    def traces(self,run_id,after=0):
        with self.transaction() as db:
            return [dict(id=r['id'],time=r['time'],node=r['node'],status=r['status'],data=json.loads(r['document']))
                    for r in db.execute('SELECT * FROM trace WHERE run_id=? AND id>? ORDER BY id LIMIT 200',(run_id,after))]
