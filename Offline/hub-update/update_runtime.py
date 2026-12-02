"""Проверка среды и управление только службой hub.service."""

import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import time
from http.client import HTTPConnection
from pathlib import Path

from update_state import STATE_NAME, UpdateError


PIN = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9][A-Za-z0-9.!+_-]*')
SYSTEMCTL = '/usr/bin/systemctl'


def command(args, *, timeout=60, output=False):
    try:
        return subprocess.run([str(x) for x in args], check=True, timeout=timeout, text=True,
                              stdout=subprocess.PIPE if output else subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).stdout
    except (OSError, subprocess.SubprocessError) as error:
        raise UpdateError('Не удалось выполнить ' + Path(args[0]).name) from error


def prepare_environment(root, stage, changed, sha, python, environment, notify):
    relative = 'Offline/imports.txt'
    manifest = stage / relative if relative in changed else root / relative
    pins = [line.split('#', 1)[0].strip() for line in manifest.read_text(encoding='utf-8-sig').splitlines()]
    if not any(pins) or any(line and not PIN.fullmatch(line) for line in pins):
        raise UpdateError('Манифест Python должен содержать только зависимости с точной версией')
    sys.path.insert(0, str(root / 'Offline'))
    try:
        from prepare_environment import probe
    finally:
        sys.path.pop(0)
    if probe(python, manifest)[0]:
        return environment
    notify('Проверяем изменённые зависимости в отдельном Python-окружении')
    target = root / STATE_NAME / 'environments' / sha
    if target.is_symlink() or target.parent.is_symlink():
        raise UpdateError('Окружение обновления должно быть локальным каталогом')
    candidate = target / 'bin/python'
    if candidate.is_file() and probe(candidate, manifest)[0]:
        return sha
    # Исходное .venv остаётся на месте. Установленные совместимые пакеты доступны сразу.
    command([sys.executable, '-B', '-m', 'venv', target], timeout=120)
    site_script = 'import sysconfig; print(sysconfig.get_path("purelib"))'
    old_site = Path(command([python, '-B', '-c', site_script], output=True).strip())
    new_site = Path(command([candidate, '-B', '-c', site_script], output=True).strip())
    shutil.copytree(old_site, new_site, dirs_exist_ok=True, symlinks=True)
    pip = [candidate, '-B', '-m', 'pip', '--isolated', 'install', '--disable-pip-version-check', '--no-input',
           '--only-binary=:all:', '--find-links', root / 'Offline/wheels', '-r', manifest]
    try:
        command([*pip, '--no-index'], timeout=300)
    except UpdateError:
        command([*pip, '--index-url', 'https://pypi.org/simple'], timeout=600)
    command([candidate, '-B', '-m', 'pip', '--isolated', 'check'])
    if not probe(candidate, manifest)[0]:
        raise UpdateError('Новые Python-зависимости не прошли проверку совместимости')
    return sha


def verify_offline(root, stage, changed):
    relative = 'Project/Home-lan/components/linux-x64.json'
    archive = root / relative.replace('.json', '.zip')
    if relative not in changed or not archive.is_file():
        return
    matcher = runpy.run_path(str(root / 'Project/Home-lan/deployment/bundle_identity.py'))['matches']
    if not matcher(archive, json.loads((stage / relative).read_bytes())):
        raise UpdateError('Новый манифест несовместим с сохранённым комплектом Zigbee')


class HubService:
    def __init__(self, port):
        self.port = port

    def stop(self):
        command(['/usr/bin/sudo', '-n', SYSTEMCTL, 'stop', 'hub.service'], timeout=120)

    def start(self):
        command(['/usr/bin/sudo', '-n', SYSTEMCTL, 'start', 'hub.service'], timeout=120)

    def wait(self, marker, token):
        deadline = time.monotonic() + 70
        stable_pid = None
        stable_since = 0
        while time.monotonic() < deadline:
            connection = HTTPConnection('127.0.0.1', self.port, timeout=2)
            try:
                connection.request('GET', '/api/update/health', headers={'X-Hub-Update-Probe': token})
                response = connection.getresponse()
                if response.status == 200:
                    result = json.loads(response.read(512))
                    pid = int(command([SYSTEMCTL, 'show', '-p', 'MainPID', '--value', 'hub.service'], output=True))
                    if pid > 0 and result == {'version': marker, 'pid': pid}:
                        if stable_pid != pid:
                            stable_pid, stable_since = pid, time.monotonic()
                        if time.monotonic() - stable_since >= 3:
                            return
                    else:
                        stable_pid = None
                else:
                    stable_pid = None
            except (OSError, ValueError, UpdateError):
                stable_pid = None
            finally:
                connection.close()
            time.sleep(0.5)
        raise UpdateError('Hub не подтвердил запуск нужной версии')
