"""Ограниченная постоянная очередь для каждого VPS. Идентификаторы и порядок событий сохраняются после перезапуска."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
from threading import RLock
from time import time
from uuid import uuid4
from common_config import HOMELAN_HISTORY_DIR
from .alerts_crypto import sealed
from .models import HomeError

class Outbox:
    def __init__(self,path=None):
        self.path = Path(path) if path else HOMELAN_HISTORY_DIR / 'homelan_alerts.sqlite3'
        self.lock=RLock()

    @contextmanager
    def transaction(self):
        with self.lock:
            self.path.parent.mkdir(parents=True,exist_ok=True)
            fd=os.open(self.path,os.O_WRONLY|os.O_CREAT,0o600);os.close(fd)
            os.chmod(self.path,0o600)
            db=sqlite3.connect(self.path,timeout=5);db.row_factory=sqlite3.Row
            try:
                db.execute('PRAGMA synchronous=FULL')
                db.execute('PRAGMA max_page_count=24576')
                db.executescript('''
                    CREATE TABLE IF NOT EXISTS counters(server TEXT PRIMARY KEY, value INTEGER NOT NULL);
                    CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, request TEXT UNIQUE, created REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS deliveries(
                        job TEXT NOT NULL, server TEXT NOT NULL, actor TEXT NOT NULL, document TEXT NOT NULL,
                        created REAL NOT NULL, due REAL NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                        status TEXT NOT NULL DEFAULT 'queued', error TEXT NOT NULL DEFAULT '',
                        PRIMARY KEY(job,server));
                    CREATE INDEX IF NOT EXISTS delivery_due ON deliveries(server,status,due);
                ''')
                db.execute('BEGIN IMMEDIATE')
                yield db
                db.commit()
            except BaseException:db.rollback();raise
            finally:db.close()

    def enqueue(self,servers,level,text,category,actor,request_id):
        now=time()
        with self.transaction() as db:
            row=db.execute('SELECT id FROM jobs WHERE request=?',(request_id,)).fetchone()
            if row:return row['id']
            self._prune(db,now)
            if db.execute('SELECT count(*) FROM deliveries').fetchone()[0]+len(servers)>10000:
                raise HomeError('Очередь уведомлений заполнена','BUSY',409)
            identity=uuid4().hex
            db.execute('INSERT INTO jobs VALUES(?,?,?)',(identity,request_id,now))
            for server in servers:
                db.execute('INSERT INTO counters VALUES(?,0) ON CONFLICT DO NOTHING',(server['id'],))
                db.execute('UPDATE counters SET value=value+1 WHERE server=?',(server['id'],))
                sequence=db.execute('SELECT value FROM counters WHERE server=?',(server['id'],)).fetchone()[0]
                content={'title':'HomeLAN','body':text,'category':category,'severity':'warning' if level=='danger' else level}
                cipher=sealed(server['encryption_key'],json.dumps(content,ensure_ascii=False).encode())
                document={'id':identity,'sequence':sequence,'sealed':cipher,**content}
                db.execute('INSERT INTO deliveries(job,server,actor,document,created,due) VALUES(?,?,?,?,?,?)',
                           (identity,server['id'],actor,json.dumps(document,ensure_ascii=False),now,now))
            return identity

    def _prune(self,db,now):
        db.execute('DELETE FROM deliveries WHERE created<?',(now-7*86400,))
        db.execute('DELETE FROM jobs WHERE created<?',(now-7*86400,))

    def next(self,server):
        with self.transaction() as db:
            self._prune(db,time())
            row=db.execute("SELECT * FROM deliveries WHERE server=? AND status='queued' ORDER BY created,rowid LIMIT 1",(server,)).fetchone()
            return dict(row) if row and row['due']<=time() else None

    def complete(self,row,error=''):
        with self.transaction() as db:
            attempts=row['attempts']+1
            db.execute('UPDATE deliveries SET status=?,attempts=?,due=?,error=? WHERE job=? AND server=?',
                       ('queued' if error else 'accepted',attempts,time()+min(300,2**min(attempts,8)),error,row['job'],row['server']))

    def cancel(self,server):
        with self.transaction() as db:
            db.execute("UPDATE deliveries SET status='cancelled',error='VPS удалён' WHERE server=? AND status='queued'",(server,))

    def reject(self,row,message):
        with self.transaction() as db:
            db.execute("UPDATE deliveries SET status='failed',error=? WHERE job=? AND server=?",(message,row['job'],row['server']))

    def get(self,identity):
        with self.transaction() as db:
            rows=db.execute('SELECT server,status,error FROM deliveries WHERE job=?',(identity,)).fetchall()
        if not rows:raise HomeError('Уведомление не найдено','NOT_FOUND',404)
        pending=any(r['status']=='queued' for r in rows)
        return {'id':identity,'status':'queued' if pending else 'accepted' if all(r['status']=='accepted' for r in rows) else 'failed',
                'message':'В очереди' if pending else 'Принято VPS' if all(r['status']=='accepted' for r in rows) else 'Не отправлено',
                'servers':[dict(r) for r in rows]}
