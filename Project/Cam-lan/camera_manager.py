from __future__ import annotations

import atexit
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

import cv2
import numpy as np

from camera_config import build_stream_url, load_camera_config, update_camera_mode
from audit_logging import log_event
from continuous_recording import ContinuousRecorder, encoder_path
from camera_audio import CameraAudio
from camera_motion import MotionPublisher
from common_config import CAMLAN_CONFIG_DEFAULT
from motion_overlay import recording_jpeg
from motion_detection import MotionDetector
from motion_recording import write_recording
from camera_playback import FrameRate, FrameTimings, HLSPlayback, is_hls


MODES = ("STREAM", "DETECT", "OFF")


class CameraWorker:
    def __init__(self, definition: dict[str, Any], settings: dict[str, Any]) -> None:
        self.definition = definition
        self.settings = settings
        self.camera_id = definition["id"]
        self.mode = definition.get("mode", settings.get("camera_mode", "STREAM"))
        self.status = "starting"
        self._logged_availability = None
        self.error = ""
        self.last_frame_at = 0.0
        self.last_motion = "NONE"
        self.motion_active = False
        self._motion_boxes = []
        self.real_fps = 0.0
        self.source_fps = 0.0
        self._decoded_rate = FrameRate()
        self._output_rate = FrameRate()
        self._timings = FrameTimings()
        self._next_publish = 0.0
        self.capture_backend = ""
        self._frame: bytes | None = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._restart = threading.Event()
        self._thread: threading.Thread | None = None
        self._capture: cv2.VideoCapture | HLSPlayback | None = None
        self._previous_gray: np.ndarray | None = None
        self._motion_detector = MotionDetector()
        self._prebuffer: deque[tuple[float, bytes]] = deque()
        self._recording: list[bytes] | None = None
        self._last_motion_at = 0.0
        self._continuous: ContinuousRecorder | None = None
        self._motion_events = MotionPublisher(self.camera_id)
        self._motion_event_error = False
        self._audio_clock = None
        self.audio = CameraAudio(definition.get('url', ''), encoder_path,
                                 keep_seconds=int(settings.get('save_before_seconds', 15)) + 4)
        self._recording_audio = None
        self._recording_started = self._recording_ended = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"cam-{self.camera_id}")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=5)
        if not self._thread or not self._thread.is_alive():
            self._release()

    def restart(self) -> None:
        self.status = "starting"
        self.error = ""
        self._clear_frame()
        self._restart.set()

    def set_mode(self, mode: str) -> str:
        mode = str(mode).upper()
        if mode not in MODES:
            raise ValueError("Unknown camera mode")
        self.mode = mode
        if mode == "OFF":
            self._clear_frame()
            self.status = "disabled"
            self.real_fps = 0.0
        else:
            self.restart()
        return mode

    def update(self, definition: dict[str, Any], settings: dict[str, Any]) -> None:
        changed = definition != self.definition or settings != self.settings
        self.definition = definition
        self.settings = settings
        self.mode = definition.get("mode", self.mode)
        if changed:
            self.restart()

    def snapshot(self) -> bytes | None:
        with self._lock:
            return self._frame

    def _clear_frame(self) -> None:
        with self._lock:
            self._frame = None

    def _set_availability(self, status: str, error: str = "") -> None:
        self.status = status
        self.error = error
        availability = "online" if status == "online" else "offline"
        if status not in {"online", "offline"} or availability == self._logged_availability:
            return
        self._logged_availability = availability
        log_event(
            "camlan",
            "CAMERA_ONLINE" if availability == "online" else "CAMERA_OFFLINE",
            f"camera_id={self.camera_id}" + (f" reason={error}" if error else ""),
        )

    def public_state(self) -> dict[str, Any]:
        now = time.time()
        frame = self.snapshot()
        capture=self._capture
        output_fps=round(self._output_rate.value() if self.status=='online' else 0,2)
        return {
            "id": self.camera_id,
            "archive_id": self.definition.get("archive_id", self.camera_id),
            "name": self.definition["name"],
            "kind": self.definition["kind"],
            "mode": self.mode,
            "status": self.status,
            "online": self.status == "online" and now - self.last_frame_at < 5,
            "error": self.error,
            "fps": output_fps,
            "output_fps": output_fps,
            "decode_fps": round((capture.decode_rate.value() if isinstance(capture,HLSPlayback) else self._decoded_rate.value())
                                if capture is not None and self.mode!='OFF' else 0,2),
            "requested_fps": int(self.settings.get("camera_fps", 30)),
            "source_fps": round(self.source_fps, 3),
            "buffered_seconds": round(capture.buffered_seconds,2) if isinstance(capture,HLSPlayback) else 0,
            "backend": self.capture_backend,
            "timings": self._timings.snapshot(),
            "frame_age_seconds": round(max(0, now-self.last_frame_at), 2) if self.last_frame_at else None,
            "frame_bytes": len(frame) if frame is not None else 0,
            "last_motion": self.last_motion,
            "motion": self.motion_active,
            "motion_detection": self.definition.get("motion_detection", False),
            "motion_events": self.definition.get("motion_events", False),
            "source": self.definition.get("public_source", ""),
            "width": int(self.settings.get("camera_width", 1920)),
            "height": int(self.settings.get("camera_height", 1080)),
            "continuous_recording": bool(self.definition.get("continuous_recording", {}).get("enabled")),
            "recording_error": self._continuous.error if self._continuous else "",
            "audio_status": self.audio.status,
        }

    def stream(self, fallback: bytes) -> Iterator[bytes]:
        boundary = b"--frame\r\nContent-Type: image/jpeg\r\nCache-Control: no-store\r\n\r\n"
        next_frame_at = time.perf_counter()
        while not self._stop.is_set():
            frame = self.snapshot() or fallback
            yield boundary + frame + b"\r\n"
            frame_interval = 1 / max(1, min(120, int(self.settings.get("camera_fps", 30))))
            next_frame_at += frame_interval
            delay = next_frame_at - time.perf_counter()
            if delay <= 0:
                next_frame_at = time.perf_counter()
                continue
            if self._stop.wait(delay):
                break

    def _open(self) -> cv2.VideoCapture | HLSPlayback:
        source = self.definition["url"]
        hls=is_hls(source)
        candidates = [
            ("FFMPEG", getattr(cv2, "CAP_FFMPEG", None)),
            ("AUTO", cv2.CAP_ANY),
        ]

        attempted: set[int] = set()
        for backend_name, backend in candidates:
            if backend is None or int(backend) in attempted:
                continue
            attempted.add(int(backend))
            try:
                capture = cv2.VideoCapture(source, int(backend), [
                    cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, 10000 if hls else 3000,
                    cv2.CAP_PROP_READ_TIMEOUT_MSEC, 5000 if hls else 3000,
                ])
            except cv2.error:
                continue
            if not capture.isOpened():
                capture.release()
                continue

            try:
                capture.set(cv2.CAP_PROP_FRAME_WIDTH, int(self.settings["camera_width"]))
                capture.set(cv2.CAP_PROP_FRAME_HEIGHT, int(self.settings["camera_height"]))
                # Для потоков FFmpeg эти методы не управляют воспроизведением.
                self.source_fps = max(0.0, float(capture.get(cv2.CAP_PROP_FPS) or 0.0))
            except cv2.error:
                capture.release()
                continue
            self.capture_backend = backend_name
            if hls:
                return HLSPlayback(capture,self.source_fps,lambda:self._stop.is_set() or self._restart.is_set() or self.mode=='OFF')
            return capture

        self.source_fps = 0.0
        self.capture_backend = ""
        return cv2.VideoCapture()

    def _release(self) -> None:
        capture = self._capture
        self._capture = None
        if capture is not None:
            try:
                capture.release()
            except Exception:
                pass
        if self._continuous is not None:
            self._continuous.stop()
            self._continuous = None
        self._reset_motion()
        self.audio.stop()
        self._audio_clock = None

    def _run(self) -> None:
        try:
            self._capture_loop()
        finally:
            # VideoCapture.read и release должны вызываться из одного потока.
            # Вызов release из HTTP-обработчика переключения режима или остановки может аварийно завершить FFmpeg.
            self._release()

    def _capture_loop(self) -> None:
        while not self._stop.is_set():
            if self.mode == "OFF":
                self.status = "disabled"
                self._release()
                self._stop.wait(0.35)
                continue
            if self._restart.is_set():
                self._restart.clear()
                self._release()
                self._previous_gray = None
            if self._capture is None or not self._capture.isOpened():
                self.status = "starting"
                self._capture = self._open()
                self.audio.source = self.definition['url']
                self.audio.media_clock = (lambda: self._audio_clock) if isinstance(self._capture, HLSPlayback) else None
                self.audio.keep_seconds = min(124, int(self.settings.get('save_before_seconds', 15)) + 4)
                self.audio.require_recording(bool(self.definition.get('continuous_recording', {}).get('enabled') or
                                                 self.mode == 'DETECT' and self.definition.get('motion_detection')))
                self._next_publish=0.0
                self._decoded_rate=FrameRate();self._output_rate=FrameRate()
                if not self._capture.isOpened():
                    self._set_availability("offline", "connection_failed")
                    self.real_fps = 0.0
                    self._clear_frame()
                    self._release()
                    self._stop.wait(2.0)
                    continue

            started_read = time.monotonic()
            try:
                success, frame = self._capture.read()
            except cv2.error:
                if self._stop.is_set():
                    break
                self._set_availability("offline", "read_failed")
                self.real_fps = 0.0
                self._clear_frame()
                self._release()
                self._stop.wait(1.2)
                continue
            self._timings.observe('read', time.monotonic()-started_read)
            if self._stop.is_set() or self.mode == "OFF" or self._restart.is_set():
                continue
            if not success or frame is None:
                self._set_availability("offline", "no_frames")
                self.real_fps = 0.0
                self._clear_frame()
                self._release()
                self._stop.wait(1.2)
                continue

            self._decoded_rate.observe()
            if isinstance(self._capture, HLSPlayback):
                self._audio_clock = (self._capture.position, time.monotonic())
            # Поток RTSP/MJPEG нужно читать со скоростью источника.
            # Отбрасываем лишние выходные кадры, чтобы задержка камеры не накапливалась.
            now=time.monotonic()
            period=1/max(1,min(30,int(self.settings.get('camera_fps',30))))
            if now+.001<self._next_publish:continue
            self._next_publish=max(self._next_publish,now-period)+period
            started_process = time.monotonic()

            target_width = int(self.settings.get("camera_width", frame.shape[1]))
            target_height = int(self.settings.get("camera_height", frame.shape[0]))
            if frame.shape[1] != target_width or frame.shape[0] != target_height:
                interpolation = cv2.INTER_AREA if target_width < frame.shape[1] or target_height < frame.shape[0] else cv2.INTER_LINEAR
                frame = cv2.resize(frame, (target_width, target_height), interpolation=interpolation)

            quality = int(self.settings.get("jpeg_quality", 82))
            started_jpeg = time.monotonic()
            encoded, buffer = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, quality])
            self._timings.observe('jpeg', time.monotonic()-started_jpeg)
            if not encoded:
                continue
            jpeg = buffer.tobytes()
            with self._lock:
                if self._stop.is_set() or self.mode == "OFF" or self._restart.is_set():
                    continue
                self._frame = jpeg
            self._set_availability("online")
            self.last_frame_at = time.time()
            self._output_rate.observe()
            self.real_fps=self._output_rate.value()
            options = self.definition.get("continuous_recording", {})
            if options.get("enabled"):
                if self._continuous is None:
                    self._continuous = ContinuousRecorder(self.definition.get("archive_id", self.camera_id), self.settings, options,
                                                          audio=self.audio)
                self._continuous.feed(jpeg)

            started_motion = time.monotonic()
            if self.definition.get("motion_detection"):
                self._detect_motion(frame, jpeg)
            else:
                self._reset_motion()
            self._timings.observe('motion', time.monotonic()-started_motion)
            self._timings.observe('process', time.monotonic()-started_process)

    def _finish_motion_recording(self) -> None:
        recording = self._recording
        audio = self._recording_audio
        self._recording_audio = None
        self._recording = None
        if recording:
            options = {}
            if audio is not None:
                audio.detach()
                period = 1 / max(1, self.real_fps or self.settings.get('camera_fps', 30))
                duration = max(period, self._recording_ended - self._recording_started + period)
                options = {'audio': audio, 'duration': duration}
            threading.Thread(target=self._save_recording, args=(recording,), kwargs=options, daemon=True).start()
        elif audio is not None:
            audio.close()
        self._recording_started = self._recording_ended = None

    def _reset_motion(self) -> None:
        self.motion_active = False
        self._motion_boxes = []
        self.last_motion = "NONE"
        self._previous_gray = None
        self._motion_detector.reset()
        self._prebuffer.clear()
        self._last_motion_at = 0.0
        self._motion_events.reset()
        self._finish_motion_recording()

    def _detect_motion(self, frame: np.ndarray, jpeg: bytes) -> None:
        if not self.definition.get('motion_detection') or self.mode=='OFF':
            self._reset_motion()
            return
        now = time.time()
        before = int(self.settings.get("save_before_seconds", 15))
        if self.mode == 'DETECT':
            self._prebuffer.append((now, jpeg))
        else:
            self._prebuffer.clear()
        while self._prebuffer and now - self._prebuffer[0][0] > before:
            self._prebuffer.popleft()

        minimum = int(self.settings.get("motion_min_area", 3000))
        self._motion_boxes = self._motion_detector.observe(frame, minimum)
        self._previous_gray = self._motion_detector.previous
        detected = bool(self._motion_boxes)
        self.motion_active = detected
        try:
            if self.definition.get('motion_events'):
                self._motion_events.observe(detected, detecter_folder=self.settings.get('detecter_folder'))
            else:
                self._motion_events.reset()
            if self._motion_event_error:
                log_event('camlan','MOTION_EVENTS_RECOVERED',f'camera_id={self.camera_id}')
            self._motion_event_error = False
        except Exception as error:
            if not self._motion_event_error:
                log_event('camlan','MOTION_EVENTS_FAILED',f'camera_id={self.camera_id} error={type(error).__name__}')
            self._motion_event_error = True

        if detected:
            self._last_motion_at = now
            self.last_motion = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if self.mode != 'DETECT':
            return
        saved_jpeg=recording_jpeg(frame,jpeg,self._motion_boxes,
                                 self.settings.get('motion_box_color',CAMLAN_CONFIG_DEFAULT['motion_box_color']),
                                 int(self.settings.get('jpeg_quality',82)))
        if self._prebuffer:
            self._prebuffer[-1]=(now,saved_jpeg)
        if detected:
            if self._recording is None:
                self._recording = [item for _, item in self._prebuffer]
                self._recording_started = time.monotonic() - (now - self._prebuffer[0][0]) if self._prebuffer else time.monotonic()
                self._recording_audio = self.audio.begin_clip(self._recording_started)
                log_event("camlan", "RECORDING_STARTED", f"camera_id={self.camera_id}")
                # Текущий кадр уже находится в предварительном буфере.
                self._recording_ended = time.monotonic()
                return
        if self._recording is not None:
            self._recording.append(saved_jpeg)
            self._recording_ended = time.monotonic()
            after = int(self.settings.get("save_after_seconds", 15))
            if now - self._last_motion_at > after:
                self._finish_motion_recording()

    def _save_recording(self, frames: list[bytes], *, audio=None, duration=None) -> None:
        if not frames:
            log_event("camlan", "RECORDING_FAILED", f"camera_id={self.camera_id} reason=no_frames")
            return
        try:
            from service_folders import resolve_folder
            folder = resolve_folder('camlan', self.settings.get('detecter_folder'), writable=True)
            first = cv2.imdecode(np.frombuffer(frames[0], np.uint8), cv2.IMREAD_COLOR)
            if first is None:
                raise ValueError("first_frame_decode_failed")
            stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
            camera_key = self.camera_id.encode('utf-8').hex()
            target = folder / f"motion-{camera_key}--{stamp}.mp4"
            fps = len(frames) / duration if duration else max(1,min(120,float(self.real_fps or self.settings.get('camera_fps',30))))
            if audio is None:write_recording(target, frames, fps)
            else:write_recording(target, frames, fps, audio=audio)
            files = sorted(folder.glob("*.mp4"), key=lambda item: item.stat().st_mtime)
            maximum = int(self.settings.get("max_records", 150))
            for old_file in files[:-maximum]:
                try:
                    old_file.unlink()
                except OSError:
                    pass
        except Exception as error:
            if audio is not None:audio.close()
            log_event(
                "camlan",
                "RECORDING_FAILED",
                f"camera_id={self.camera_id} error={type(error).__name__}",
            )
            return
        log_event(
            "camlan",
            "RECORDING_STOPPED",
            f"camera_id={self.camera_id} file={target.name}",
        )


class CameraManager:
    def __init__(self, fallback_path: Path) -> None:
        self.fallback = self._load_fallback(fallback_path)
        self.workers: dict[str, CameraWorker] = {}
        self._lock = threading.RLock()
        self._stopped = False
        self.reload()
        atexit.register(self.stop)

    @staticmethod
    def _load_fallback(path: Path) -> bytes:
        image = cv2.imread(str(path))
        if image is None:
            image = np.zeros((720, 1280, 3), dtype=np.uint8)
        encoded, buffer = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buffer.tobytes() if encoded else b""

    def _definitions(self, config: dict[str, Any]) -> list[dict[str, Any]]:
        definitions = []
        for camera in config.get("ip_cameras", []):
            if camera.get("hidden", False) or not camera.get("enabled", True):
                continue
            definitions.append({
                "id": camera["id"], "name": camera["name"], "kind": "ip",
                "archive_id": camera.get("archive_id") or camera["id"],
                "url": build_stream_url(camera),
                "public_source": camera.get("host") or "DIRECT URL",
                "mode": camera.get("mode", "STREAM"),
                "continuous_recording": camera.get("continuous_recording", {}),
                "motion_events": camera.get("motion_events", False),
                "motion_detection": camera.get("motion_detection", False),
            })
        return definitions

    def reload(self) -> None:
        config = load_camera_config()
        definitions = self._definitions(config)
        with self._lock:
            expected = {definition["id"] for definition in definitions}
            for camera_id in set(self.workers) - expected:
                self.workers.pop(camera_id).stop()
            for definition in definitions:
                worker = self.workers.get(definition["id"])
                if worker is None:
                    worker = CameraWorker(definition, config)
                    self.workers[definition["id"]] = worker
                    worker.start()
                else:
                    worker.update(definition, config)

    def stop(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        for worker in list(self.workers.values()):
            worker.stop()

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [worker.public_state() for worker in self.workers.values()]

    def get(self, camera_id: str) -> CameraWorker | None:
        with self._lock:
            return self.workers.get(camera_id)

    def set_mode(self, camera_id: str, mode: str | None = None) -> str:
        worker = self.get(camera_id)
        if worker is None:
            raise KeyError(camera_id)
        if mode is None:
            mode = MODES[(MODES.index(worker.mode) + 1) % len(MODES)]
        mode = update_camera_mode(camera_id, mode)
        return worker.set_mode(mode)

    def restart(self, camera_id: str) -> None:
        worker = self.get(camera_id)
        if worker is None:
            raise KeyError(camera_id)
        worker.restart()

    def reconnect_all(self) -> None:
        self.reload()
        with self._lock:
            for worker in self.workers.values():
                worker.restart()

