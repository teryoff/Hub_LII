"""Медиафайлы обходятся только при первом или явном сканировании. Обложки лежат рядом с SQL-индексом."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from uuid import uuid4

VIDEO_EXTENSIONS = frozenset(('.mp4 .m4v .webm .ogv .ogg .mov .mkv .avi .wmv .flv .ts .m2ts .mts '
                            '.3gp .3g2 .mpeg .mpg .mpe .mp2 .m2v .vob .divx .xvid .asf').split())


def path_key(path):
    return os.path.normcase(str(path).replace('\\', '/')).replace('\\', '/')


def artifact_id(path, stat):
    value = f'{path}|{stat.st_size}|{stat.st_mtime_ns}'
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def make_video_preview(source, target, encoder, probe):
    duration = None
    options = dict(capture_output=True, timeout=25, check=False)
    if os.name == 'nt':
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    if probe:
        try:
            result = subprocess.run([probe, '-v', 'error', '-show_entries', 'format=duration',
                                     '-of', 'json', str(source)], **options)
            duration = float(json.loads(result.stdout)['format']['duration'])
            if duration <= 0:
                duration = None
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, TypeError):
            pass
    if not encoder:
        return duration
    temporary = target.with_name(uuid4().hex + '.jpg')
    try:
        seek = min(5, duration * .08) if duration else .1
        result = subprocess.run([encoder, '-hide_banner', '-nostdin', '-y', '-ss', str(seek),
            '-i', str(source), '-an', '-sn', '-frames:v', '1', '-threads', '1', '-vf',
            'scale=320:180:force_original_aspect_ratio=decrease,pad=320:180:(ow-iw)/2:(oh-ih)/2',
            '-q:v', '3', str(temporary)], **options)
        if duration is None:
            match = re.search(rb'Duration: (\d+):(\d+):(\d+(?:\.\d+)?)', result.stderr)
            if match:
                duration = float(match[1]) * 3600 + float(match[2]) * 60 + float(match[3])
        if result.returncode == 0 and temporary.is_file() and temporary.stat().st_size:
            os.replace(temporary, target)
    except (OSError, subprocess.SubprocessError):
        pass
    finally:
        temporary.unlink(missing_ok=True)
    return duration


def scan_catalog(store, roots, hidden, encoder, probe):
    old = {(row['kind'], row['key']): row for row in store.entries()}
    entries, seen, reused = [], set(), 0
    artifacts = store.directory / 'previews'
    artifacts.mkdir(parents=True, exist_ok=True)
    def excluded(path):
        return any(path == item or item in path.parents for item in hidden)
    for root in roots:
        root = Path(root)
        # При ошибке оставляем старый индекс. Результат неполного обхода не публикуем.
        stack = [(root, '')]
        while stack:
            directory, relative = stack.pop()
            with os.scandir(directory) as listing:
                children = sorted(list(listing), key=lambda entry: entry.name)
            for child in children:
                source = Path(child.path)
                if child.is_symlink() or excluded(source) or getattr(
                        child.stat(follow_symlinks=False), 'st_file_attributes', 0) & 0x400:
                    continue
                rel = f'{relative}/{child.name}'.lstrip('/')
                key, parent = path_key(rel), path_key(relative)
                if child.is_dir(follow_symlinks=False):
                    stack.append((source, rel))
                    identity = ('folder', key)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    preview = ''
                    icon = source / 'icon.png'
                    if icon.is_file() and not icon.is_symlink():
                        preview = artifact_id(icon, icon.stat()) + '.png'
                        target = artifacts / preview
                        if not target.exists():
                            temporary = target.with_name(uuid4().hex + '.tmp')
                            try:
                                shutil.copyfile(icon, temporary)
                                os.replace(temporary, target)
                            finally:
                                temporary.unlink(missing_ok=True)
                    entries.append(dict(kind='folder', key=key, parent=parent, name=child.name,
                                        source=str(source), size=0, modified_ns=0, duration=None, preview=preview, relative=rel))
                elif relative and child.is_file(follow_symlinks=False) and source.suffix.lower() in VIDEO_EXTENSIONS:
                    identity = ('video', key)
                    if identity in seen:
                        continue
                    seen.add(identity)
                    stat = child.stat(follow_symlinks=False)
                    preview = artifact_id(source, stat) + '.jpg'
                    target = artifacts / preview
                    previous = old.get(identity)
                    unchanged = previous and (previous['source'], previous['size'], previous['modified_ns']) == (
                        str(source), stat.st_size, stat.st_mtime_ns)
                    if unchanged and (target.exists() or not encoder):
                        duration = previous['duration']
                        reused += 1
                    else:
                        duration = make_video_preview(source, target, encoder, probe)
                    entries.append(dict(kind='video', key=key, parent=parent, name=child.name,
                        source=str(source), size=stat.st_size, modified_ns=stat.st_mtime_ns,
                        duration=duration, preview=preview if target.is_file() else '', relative=rel))
    return entries, reused
