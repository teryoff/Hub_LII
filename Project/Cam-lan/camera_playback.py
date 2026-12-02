"""Ограниченная предзагрузка HLS и показ по PTS. Нативным захватом управляет один поток."""
from collections import deque
import math
from threading import Condition, Thread
from time import monotonic
from urllib.parse import urlsplit

import cv2
import numpy as np


def is_hls(source):
    url=urlsplit(str(source))
    return url.scheme.lower() in {'http','https'} and url.path.lower().endswith('.m3u8')


class FrameRate:
    def __init__(self):self.samples=deque(maxlen=512)
    def observe(self,now=None):
        self.samples.append(monotonic() if now is None else now)
    def value(self,now=None):
        now=monotonic() if now is None else now
        samples=[t for t in list(self.samples) if now-2<=t<=now]
        return (len(samples)-1)/(now-samples[0]) if len(samples)>1 and now>samples[0] else 0.0


class FrameTimings:
    """Средняя и пиковая длительность за последнее время позволяют отличить ожидание источника от локальной обработки."""
    def __init__(self):
        self.samples = {stage: deque(maxlen=64) for stage in ('read', 'process', 'jpeg', 'motion')}

    def observe(self, stage, seconds):
        self.samples[stage].append(max(0.0, seconds) * 1000)

    def snapshot(self):
        result = {}
        for stage, samples in self.samples.items():
            values = list(samples)
            result[stage + '_ms'] = round(sum(values) / len(values), 2) if values else 0
            result[stage + '_max_ms'] = round(max(values), 2) if values else 0
        return result


class MediaClock:
    """Исправляем отсутствующие, убывающие и скачущие PTS без подстановки DTS."""
    def __init__(self,fps):
        self.step=1/(fps if math.isfinite(fps) and 0<fps<=240 else 30)
        self.raw=None;self.position=0.0;self.started=False
    def advance(self,seconds):
        valid=math.isfinite(seconds) and seconds>=0
        if self.started:
            delta=seconds-self.raw if valid and self.raw is not None else 0
            self.position+=delta if 0<delta<=5 else self.step
        if valid:self.raw=seconds
        self.started=True
        return self.position


class HLSPlayback:
    # Предзагрузка JPEG позволяет не держать сотни мегабайт несжатых кадров 1080p.
    # Порядок декодирования сохраняется. Временем показа управляют метки PTS.
    MAX_SECONDS=4.0
    PREBUFFER_SECONDS=3.0
    MAX_FRAMES=256
    MAX_BYTES=32*1024*1024

    def __init__(self,capture,fps,cancelled=lambda:False):
        self.capture=capture;self.fps=fps;self.cancelled=cancelled
        self.condition=Condition();self.queue=deque();self.bytes=0
        self.closed=False;self.finished=False;self.limited=False
        self.buffering=True;self.anchor=None;self.position=0.0
        self.decode_rate=FrameRate();self.read_seconds=0.0;self.max_read_seconds=0.0
        self.reader=Thread(target=self._decode,name='cam-hls-reader',daemon=True)
        self.reader.start()

    def _full(self,size):
        return self.queue and (len(self.queue)>=self.MAX_FRAMES or self.bytes+size>self.MAX_BYTES or
                              self.queue[-1][0]-self.queue[0][0]>=self.MAX_SECONDS)

    def _decode(self):
        clock=MediaClock(self.fps)
        try:
            while not self.closed:
                start=monotonic();ok,frame=self.capture.read();elapsed=monotonic()-start
                self.read_seconds=elapsed;self.max_read_seconds=max(self.max_read_seconds,elapsed)
                if not ok or frame is None:break
                self.decode_rate.observe()
                seconds=float(self.capture.get(cv2.CAP_PROP_POS_MSEC))/1000
                position=clock.advance(seconds)
                ok,jpeg=cv2.imencode('.jpg',frame,[cv2.IMWRITE_JPEG_QUALITY,95])
                if not ok:continue
                data=jpeg.tobytes()
                if len(data)>self.MAX_BYTES:break
                with self.condition:
                    while not self.closed and self._full(len(data)):
                        self.limited=True;self.condition.notify_all();self.condition.wait(.05)
                    if self.closed:break
                    self.limited=False
                    self.queue.append((position,data));self.bytes+=len(data)
                    self.condition.notify_all()
        except (cv2.error,ValueError,TypeError):
            pass
        finally:
            # Не вызываем release из HTTP-обработчика или потока показа, пока FFmpeg выполняет read().
            # Обе операции выполняет поток захвата.
            try:self.capture.release()
            finally:
                with self.condition:self.finished=True;self.condition.notify_all()

    def isOpened(self):
        return not self.closed and (not self.finished or bool(self.queue))

    def read(self):
        with self.condition:
            while not self.closed and not self.cancelled():
                if not self.queue:
                    if self.finished:return False,None
                    self.buffering=True;self.condition.wait(.05);continue
                if self.buffering:
                    span=self.queue[-1][0]-self.queue[0][0]
                    if span<self.PREBUFFER_SECONDS and not self.limited and not self.finished:
                        self.condition.wait(.05);continue
                    self.anchor=monotonic()-self.queue[0][0];self.buffering=False
                position,data=self.queue[0]
                now=monotonic();due=self.anchor+position
                if now-due>.25:
                    # После сетевой паузы или приостановки процесса не ускоряем воспроизведение.
                    # Переносим точку отсчёта и сохраняем интервалы между кадрами.
                    self.anchor=now-position;due=now
                if due>now:
                    self.condition.wait(min(.05,due-now));continue
                self.queue.popleft();self.bytes-=len(data);self.position=position
                self.condition.notify_all();break
            else:return False,None
        frame=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
        return frame is not None,frame

    def release(self):
        with self.condition:
            self.closed=True;self.queue.clear();self.bytes=0;self.condition.notify_all()
        if self.reader.is_alive():self.reader.join(timeout=6)

    @property
    def buffered_seconds(self):
        with self.condition:return self.queue[-1][0]-self.queue[0][0] if self.queue else 0.0
