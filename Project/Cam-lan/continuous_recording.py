"""Ограниченный буфер кадров, короткие MP4 с перемоткой и единый индекс архива."""
from __future__ import annotations

import hashlib
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import threading
import time
from uuid import uuid4

from audit_logging import log_event
from camera_config import load_camera_config
from service_folders import ensure_fallback, prepare_primary
from recording_audio import attach_audio

SEGMENT_SECONDS = 10


def archive_folder(settings=None):
    settings = settings if settings is not None else load_camera_config()
    value = str(settings.get('continuous_recording_folder') or '').strip()
    folder = prepare_primary(value, writable=True) if value else None
    if folder is None:
        folder = ensure_fallback('camlan', writable=True) / 'continuous'
        folder.mkdir(exist_ok=True)
    return folder.resolve()


@contextmanager
def database(folder):
    connection = sqlite3.connect(folder / 'archive.sqlite3', timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA journal_mode=WAL')
    connection.execute('CREATE TABLE IF NOT EXISTS clips '
                       '(file TEXT PRIMARY KEY, camera TEXT NOT NULL, start REAL NOT NULL, end REAL NOT NULL)')
    connection.execute('CREATE INDEX IF NOT EXISTS clips_camera_time ON clips(camera,start)')
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def owned_file(folder, filename):
    # Отдавать и удалять можно только файлы в сформированной двухуровневой структуре.
    parts = Path(filename).parts
    if len(parts) != 2 or len(parts[0]) != 32 or any(c not in '0123456789abcdef' for c in parts[0]):
        return None
    target = folder / filename
    if target.suffix != '.mp4' or target.is_symlink() or target.parent.is_symlink():
        return None
    return target if target.resolve().is_relative_to(folder.resolve()) else None


def prune(folder, camera_id, cutoff):
    with database(folder) as db:
        for row in db.execute('SELECT file FROM clips WHERE camera=? AND end<?', (camera_id, cutoff)).fetchall():
            target = owned_file(folder, row['file'])
            if target is not None:
                try:
                    target.unlink(missing_ok=True)
                except OSError:
                    continue
            db.execute('DELETE FROM clips WHERE file=?', (row['file'],))


def archive_cameras():
    config = load_camera_config()
    # Открытие пустого архива для чтения не должно создавать файлы.
    folder = archive_folder(config)
    if not (folder / 'archive.sqlite3').is_file():
        return []
    with database(folder) as db:
        rows = {row['camera']: dict(row) for row in db.execute(
            'SELECT camera,MIN(start) AS start,MAX(end) AS end,COUNT(*) AS count FROM clips GROUP BY camera')}
    names = {item['id']: item['name'] for item in config.get('camera_archive_bindings', {}).values()}
    names.update({camera['id']: camera['name'] for camera in config['ip_cameras']})
    return [{**row, 'name': names.get(key, key)} for key, row in rows.items()]


def archive_clips(camera_id, start, end):
    folder = archive_folder()
    if not (folder / 'archive.sqlite3').is_file():
        return []
    with database(folder) as db:
        return [dict(row) for row in db.execute(
            'SELECT file,start,end FROM clips WHERE camera=? AND end>? AND start<? ORDER BY start LIMIT 10000',
            (camera_id, start, end))]


def resolve_archive_file(filename, *, camera_ids=None):
    folder = archive_folder()
    target = owned_file(folder, filename)
    if target is None or not target.is_file() or not (folder / 'archive.sqlite3').is_file():
        return None
    with database(folder) as db:
        row = db.execute('SELECT camera FROM clips WHERE file=?', (filename,)).fetchone()
    return target if row and (camera_ids is None or row[0] in camera_ids) else None


def encoder_path():
    encoder = shutil.which('ffmpeg')
    if not encoder:
        try:
            import imageio_ffmpeg
            encoder = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    if not encoder:
        raise RuntimeError('FFmpeg недоступен для постоянной записи')
    return encoder


class ContinuousRecorder:
    """Кодирование не блокирует захват камеры. Сохраняем только последний JPEG."""
    def __init__(self, camera_id, settings, options, *, audio=None):
        self.camera_id, self.settings, self.options = camera_id, settings, options
        self.error = ''
        self._latest = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._process = None
        self.audio = audio

    def feed(self, jpeg):
        with self._lock:
            self._latest = (time.monotonic(), jpeg)
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True, name=f'archive-{self.camera_id}')
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(3)
            process = self._process
            if self._thread.is_alive() and process:
                try:
                    process.kill()
                except OSError:
                    pass
                self._thread.join(1)

    def _run(self):
        while not self._stop.is_set():
            try:
                self._encode_segment()
                self.error = ''
            except Exception as error:
                message = str(error) if isinstance(error, (OSError, RuntimeError)) else type(error).__name__
                if message != self.error:
                    log_event('camlan', 'CONTINUOUS_RECORDING_FAILED', f'camera_id={self.camera_id} error={message}')
                self.error = message
                self._stop.wait(10)

    def _encode_segment(self):
        folder = archive_folder(self.settings)
        key = hashlib.sha256(self.camera_id.encode()).hexdigest()[:32]
        camera_folder = folder / key
        if camera_folder.is_symlink():
            raise OSError('Папка архива камеры не должна быть ссылкой')
        camera_folder.mkdir(exist_ok=True)
        # Незаконченные части после прерывания процесса не попадают в индекс.
        for orphan in camera_folder.glob('*.part'):
            if time.time() - orphan.stat().st_mtime > 3600:
                orphan.unlink(missing_ok=True)
        retention = int(self.options.get('retention_hours', 24)) * 3600
        prune(folder, self.camera_id, time.time() - retention)
        fps = max(1, min(15, int(self.settings.get('camera_fps', 30))))
        started = time.time()
        target = camera_folder / f'{int(started * 1000)}-{uuid4().hex[:12]}.mp4'
        partial = target.with_suffix('.part')
        command = [encoder_path(), '-hide_banner', '-loglevel', 'error', '-y',
                   '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', str(fps), '-i', 'pipe:0',
                   '-an', '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2', '-c:v', 'libx264',
                   '-threads', '1', '-preset', 'veryfast', '-crf', '24', '-pix_fmt', 'yuv420p',
                   '-movflags', '+faststart', '-f', 'mp4', str(partial)]
        frames = 0
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        self._process = process
        clock = time.monotonic()
        audio_clip = self.audio.begin_clip(clock) if self.audio is not None else None
        try:
            for index in range(fps * SEGMENT_SECONDS):
                if self._stop.is_set():
                    break
                with self._lock:
                    latest = self._latest
                if latest is None or time.monotonic() - latest[0] > 2:
                    break
                process.stdin.write(latest[1])
                frames += 1
                if self._stop.wait(max(0, clock + (index + 1) / fps - time.monotonic())):
                    break
            process.stdin.close()
            result = process.wait(timeout=5)
            if result != 0:
                raise RuntimeError('Не удалось записать MP4 (FFmpeg)')
            if frames:
                attach_audio(partial, audio_clip, frames / fps, encoder_path,
                             camera_id=self.camera_id, register=lambda process: setattr(self, '_process', process))
                audio_clip = None
                partial.replace(target)
                with database(folder) as db:
                    db.execute('INSERT INTO clips VALUES (?,?,?,?)',
                               (target.relative_to(folder).as_posix(), self.camera_id, started, started + frames / fps))
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass
            if process.poll() is None:
                process.kill()
                process.wait(timeout=3)
            self._process = None
            if audio_clip is not None:audio_clip.close()
            partial.unlink(missing_ok=True)
        if not frames:
            self._stop.wait(.5)
