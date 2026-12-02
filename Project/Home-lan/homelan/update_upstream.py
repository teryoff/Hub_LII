"""Поиск стабильных выпусков поставщиков и сборка изолированного пакета HomeLAN."""
import json
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic
from urllib.request import Request, urlopen

from .models import HomeError

VERSION = r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}'
RELEASE = re.compile(r'linux-x64-z2m-([0-9_]+)-mosquitto-([0-9_]+)')
BUILDER = Path(__file__).resolve().parents[1] / 'deployment' / 'prepare_linux_bundle.py'


def versions(release):
    match = RELEASE.fullmatch(release)
    if not match:
        raise HomeError('Версию установленного пакета HomeLAN не удалось определить')
    result = tuple(value.replace('_', '.') for value in match.groups())
    if not all(re.fullmatch(VERSION, value) for value in result):
        raise HomeError('Версия установленного пакета HomeLAN не поддерживается')
    return result


def _read(url, accept):
    request = Request(url, headers={'Accept': accept, 'User-Agent': 'HomeLAN-component-updates'})
    with urlopen(request, timeout=8) as response:
        data = response.read(512 * 1024 + 1)
    if len(data) > 512 * 1024:
        raise ValueError('Upstream metadata too large')
    return data


def latest(installed):
    current = versions(installed)
    try:
        release = json.loads(_read('https://api.github.com/repos/Koenkk/zigbee2mqtt/releases/latest',
                                   'application/vnd.github+json'))
        zigbee = release['tag_name'].removeprefix('v')
        if release.get('draft') or release.get('prerelease') or not re.fullmatch(VERSION, zigbee):
            raise ValueError('Invalid stable Zigbee2MQTT version')
    except (OSError, ValueError, AttributeError, KeyError, TypeError) as error:
        raise HomeError('Не удалось проверить стабильный релиз Zigbee2MQTT на GitHub') from error
    try:
        page = _read('https://mosquitto.org/download/', 'text/html').decode('utf-8')
        broker = max(re.findall(r'href=["\'](?:https://mosquitto\.org)?/files/source/mosquitto-('
                                + VERSION + r')\.tar\.gz["\']', page), key=_version_key)
    except (OSError, ValueError) as error:
        raise HomeError('Не удалось проверить стабильный релиз Mosquitto') from error
    desired = tuple(max(before, newest, key=_version_key) for before, newest in zip(current, (zigbee, broker)))
    return 'linux-x64-z2m-' + desired[0].replace('.', '_') + '-mosquitto-' + desired[1].replace('.', '_')


def _version_key(value):
    return tuple(map(int, value.split('.')))


def build(directory, installed, target, checkpoint):
    zigbee, broker = versions(target)
    archive = directory / 'components.zip'
    deadline = monotonic() + 600
    command = [sys.executable, '-B', str(BUILDER), '--output', str(archive),
               '--cache', str(directory / 'layers'), '--current-release', installed,
               '--zigbee-version', zigbee, '--broker-version', broker]
    with subprocess.Popen(command, cwd=directory, stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
        try:
            while True:
                checkpoint()
                if monotonic() >= deadline:
                    raise HomeError('Не удалось подготовить компоненты за 10 минут')
                try:
                    status = process.wait(timeout=.25)
                except subprocess.TimeoutExpired:
                    continue
                if status:
                    raise HomeError('Не удалось скачать или собрать версии из официальных реестров')
                return archive
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()
