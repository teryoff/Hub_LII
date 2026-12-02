"""Только каталоги, принадлежащие сервису. Настроенный корень целиком не обходим."""
from pathlib import Path
import re
import stat


class PhotoError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def plain(path, directory=None):
    path = Path(path)
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
        raise PhotoError('Ссылки в хранилище PhotoLAN запрещены', 409)
    if directory is True and not stat.S_ISDIR(info.st_mode):
        raise PhotoError('Папка PhotoLAN недоступна', 503)
    if directory is False and not stat.S_ISREG(info.st_mode):
        raise PhotoError('Файл PhotoLAN недоступен', 409)
    return path


def checked(path, root):
    path, root = Path(path), Path(root)
    if not path.is_relative_to(root):
        raise PhotoError('Недопустимый путь', 400)
    current = root
    plain(current, True)
    for part in path.relative_to(root).parts:
        current /= part
        if current.exists() or current.is_symlink():
            plain(current)
    if not path.resolve().is_relative_to(root.resolve()):
        raise PhotoError('Недопустимый путь', 400)
    return path


def storage_root(value):
    if not isinstance(value, str) or not value.strip():
        raise PhotoError('Укажите photo_folder в Config/config.json → photolan', 503)
    path = Path(value).expanduser()
    if not path.is_absolute():
        raise PhotoError('Путь PhotoLAN должен быть абсолютным и соответствовать системе сервера', 503)
    # Не создаём отсутствующий диск или точку монтирования и не переходим по ссылкам в родительских папках.
    for parent in reversed((path, *path.parents)):
        plain(parent, True)
    return path


def identity(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value) or value == 'all':
        raise PhotoError('Недопустимый пользователь', 400)
    return value


def name(value, *, album=False):
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 180:
        raise PhotoError('Укажите допустимое название')
    if (value in {'.', '..'} or value.startswith('.') or value.endswith(('.', ' '))
            or any(c in value for c in '/\\:\x00<>"|?*') or any(ord(c) < 32 for c in value)
            or value.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}):
        raise PhotoError('Недопустимое название')
    if value.casefold() in {'index.sqlite3','index.sqlite3-wal','index.sqlite3-shm','корзина','photolan.json'}:
        raise PhotoError('Это название используется PhotoLAN')
    if not album and value.rsplit('.',1)[0].casefold() == 'icon_oblo4ka':
        raise PhotoError('Обложку загружайте отдельной кнопкой альбома')
    return value


def unique_name(value, occupied):
    value=name(value)
    occupied={item.casefold() for item in occupied}
    def free(candidate):return candidate.casefold() not in occupied
    if free(value):return value
    suffix=Path(value).suffix;stem=value[:-len(suffix)] if suffix else value
    numbered=re.fullmatch(r'(.+)\((\d+)\)',stem)
    number=int(numbered[2])+1 if numbered else 1
    if numbered:stem=numbered[1]
    while True:
        marker=f'({number})';room=180-len(suffix)-len(marker)
        if room<1:raise PhotoError('Не удалось подобрать свободное имя файла',409)
        candidate=name(stem[:room]+marker+suffix)
        if free(candidate):return candidate
        number+=1


def container(root, owner, create=False):
    root = Path(root)
    owner = owner if owner == 'all' else identity(owner)
    path = checked(root / owner, root)
    marker = path / '.photolan-owned'
    expected = 'PHOTOLAN:1:' + owner
    if not path.exists():
        if not create:
            return None
        path.mkdir()
        marker.write_text(expected, encoding='utf-8')
    plain(path, True)
    if (not marker.is_file() or plain(marker, False).read_text(encoding='utf-8') != expected):
        raise PhotoError('Папка уже существует и не принадлежит PhotoLAN; её содержимое не изменено', 409)
    return path
