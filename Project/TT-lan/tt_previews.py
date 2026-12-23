"""Небольшие обложки для сетки понравившихся видео."""

from functools import lru_cache
from io import BytesIO
import os
from pathlib import Path
import subprocess
from threading import Lock

from PIL import Image, ImageOps


PREVIEW_SIZE = (360, 640)
IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif'}
preview_lock = Lock()


def image_preview(source):
    with Image.open(source) as image:
        fitted = ImageOps.fit(ImageOps.exif_transpose(image), PREVIEW_SIZE).convert('RGB')
        buffer = BytesIO()
        fitted.save(buffer, 'JPEG', quality=82)
        return buffer.getvalue()


def video_preview(source):
    import imageio_ffmpeg

    options = dict(capture_output=True, timeout=15, check=True)
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    width, height = PREVIEW_SIZE
    result = subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-nostdin',
        '-protocol_whitelist', 'file,pipe', '-format_whitelist', 'mov,matroska,webm',
        '-threads', '1', '-i', str(source),
        '-map', '0:v:0', '-an', '-sn', '-dn', '-frames:v', '1', '-filter_threads', '1',
        '-vf', f'scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}',
        '-threads', '1', '-q:v', '3', '-f', 'image2pipe', '-vcodec', 'mjpeg', 'pipe:1',
    ], **options)
    if not result.stdout:
        raise ValueError('Пустое превью')
    return result.stdout


@lru_cache(maxsize=150)
def cached_preview(source, signature):
    if source.suffix.lower() in IMAGE_EXTENSIONS:
        return image_preview(source)
    return video_preview(source)


def media_preview(source: Path):
    stat = source.stat()
    # Одна генерация за раз, повторные запросы используют готовые обложки в памяти.
    with preview_lock:
        return cached_preview(source, (stat.st_size, stat.st_mtime_ns))
