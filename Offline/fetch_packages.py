"""Восстанавливаем офлайн-пакеты закреплённых версий из исходных источников."""

from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
from pathlib import Path
import platform
import re
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


WINDOWS_AGENT = Path('Offline/infolan/агент для компов/Offline')
UBUNTU = 'https://archive.ubuntu.com/ubuntu/pool/main'
RUNTIME_FILES = (
    ('Offline/infolan/smartmontools_7.4-2build1_amd64.deb',
     UBUNTU + '/s/smartmontools/smartmontools_7.4-2build1_amd64.deb',
     '8859c62e6346dcf0a1db77a3647f75bb7e009fd28750f5fe0f4f5a95e5078f90'),
    ('Offline/chatlan/libgomp1_14.2.0-4ubuntu2~24.04.1_amd64.deb',
     UBUNTU + '/g/gcc-14/libgomp1_14.2.0-4ubuntu2~24.04.1_amd64.deb',
     'e8a95ec58125b4933597f30ff56c2ae10edf90f287262e366d4b6edea3019144'),
    ('Offline/chatlan/llama-b12532-bin-ubuntu-x64.tar.gz',
     'https://github.com/ggml-org/llama.cpp/releases/download/b12532/llama-b12532-bin-ubuntu-x64.tar.gz',
     '887205c688f0f1a8829d2b74be1a1c20978c2afe45201a2659a7bea213220d15'),
)
MAX_DOWNLOAD = 128 * 1024**2


def open_https(url):
    response = urlopen(Request(url, headers={'User-Agent': 'HUB-LII-offline-packages'}), timeout=12)
    if urlsplit(response.geturl()).scheme != 'https':
        response.close()
        raise ValueError('Источник перенаправил загрузку на HTTP')
    return response


def download(target, url, expected):
    target.parent.mkdir(parents=True, exist_ok=True)
    digest = sha256()
    size = 0
    with TemporaryDirectory(prefix='.download-', dir=target.parent) as stage:
        temporary = Path(stage) / target.name
        with open_https(url) as source, temporary.open('xb') as output:
            while block := source.read(1024 * 1024):
                size += len(block)
                if size > MAX_DOWNLOAD:
                    raise ValueError('Превышен размер пакета')
                digest.update(block)
                output.write(block)
        if digest.hexdigest() != expected:
            raise ValueError('SHA-256 не совпала')
        temporary.replace(target)


def wheel_url(name, digest):
    package, version, _ = name.split('-', 2)
    with open_https(f'https://pypi.org/pypi/{package}/{version}/json') as response:
        metadata = json.loads(response.read(4 * 1024**2 + 1))
    for entry in metadata['urls']:
        if entry['filename'] == name and entry['digests']['sha256'] == digest:
            source = urlsplit(entry['url'])
            if source.scheme == 'https' and source.netloc == 'files.pythonhosted.org':
                return entry['url']
    raise ValueError('На PyPI нет закреплённого файла с нужной SHA-256')


def restore_wheels(offline, manifest):
    missing = []
    for line in (offline / manifest).read_text(encoding='ascii').splitlines():
        digest, name = line.split()
        if not re.fullmatch(r'[a-z0-9_]+-[a-zA-Z0-9_.!+]+-[a-zA-Z0-9_.-]+\.whl', name.removeprefix('wheels/')) or not name.startswith('wheels/'):
            raise ValueError(f'Некорректное имя wheel в {manifest}')
        target = offline / name
        if not target.is_file():
            missing.append((target, digest))
    if not missing:
        return []

    def restore(item):
        target, digest = item
        try:
            download(target, wheel_url(target.name, digest), digest)
        except (OSError, ValueError, KeyError) as error:
            return f'{target.name}: {error}'
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        return [error for error in pool.map(restore, missing) if error]


def restore_zigbee(root):
    home = root / 'Project/Home-lan'
    components = home / 'components'
    target = components / 'linux-x64.zip'
    if target.is_file():
        return
    with TemporaryDirectory(prefix='.download-zigbee-', dir=components) as stage:
        stage = Path(stage)
        archive = stage / target.name
        subprocess.run([sys.executable, '-B', str(home / 'deployment/prepare_linux_bundle.py'),
                        '--cache', str(stage / 'oci'), '--output', str(archive)],
                       check=True, timeout=600)
        original = json.loads((components / 'linux-x64.json').read_text(encoding='utf-8'))
        actual = json.loads(archive.with_suffix('.json').read_text(encoding='utf-8'))
        same_sources = all(actual.get(key) == original[key] for key in ('id', 'file', 'platform', 'architecture', 'files', 'sources'))
        archive_matches = runpy.run_path(str(home / 'deployment/bundle_identity.py'))['matches']
        if not same_sources or not archive_matches(archive, original):
            raise ValueError('Сборка не совпадает с закреплённым комплектом Zigbee')
        for data in stage.glob('icudt*.dat'):
            if not (components / data.name).is_file():
                data.replace(components / data.name)
        archive.replace(target)


def prepare_wheels(root):
    if platform.machine().lower() not in {'x86_64', 'amd64'}:
        return
    report_wheels(root / 'Offline', 'SHA256SUMS-linux-x86_64.txt')


def report_wheels(directory, manifest):
    try:
        errors = restore_wheels(directory, manifest)
    except (OSError, ValueError) as error:
        errors = [str(error)]
    if errors:
        print(f'Hub: не удалось получить {len(errors)} элементов из {manifest}. {errors[0]}',
              file=sys.stderr, flush=True)


def prepare_optional_packages(root):
    report_wheels(root / WINDOWS_AGENT, 'SHA256SUMS-win-amd64.txt')
    if platform.machine().lower() not in {'x86_64', 'amd64'}:
        return
    for relative, url, digest in RUNTIME_FILES:
        target = root / relative
        try:
            if not target.is_file():
                download(target, url, digest)
        except (OSError, ValueError) as error:
            print(f'Hub: не удалось получить {target.name}. {error}', file=sys.stderr, flush=True)
    try:
        restore_zigbee(root)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'Hub: не удалось подготовить компоненты Zigbee. {error}', file=sys.stderr, flush=True)
