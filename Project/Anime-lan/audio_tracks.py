"""Выбор аудиодорожки с ограниченными по размеру и повторно используемыми версиями MP4."""
from concurrent.futures import Future
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid

from flask import jsonify, request, send_file, url_for


def find_tools(config):
    encoder = str(config.get("ffmpeg_path") or "").strip() or shutil.which("ffmpeg")
    probe = str(config.get("ffprobe_path") or "").strip() or shutil.which("ffprobe")
    if not encoder and probe:
        sibling = Path(probe).with_name("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        if sibling.is_file():
            encoder = str(sibling)
    if not encoder:
        try:
            import imageio_ffmpeg
            encoder = imageio_ffmpeg.get_ffmpeg_exe()
        except (ImportError, RuntimeError):
            pass
    if not probe and encoder:
        sibling = Path(encoder).with_name("ffprobe.exe" if os.name == "nt" else "ffprobe")
        if sibling.is_file():
            probe = str(sibling)
    return encoder, probe


def decode_output(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1251" if os.name == "nt" else "utf-8", errors="replace")


def run_probe(file, encoder, probe):
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    if probe:
        result = subprocess.run(
            [probe, "-v", "error", "-show_streams", "-of", "json", str(file)],
            capture_output=True, timeout=20, creationflags=flags,
        )
        if result.returncode:
            raise RuntimeError("Cannot read audio tracks with FFprobe")
        streams = json.loads(result.stdout)["streams"]
        return [
            {"index": index, "codec": stream.get("codec_name", ""),
             "language": stream.get("tags", {}).get("language", "und"),
             "title": stream.get("tags", {}).get("title", ""),
             "default": bool(stream.get("disposition", {}).get("default"))}
            for index, stream in enumerate(s for s in streams if s.get("codec_type") == "audio")
        ]
    if not encoder:
        raise RuntimeError("FFmpeg is not installed: set ffmpeg_path or install imageio-ffmpeg")
    # Переносимая сборка imageio включает FFmpeg, но в ней нет FFprobe.
    result = subprocess.run(
        [encoder, "-hide_banner", "-i", str(file)], capture_output=True,
        timeout=20, creationflags=flags,
    )
    text = decode_output(result.stderr)
    tracks = []
    active = None
    for line in text.splitlines():
        if re.search(r"Stream #\d+:\d+", line):
            active = None
            match = re.search(r"Stream #\d+:\d+(?:\[[^]]+\])?(?:\(([^)]+)\))?: Audio: ([^, ]+)", line)
            if match:
                active = {"index": len(tracks), "codec": match[2],
                          "language": match[1] or "und", "title": "",
                          "default": "(default)" in line}
                tracks.append(active)
        elif active and re.match(r"\s+title\s*:", line):
            active["title"] = line.split(":", 1)[1].strip()
    if not re.search(r"Stream #\d+:\d+", text):
        raise RuntimeError("FFmpeg could not read this media file")
    return tracks


class AudioCancelled(Exception):
    pass


class AudioProbeBusy(Exception):
    pass


def wait_for_conversion(process, cancelled):
    deadline = time.monotonic() + 1800
    try:
        while True:
            if cancelled.is_set():
                raise AudioCancelled()
            if time.monotonic() >= deadline:
                raise RuntimeError("Audio conversion timed out")
            try:
                return process.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                pass
    except BaseException:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        raise


class AudioRenditions:
    def __init__(self, config, service_id):
        self.encoder, self.probe = find_tools(config)
        self.cache = Path(tempfile.gettempdir()) / "lan-video-audio-v1" / service_id
        self.limit = max(256, int(config.get("audio_cache_mb", 4096))) * 1024 * 1024
        self.lock = threading.Lock()
        self.jobs = {}
        self.tasks = {}
        self.cancelled = {}
        self.metadata = {}
        self.pending_probes = {}
        self.worker = threading.Semaphore(1)

    def fingerprint(self, file):
        stat = file.stat()
        return hashlib.sha256(
            f"{file.resolve()}|{stat.st_size}|{stat.st_mtime_ns}".encode()
        ).hexdigest()

    def tracks(self, file):
        key = self.fingerprint(file)
        with self.lock:
            cached = self.metadata.get(key)
            if cached is not None:
                return cached
            pending = self.pending_probes.get(key)
            owns_probe = pending is None
            if owns_probe:
                if len(self.pending_probes) >= 2:
                    raise AudioProbeBusy()
                pending = self.pending_probes[key] = Future()
        if not owns_probe:
            return pending.result()
        try:
            tracks = run_probe(file, self.encoder, self.probe)
            with self.lock:
                if len(self.metadata) >= 128:
                    self.metadata.pop(next(iter(self.metadata)))
                self.metadata[key] = tracks
            pending.set_result(tracks)
            return tracks
        except BaseException as error:
            pending.set_exception(error)
            raise
        finally:
            with self.lock:
                self.pending_probes.pop(key, None)

    def output(self, file, track):
        return self.cache / f"{self.fingerprint(file)}-{track}.mp4"

    def status(self, file, track):
        output = self.output(file, track)
        if output.is_file():
            os.utime(output, None)
            return {"state": "ready"}
        with self.lock:
            return dict(self.jobs.get(str(output), {"state": "missing"}))

    def prepare(self, file, track, client=None):
        if not self.encoder:
            raise RuntimeError("FFmpeg is not installed: set ffmpeg_path or install imageio-ffmpeg")
        tracks = self.tracks(file)
        if track < 0 or track >= len(tracks):
            raise ValueError("Unknown audio track")
        output = self.output(file, track)
        state = self.status(file, track)
        if state["state"] == "ready":
            return state
        with self.lock:
            self.expire_cancellations()
            # После отмены запроса браузера анализ исходного файла может ещё выполняться.
            if client is not None and client in self.cancelled:
                return {"state": "cancelled"}
            existing = self.jobs.get(str(output), {})
            if existing.get("state") == "working":
                task = self.tasks[str(output)]
                if task["cancel"].is_set():
                    return {"state": "busy"}
                task["clients"].add(client)
                return dict(existing)
            if not self.worker.acquire(blocking=False):
                return {"state": "busy"}
            task = {"cancel": threading.Event(), "clients": {client}}
            self.tasks[str(output)] = task
            if len(self.jobs) >= 128:
                self.jobs = {key: value for key, value in self.jobs.items() if value["state"] == "working"}
            self.jobs[str(output)] = {"state": "working"}
        try:
            threading.Thread(target=self.convert, args=(file, track, output, task), daemon=True).start()
        except RuntimeError:
            with self.lock:
                self.tasks.pop(str(output), None)
                self.jobs.pop(str(output), None)
            self.worker.release()
            raise
        return {"state": "working"}

    def expire_cancellations(self):
        now = time.monotonic()
        self.cancelled = {key: expiry for key, expiry in self.cancelled.items() if expiry > now}
        while len(self.cancelled) >= 2048:
            self.cancelled.pop(next(iter(self.cancelled)))

    def cancel(self, client):
        with self.lock:
            self.expire_cancellations()
            self.cancelled[client] = time.monotonic() + 1800
            shared = False
            for task in self.tasks.values():
                if client not in task["clients"]:
                    continue
                task["clients"].discard(client)
                if task["clients"]:
                    shared = True
                else:
                    task["cancel"].set()
            return {"state": "cancelled", "shared": shared}

    def prune(self, reserve):
        # Текущий создаваемый файл уже учтён в reserve. При очистке его нужно сохранить.
        cutoff = time.time() - 3600
        for part in self.cache.glob("*.part.mp4"):
            try:
                if part.lstat().st_mtime < cutoff:
                    part.unlink()
            except OSError:
                pass
        files = sorted((p for p in self.cache.glob("*.mp4")
                        if not p.name.endswith(".part.mp4")), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in files)
        for path in files:
            if total + reserve <= self.limit:
                break
            try:
                size = path.stat().st_size
                path.unlink()
                total -= size
            except OSError:
                pass
        if total + reserve > self.limit:
            raise RuntimeError("Audio cache is full; increase audio_cache_mb")

    def convert(self, file, track, output, task):
        temporary = output.with_name(f"{output.stem}-{uuid.uuid4().hex}.part.mp4")
        cancelled = task["cancel"]
        try:
            if cancelled.is_set():
                raise AudioCancelled()
            self.cache.mkdir(parents=True, exist_ok=True)
            reserve = min(self.limit, int(file.stat().st_size * 1.15) + 16 * 1024 * 1024)
            if file.stat().st_size > self.limit:
                raise RuntimeError("This file exceeds audio_cache_mb")
            self.prune(reserve)
            if shutil.disk_usage(self.cache).free < reserve + 256 * 1024 * 1024:
                raise RuntimeError("Not enough free space for the audio cache")
            # Кодируется только выбранное аудио. Видеопакеты копируются без изменений.
            with tempfile.TemporaryFile() as errors:
                if cancelled.is_set():
                    raise AudioCancelled()
                with subprocess.Popen(
                    [self.encoder, "-nostdin", "-hide_banner", "-v", "error",
                     "-i", str(file), "-map", "0:v:0", "-map", f"0:a:{track}",
                     "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-ar", "48000",
                     "-threads", "1", "-sn", "-dn", "-movflags", "+faststart",
                     "-fs", str(self.limit), "-y", str(temporary)],
                    stdout=subprocess.DEVNULL, stderr=errors,
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
                ) as process:
                    returncode = wait_for_conversion(process, cancelled)
                if returncode:
                    errors.seek(0)
                    detail = decode_output(errors.read(2048))
                    raise RuntimeError("Audio conversion failed: " + detail)
            if not temporary.is_file() or temporary.stat().st_size == 0:
                raise RuntimeError("FFmpeg did not produce a playable file")
            if temporary.stat().st_size >= self.limit - 1024 * 1024:
                raise RuntimeError("Audio cache limit reached before conversion completed")
            if self.output(file, track) != output:
                raise RuntimeError("Source file changed during conversion")
            self.prune(temporary.stat().st_size)
            with self.lock:
                if cancelled.is_set():
                    raise AudioCancelled()
                os.replace(temporary, output)
                self.jobs.pop(str(output), None)
        except AudioCancelled:
            with self.lock:
                self.jobs[str(output)] = {"state": "cancelled"}
        except Exception as error:
            with self.lock:
                if len(self.jobs) >= 128:
                    self.jobs = {k: v for k, v in self.jobs.items() if v["state"] == "working"}
                self.jobs[str(output)] = {"state": "error", "error": str(error)}
        finally:
            try:
                temporary.unlink(missing_ok=True)
            finally:
                with self.lock:
                    self.tasks.pop(str(output), None)
                self.worker.release()


def install_audio_routes(app, config, service_id, resolve_file):
    store = AudioRenditions(config, service_id)

    def source():
        return resolve_file(request.args.get("folder", ""), request.args.get("episode", ""))

    def track_index():
        try:
            value = int(request.args.get("track", ""))
        except ValueError:
            raise ValueError("Invalid audio track")
        if value < 0:
            raise ValueError("Invalid audio track")
        return value

    def client_id(value, optional=False):
        if value is None and optional:
            return None
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
            raise ValueError("Invalid audio request ID")
        return value

    @app.post("/api/audio-rendition/cancel")
    def cancel_audio_rendition():
        data = request.get_json(silent=True)
        try:
            value = data.get("request_id") if isinstance(data, dict) else None
            return jsonify(store.cancel(client_id(value)))
        except ValueError as error:
            return jsonify(error=str(error)), 400

    @app.get("/api/audio-tracks")
    def audio_tracks():
        file = source()
        try:
            return jsonify(tracks=store.tracks(file), available=bool(store.encoder))
        except AudioProbeBusy:
            return jsonify(error="Audio analysis is busy; try again", tracks=[], available=False), 503
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            return jsonify(error=str(error), tracks=[], available=False), 503

    @app.route("/api/audio-rendition", methods=["GET", "POST"])
    def audio_rendition():
        file = source()
        try:
            track = track_index()
            client = client_id(request.args.get("request_id"), optional=True)
            state = store.prepare(file, track, client) if request.method == "POST" else store.status(file, track)
            if state["state"] == "ready":
                state["url"] = url_for("audio_media", folder=request.args["folder"],
                                       episode=request.args["episode"], track=track)
            return jsonify(state)
        except AudioProbeBusy:
            return jsonify(state="busy")
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            return jsonify(state="error", error=str(error)), 400

    @app.get("/audio-media")
    def audio_media():
        file = source()
        try:
            output = store.output(file, track_index())
            if not output.is_file():
                return jsonify(error="Audio rendition expired; select the track again"), 404
            return send_file(output, mimetype="video/mp4", conditional=True)
        except ValueError as error:
            return jsonify(error=str(error)), 400

    return store
