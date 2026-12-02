"""По одному необязательному PCM-декодеру на камеру, общему для прослушивания и записи."""
from collections import deque
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4
import wave

RATE = 48000
SAMPLE_BYTES = 2
CHUNK_SAMPLES = 960
CHUNK_BYTES = CHUNK_SAMPLES * SAMPLE_BYTES


def decoder_command(source, encoder, position=None):
    command = [encoder, '-nostdin', '-hide_banner', '-loglevel', 'error']
    if urlsplit(source).scheme.lower() == 'rtsp':
        command += ['-rtsp_transport', 'tcp', '-fflags', 'nobuffer',
                    '-analyzeduration', '1000000', '-probesize', '131072', '-timeout', '5000000']
    else:
        command += ['-rw_timeout', '5000000']
    if position is not None and position > 0:
        command += ['-ss', str(position)]
    resample = 'aresample=async=1:first_pts=0'
    if position is None:resample = 'asetpts=PTS-STARTPTS,' + resample
    return command + ['-i', source, '-map', '0:a:0', '-vn', '-sn', '-dn',
                      '-af', resample, '-ac', '1', '-ar', str(RATE),
                      '-c:a', 'pcm_s16le', '-f', 's16le', 'pipe:1']


class AudioClip:
    """Запись PCM на диск. В пропусках оставляем тишину, чтобы не сдвигать звук."""
    def __init__(self, start):
        self.start = start
        self.file = tempfile.TemporaryFile()
        self.samples = 0
        self.received = 0
        self.owner = None
        self.closed = False
        self._lock = threading.Lock()

    def append(self, stamp, pcm):
        offset = round((stamp - self.start) * RATE)
        if offset < 0:
            pcm = pcm[-offset * SAMPLE_BYTES:]
            offset = 0
        if not pcm:
            return
        with self._lock:
            if self.closed:
                return
            # Повторяющиеся и пересекающиеся фрагменты не дублируют звук.
            skip = max(0, self.samples - offset)
            pcm = pcm[skip * SAMPLE_BYTES:]
            if not pcm:
                return
            offset += skip
            self.file.seek(offset * SAMPLE_BYTES)
            self.file.write(pcm)
            self.samples = offset + len(pcm) // SAMPLE_BYTES
            self.received += len(pcm) // SAMPLE_BYTES

    def detach(self):
        owner, self.owner = self.owner, None
        if owner is not None:
            with owner._lock:
                owner._clips.discard(self)

    @contextmanager
    def wav(self, duration):
        self.detach()
        path = None
        try:
            with self._lock:
                count = max(0, round(duration * RATE))
                if self.closed or not self.received or not count:
                    empty = True
                else:
                    empty = False
                    descriptor, name = tempfile.mkstemp(prefix='camlan-audio-', suffix='.wav')
                    os.close(descriptor);path = Path(name)
                    self.file.seek(0)
                    with wave.open(str(path), 'wb') as output:
                        output.setnchannels(1);output.setsampwidth(SAMPLE_BYTES);output.setframerate(RATE)
                        remaining = count * SAMPLE_BYTES
                        while remaining:
                            size = min(65536, remaining)
                            data = self.file.read(size)
                            output.writeframesraw(data + bytes(size - len(data)))
                            remaining -= size
            yield None if empty else path
        finally:
            if path is not None:
                path.unlink(missing_ok=True)
            self.close()

    def close(self):
        self.detach()
        with self._lock:
            if not self.closed:
                self.closed = True
                self.file.close()


class AudioReader:
    def __init__(self, owner):
        self.owner = owner
        self.sequence = owner._sequence

    def poll(self):
        now = time.monotonic()
        with self.owner._lock:
            packets = []
            for item in reversed(self.owner._ring):
                if item[0] <= self.sequence:break
                packets.append(item)
            if packets:
                self.sequence = packets[0][0]
                packets.reverse()
            # После переподключения или задержки вкладка получает текущий звук без старого буфера.
            return [(self.owner.epoch, data) for _, stamp, data in packets if now - .25 <= stamp <= now + .1]


class CameraAudio:
    def __init__(self, source, encoder, *, keep_seconds=20, media_clock=None):
        self.source, self.encoder = source, encoder
        self.keep_seconds = min(124, max(4, keep_seconds))
        self.media_clock = media_clock
        self.status = 'idle'
        self.epoch = uuid4().hex
        self._ring = deque()
        self._clips = set()
        self._sequence = 0
        self._listeners = 0
        self._required = False
        self._active = True
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._process = None

    def require_recording(self, required):
        with self._lock:
            self._active = True
            self._required = bool(required)
            if self._required or self._listeners:
                self._start_locked()
            elif not self._listeners:
                self._stop.set()
                self._kill_locked()

    def _start_locked(self):
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear();self.status = 'starting'
        self._thread = threading.Thread(target=self._run, daemon=True, name='camera-audio')
        self._thread.start()

    @contextmanager
    def listen(self):
        with self._lock:
            self._active = True
            self._listeners += 1
            reader = AudioReader(self)
            self._start_locked()
        try:
            yield reader
        finally:
            with self._lock:
                self._listeners -= 1
                if not self._listeners and not self._required:
                    self._stop.set();self._kill_locked()

    def begin_clip(self, start):
        with self._lock:
            if self.status == 'idle':
                return None
            clip = AudioClip(start);clip.owner = self
            for _, stamp, data in self._ring:
                clip.append(stamp, data)
            self._clips.add(clip)
            return clip

    def _publish(self, stamp, data):
        with self._lock:
            self._sequence += 1
            self._ring.append((self._sequence, stamp, data))
            while self._ring and self._ring[0][1] < stamp - self.keep_seconds:
                self._ring.popleft()
            for clip in tuple(self._clips):
                clip.append(stamp, data)
            self.status = 'ready'

    def _kill_locked(self):
        if self._process is not None and self._process.poll() is None:
            try:self._process.kill()
            except OSError:pass

    def stop(self):
        with self._lock:
            self._active = False;self._required = False
            self._stop.set();self._kill_locked();thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(6)
        with self._lock:
            self._ring.clear();self.status = 'idle'

    def _run(self):
        try:
            while not self._stop.is_set():
                self.status = 'starting';self.epoch = uuid4().hex
                try:
                    self._decode()
                except Exception:
                    pass  # Не записываем в журналы адреса источников и вывод FFmpeg, который может содержать реквизиты подключения.
                if self._stop.is_set():break
                self.status = 'unavailable'
                if self._stop.wait(30):break
        finally:
            with self._lock:
                self.status = 'idle';self._thread = None
                if self._active and (self._listeners or self._required):
                    self._start_locked()
                elif not self._clips:
                    self._ring.clear()

    def _decode(self):
        clock = self.media_clock() if self.media_clock else None
        position = clock[0] if clock else 0.0
        command = decoder_command(self.source, self.encoder(), position if self.media_clock else None)
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, bufsize=0,
                                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0) if os.name == 'nt' else 0)
        with self._lock:
            self._process = process
            if self._stop.is_set():self._kill_locked()
        data = bytearray();anchor = None
        try:
            while not self._stop.is_set():
                part = process.stdout.read(CHUNK_BYTES - len(data))
                if not part:break
                data.extend(part)
                if len(data) < CHUNK_BYTES:continue
                now = time.monotonic()
                if anchor is None:anchor = now - position
                while not self._stop.is_set():
                    clock = self.media_clock() if self.media_clock else None
                    if self.media_clock:
                        if clock is None:
                            self._stop.wait(.01);continue
                        if position > clock[0] + CHUNK_SAMPLES / RATE:
                            self._stop.wait(.01);continue
                        stamp = clock[1] + position - clock[0]
                    else:
                        stamp = anchor + position
                        if now - stamp > .5:
                            anchor = now - position;stamp = now
                    if stamp <= time.monotonic() + .025:break
                    self._stop.wait(.01);now = time.monotonic()
                if self._stop.is_set():break
                self._publish(stamp, bytes(data));data.clear()
                position += CHUNK_SAMPLES / RATE
        finally:
            if process.poll() is None:process.kill()
            process.wait(timeout=5);process.stdout.close()
            with self._lock:
                if self._process is process:self._process = None
