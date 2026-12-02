"""Сохраняем вложения UTF-8 в папке чата и формируем их представление для модели."""
from contextlib import contextmanager
import os
from pathlib import Path, PureWindowsPath
import re
from shutil import rmtree
from uuid import uuid4

MAX_FILES = 4
MAX_ATTACHMENT_BYTES = 24 * 1024
CHAT_KEY = re.compile('[0-9a-f]{32}')


def uploaded_files(files):
    if len(files) > MAX_FILES:
        raise ValueError('Можно прикрепить до четырёх текстовых файлов.')
    remaining = MAX_ATTACHMENT_BYTES
    attachments = []
    for file in files:
        name = file.filename or ''
        if (not name or name in {'.', '..'}
                or any(char in '<>:"/\\|?*' or not char.isprintable() for char in name)
                or len(name.encode('utf-8')) > 160 or name.endswith((' ', '.')) or PureWindowsPath(name).is_reserved()):
            raise ValueError('Имя текстового файла недопустимо.')
        data = file.stream.read(remaining + 1)
        remaining -= len(data)
        if remaining < 0:
            raise ValueError('Текстовые файлы должны занимать до 24 КБ суммарно.')
        try:
            content = data.decode('utf-8-sig')
        except UnicodeError as error:
            raise ValueError('Прикрепи текстовый файл в кодировке UTF-8.') from error
        if any(ord(c) < 32 and c not in '\r\n\t' for c in content):
            raise ValueError('Поддерживаются только текстовые файлы.')
        attachments.append((name, data, content))
    return attachments


def message_with_files(message, attachments):
    sections = [message] if message else []
    for name, _, text in attachments:
        width = max((len(run) + 1 for run in re.findall(r'`+', text)), default=3)
        fence = '`' * max(3, width)
        sections.append(f'Файл: {name}\n\n{fence}\n{text}\n{fence}')
    return '\n\n'.join(sections)


class ChatFiles:
    def __init__(self, root):
        self.root = root

    def folder(self, chat, title):
        if not CHAT_KEY.fullmatch(chat):
            raise ValueError('Некорректный идентификатор диалога')
        safe = ''.join(char if char.isalnum() or char in ' ._-' else '_' for char in title)
        label = safe.encode('utf-8')[:100].decode('utf-8', 'ignore').strip(' ._') or 'Диалог'
        folder = self.root / f'{label}--{chat}'
        if self.root.is_symlink() or folder.is_symlink() or folder.resolve() != folder:
            raise OSError('Invalid attachment directory')
        return folder

    def save(self, chat, title, attachments, created):
        if not attachments:
            return
        folder = self.folder(chat, title)
        folder.mkdir(parents=True, exist_ok=True)
        for name, data, _ in attachments:
            target = folder / name
            if target.exists() or target.is_symlink():
                file = Path(name)
                target = folder / f'{file.stem}-{uuid4().hex[:8]}{file.suffix}'
            with target.open('xb') as out:
                created.append(target)
                out.write(data)
                out.flush()
                os.fsync(out.fileno())

    @contextmanager
    def staged_delete(self, chat, title):
        folder = self.folder(chat, title)
        if not folder.exists():
            yield
            return
        staging = self.root / f'.delete-{chat}'
        if staging.exists() or staging.is_symlink():
            raise OSError('An attachment deletion is already pending')
        folder.rename(staging)
        try:
            yield
        except BaseException:
            staging.rename(folder)
            raise
        rmtree(staging)

    def recover_deletions(self, db):
        if not self.root.is_dir() or self.root.resolve() != self.root:
            return
        for staging in self.root.glob('.delete-*'):
            chat = staging.name.removeprefix('.delete-')
            if not CHAT_KEY.fullmatch(chat) or staging.is_symlink() or not staging.is_dir():
                continue
            row = db.execute('SELECT title FROM chats WHERE id=?', (chat,)).fetchone()
            if row is None:
                rmtree(staging)
            else:
                folder = self.folder(chat, row['title'])
                if not folder.exists():
                    staging.rename(folder)
