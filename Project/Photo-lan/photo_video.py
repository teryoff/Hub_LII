"""FFmpeg читает локальные файлы для проверки и постеров. Браузерные копии создаются по требованию с ограничением размера."""
from datetime import datetime
from pathlib import Path
import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from photo_formats import VIDEO_MIMES
from photo_paths import PhotoError, checked, plain
from audit_logging import log_event

_lock = threading.Lock()
_jobs = {}
_encoder = threading.Semaphore(1)


def ffmpeg():
    import imageio_ffmpeg
    executable = shutil.which('ffmpeg') or imageio_ffmpeg.get_ffmpeg_exe()
    if not executable: raise PhotoError('FFmpeg недоступен. Выполните установку зависимостей', 503)
    return executable


def input_args(source):
    # Загрузка видео принимает один файл. Плейлисты, способные читать другие пути, не поддерживаются.
    return ['-protocol_whitelist', 'file,pipe', '-format_whitelist',
            'mov,matroska,webm,avi,mpeg,mpegvideo,mpegts,asf,flv,ogg,rm,mxf,dv,nut,gxf,yuv4mpegpipe,h264,hevc,av1,obu,ivf,mjpeg',
            '-threads', '2', '-i', str(source)]


def run(args, timeout=60):
    try:
        result = subprocess.run([ffmpeg(), '-hide_banner', '-nostdin', *args], capture_output=True,
                                timeout=timeout, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise PhotoError('Не удалось обработать видео: повреждённый файл или неподдерживаемый кодек', 415)
        return result
    except subprocess.TimeoutExpired as error:
        raise PhotoError('Превышено время обработки видео', 415) from error


def metadata(source, extension):
    result = run([*input_args(source), '-map', '0:v:0', '-frames:v', '1', '-an', '-f', 'null', '-'])
    text = result.stderr.decode('utf-8', 'replace')
    line = next((line for line in text.splitlines() if 'Video:' in line), '')
    match = re.search(r'[, ](\d{1,6})x(\d{1,6})(?:[, \[])', line)
    if not match: raise PhotoError('В файле нет поддерживаемой видеодорожки', 415)
    width, height = map(int, match.groups())
    if not width or not height or width * height > 100000000: raise PhotoError('Слишком большое разрешение видео', 415)
    rotation = re.search(r'rotation of (-?[\d.]+) degrees', text)
    if rotation and abs(round(float(rotation[1]))) % 180 == 90: width, height = height, width
    duration = re.search(r'Duration: (\d+):(\d+):([\d.]+)', text)
    seconds = int(duration[1])*3600+int(duration[2])*60+float(duration[3]) if duration else 0
    return dict(width=width, height=height, mime=VIDEO_MIMES[extension], extension=extension,
                duration=seconds,
                taken=datetime.fromtimestamp(Path(source).stat().st_mtime).isoformat())


def scale(size):
    return f'scale=w=min({size}\\,iw):h=min({size}\\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1'


def poster(source, target, size):
    run(['-loglevel', 'error', *input_args(source), '-map', '0:v:0', '-frames:v', '1', '-an', '-vf', scale(size),
         '-threads', '2', '-f', 'image2', '-vcodec', 'mjpeg', '-y', str(target)])
    if not Path(target).is_file() or not Path(target).stat().st_size: raise PhotoError('Не удалось подготовить кадр видео', 415)


def location(source, cache, photo_id, size, audio=False):
    stat = source.stat()
    key = hashlib.sha256(f'{photo_id}:{stat.st_mtime_ns}:{stat.st_size}:{size}:{"audio" if audio else "v1"}'.encode()).hexdigest()
    return cache / f'{photo_id}-{key}{".m4a" if audio else ".mp4"}'


def prune(store, budget, keep=None):
    files = []
    for album in store.albums():
        cache = checked(album['path'] / '.previews', store.root())
        if not cache.is_dir(): continue
        for path in [*cache.glob('*.mp4'),*cache.glob('*.m4a')]:
            plain(checked(path, store.root()), False)
            stat = path.stat(); files.append((stat.st_mtime, stat.st_size, path))
        # Вызывается под межпроцессной блокировкой преобразования. Незавершённые части считаются устаревшими.
        for path in cache.glob('*.video.part'):
            plain(checked(path, store.root()), False); path.unlink(missing_ok=True)
    total = sum(size for _, size, _ in files)
    for _, size, path in sorted(files):
        if total <= budget: break
        if path == keep: continue
        try:
            path.unlink(missing_ok=True); total -= size
        except PermissionError:
            continue  # Windows может ещё отдавать этот файл браузеру.
    return total


def prepare(store, source, target, size, audio=False):
    key = str(target)
    temporary = target.with_name(uuid.uuid4().hex + '.video.part')
    try:
        with _encoder:
            from common_config import json_file_lock
            with json_file_lock(store.root() / '.photolan-video'):
                config = store.config(); cap = config['video_cache_mb'] * 1024**2
                store.ensure_space(cap // 2)
                # Резервируем место в кеше под преобразование. Старые производные копии можно вытеснить.
                occupied = prune(store, cap // 2)
                reserve = min(cap // 2, cap - occupied)
                if reserve < 1024**2: raise PhotoError('Кэш видео занят. Повторите открытие позже', 503)
                plain(checked(source, store.root()), False)
                checked(target.parent, store.root()).mkdir(exist_ok=True)
                before = source.stat()
                if audio:
                    from photo_audio import probe, input_args as audio_input
                    expected_duration = probe(source)['duration']
                    args=[*audio_input(source),'-map','0:a:0','-vn','-sn','-dn','-c:a','aac','-b:a',str(size)+'k','-threads','2']
                else:
                    expected_duration = metadata(source, source.suffix.casefold())['duration']
                    args=[*input_args(source), '-map', '0:v:0', '-map', '0:a:0?', '-sn', '-dn',
                     '-vf', scale(size), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
                     '-pix_fmt', 'yuv420p', '-threads', '2', '-c:a', 'aac', '-b:a', '160k']
                run(['-loglevel', 'error',*args,
                     '-movflags', '+faststart', '-fs', str(reserve), '-f', 'mp4', '-y', str(temporary)],
                    timeout=config['video_prepare_timeout_seconds'])
                if not temporary.is_file() or temporary.stat().st_size >= reserve - 65536:
                    raise PhotoError('Для этого видео недостаточно кэша просмотра. Увеличьте video_cache_mb в конфиге', 413)
                output_duration = probe(temporary)['duration'] if audio else metadata(temporary, '.mp4')['duration']
                if expected_duration and output_duration + .5 < expected_duration:
                    raise PhotoError('Подготовлена неполная копия видео. Увеличьте video_cache_mb в конфиге', 413)
                now = source.stat()
                if (now.st_mtime_ns, now.st_size) != (before.st_mtime_ns, before.st_size):
                    raise PhotoError('Файл изменился во время подготовки. Повторите открытие', 409)
                os.replace(temporary, target)
                prune(store, cap, keep=target)
        with _lock: _jobs.pop(key, None)
    except Exception as error:
        message = str(error) if isinstance(error, PhotoError) else 'Не удалось подготовить медиафайл для браузера'
        with _lock: _jobs[key] = (time.monotonic(), message)
        log_event('photolan', 'PHOTO_AUDIO_PREPARE_ERROR' if audio else 'PHOTO_VIDEO_PREPARE_ERROR', type(error).__name__, 'LOCAL')
    finally:
        temporary.unlink(missing_ok=True)


def request_copy(store, source, cache, photo_id, size, audio=False):
    target = checked(location(source, cache, photo_id, size,audio), store.root())
    if target.is_file():
        plain(target, False)
        os.utime(target, None)
        return target
    with _lock:
        now = time.monotonic()
        for key, (started, error) in list(_jobs.items()):
            if error and now - started > 60: _jobs.pop(key, None)
        job = _jobs.get(str(target))
        if job and job[1]: raise PhotoError(job[1], 415)
        if not job:
            if len(_jobs) >= 16: raise PhotoError('Очередь подготовки видео заполнена. Повторите позже', 503)
            _jobs[str(target)] = (now, '')
            threading.Thread(target=prepare, args=(store, source, target, size,audio), daemon=True).start()
    raise PhotoError('Аудио подготавливается для браузера' if audio else 'Видео подготавливается для браузера', 202)
