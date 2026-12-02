"""Файловые операции ограничены ShareLAN. Архивы для скачивания создаём вне хранилища."""
import os
import stat
import tempfile
import zipfile
from pathlib import Path
from flask import abort


def is_link(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def share_path(folder, name):
    if (not isinstance(name, str) or not name or name in {".", ".."}
            or Path(name).name != name or any(c in name for c in '/\\:\x00')
            or name.rstrip(". ") != name):
        abort(400)
    path = folder / name
    if is_link(path):
        abort(404)
    if path.resolve().parent != folder.resolve():
        abort(400)
    return path


def directory_archive(folder):
    archive_file = tempfile.TemporaryFile(mode="w+b")
    try:
        with zipfile.ZipFile(archive_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for current, directories, files in os.walk(folder, followlinks=False):
                current = Path(current)
                directories[:] = sorted(name for name in directories if not is_link(current / name))
                archive.write(current, current.relative_to(folder.parent))
                for name in sorted(files):
                    path = current / name
                    if not is_link(path):
                        archive.write(path, path.relative_to(folder.parent))
        archive_file.seek(0)
        return archive_file
    except BaseException:
        archive_file.close()
        raise
