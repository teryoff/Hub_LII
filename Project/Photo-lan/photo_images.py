from datetime import datetime
from pathlib import Path
import json
import subprocess
import sys
from photo_paths import PhotoError
from photo_formats import EXTENSIONS, VIDEO_EXTENSIONS, AUDIO_EXTENSIONS


def decoded(path, extension, size, mode):
    try:
        result = subprocess.run([sys.executable, '-B', str(Path(__file__).with_name('photo_decode.py')),
                                 str(path), extension, str(size), mode], capture_output=True, timeout=90,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise PhotoError('Не удалось прочитать изображение: повреждённый файл или неподдерживаемая разновидность формата', 415)
        return result.stdout
    except subprocess.TimeoutExpired as error:
        raise PhotoError('Превышено время обработки изображения', 415) from error


def metadata(path, filename=None, preview_size=768):
    extension = Path(filename or path).suffix.casefold()
    if extension in AUDIO_EXTENSIONS:
        from photo_audio import inspect
        try:return inspect(path,extension,preview_size)
        except PhotoError:
            if extension not in VIDEO_EXTENSIONS:raise
            from photo_video import metadata as video_metadata
            return video_metadata(path,extension)
    if extension in VIDEO_EXTENSIONS:
        from photo_video import metadata as video_metadata
        return video_metadata(path, extension)
    if extension not in EXTENSIONS: raise PhotoError('Расширение файла не поддерживается', 415)
    info = json.loads(decoded(path, extension, preview_size, 'info'))
    try: info['taken'] = datetime.strptime(info['taken'], '%Y:%m:%d %H:%M:%S').isoformat()
    except (ValueError, TypeError): info['taken'] = datetime.fromtimestamp(Path(path).stat().st_mtime).isoformat()
    return info


def preview(source, target, size):
    if Path(source).suffix.casefold() in VIDEO_EXTENSIONS:
        from photo_video import poster
        poster(source, target, size)
    else:
        Path(target).write_bytes(decoded(source, Path(source).suffix.casefold(), size, 'jpeg'))
