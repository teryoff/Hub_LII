"""Передаём JPEG-кадры всей сетки через одно соединение с браузером."""
import base64
import json
import time
from contextlib import ExitStack
from camera_audio import RATE


def frame_events(manager, camera_ids, audio_ids=()):
    with ExitStack() as stack:
        readers = {identity: stack.enter_context(manager.get(identity).audio.listen()) for identity in audio_ids}
        yield from _events(manager, camera_ids, readers)


def _events(manager, camera_ids, readers):
    previous = {}
    next_frame = {}
    heartbeat = time.monotonic()
    yield ': connected\n\n'
    while True:
        now = time.monotonic()
        for camera_id, reader in readers.items():
            worker = manager.get(camera_id)
            if worker is None or worker.mode == 'OFF':
                continue
            packets = reader.poll()
            for epoch, pcm in packets:
                payload = json.dumps({'id': camera_id, 'epoch': epoch, 'rate': RATE,
                                      'pcm': base64.b64encode(pcm).decode('ascii')}, separators=(',', ':'))
                yield 'event: audio\ndata: ' + payload + '\n\n'
        for camera_id in camera_ids:
            if now < next_frame.get(camera_id, 0):
                continue
            worker = manager.get(camera_id)
            if worker is None:
                continue
            frame = worker.snapshot()
            if not frame or previous.get(camera_id) is frame:
                continue
            previous[camera_id] = frame
            fps = max(1, min(30, int(worker.settings.get('camera_fps', 30))))
            next_frame[camera_id] = max(next_frame.get(camera_id,now) + 1 / fps,now)
            payload = json.dumps({'id': camera_id, 'jpeg': base64.b64encode(frame).decode('ascii')},
                                 separators=(',', ':'))
            yield 'event: frame\ndata: ' + payload + '\n\n'
        if now - heartbeat >= 1:
            yield ': keepalive\n\n'
            heartbeat = now
        # Опрос с частотой 60 Гц разбивает поток 29,92 Гц на неравномерные интервалы
        # в два или три такта. Короткое ожидание уменьшает разброс без активного опроса.
        time.sleep(.005)
