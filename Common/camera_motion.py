"""Локальная передача событий движения CamLAN без HTTP, учётных данных и повтора старых событий."""
from contextlib import closing
import sqlite3
from time import monotonic, time
from uuid import uuid4

from common_config import CAMLAN_CONFIG_FILE, load_named_config
from service_folders import configured_path, fallback_path, resolve_folder

MOTION_FILENAME = 'camlan_motion.sqlite3'


def camera_sources():
    if not CAMLAN_CONFIG_FILE.is_file():
        return []
    return [dict(id=camera['id'],name=camera['name'],
                 detection_enabled=camera['motion_detection'] and camera['motion_events'])
            for camera in load_named_config('camlan')['ip_cameras']
            if camera['enabled'] and not camera['hidden'] and camera['mode']!='OFF']


def latest_motion():
    config = load_named_config('camlan') if CAMLAN_CONFIG_FILE.is_file() else {}
    primary = configured_path(config.get('detecter_folder'))
    fallback = fallback_path('camlan')
    latest = {}
    failed = None
    readable = False
    # Запись могла перейти в запасную папку, а на настроенном диске могла остаться старая база.
    # Сравниваем метки времени без проверки прав записи.
    for folder in dict.fromkeys((primary, fallback)):
        if folder is None:
            continue
        path = folder / MOTION_FILENAME
        try:
            if not path.is_file():
                continue
            with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
                rows = db.execute('SELECT camera,event_id,occurred_at FROM motion').fetchall()
        except (OSError, sqlite3.Error) as error:
            failed = error
            continue
        readable = True
        for camera, identity, occurred in rows:
            if camera not in latest or occurred > latest[camera]['occurred_at']:
                latest[camera] = dict(event_id=identity, occurred_at=occurred)
    if failed is not None and not readable:
        raise failed
    return latest


class MotionPublisher:
    def __init__(self,camera_id,*,clock=time,timer=monotonic):
        self.camera_id,self.clock,self.timer=camera_id,clock,timer
        self.last_motion=None
        self.active=False

    def reset(self):
        self.last_motion=None
        self.active=False

    def observe(self, detected, *, detecter_folder):
        now=self.timer()
        if self.last_motion is not None and now-self.last_motion>=5:
            self.active=False
        if not detected:
            return
        self.last_motion=now
        if self.active:
            return
        folder = resolve_folder('camlan', detecter_folder, writable=True)
        with closing(sqlite3.connect(folder / MOTION_FILENAME,timeout=.2)) as db:
            with db:
                db.execute('CREATE TABLE IF NOT EXISTS motion '
                           '(camera TEXT PRIMARY KEY,event_id TEXT NOT NULL,occurred_at REAL NOT NULL)')
                db.execute('INSERT OR REPLACE INTO motion VALUES (?,?,?)',
                           (self.camera_id,uuid4().hex,self.clock()))
        self.active=True
