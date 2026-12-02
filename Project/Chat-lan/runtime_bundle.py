"""Подготовка и запуск упакованной версии для ЦП Linux без доступа к сети."""
from hashlib import file_digest
import os
from pathlib import Path
import platform
from shutil import which
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory

from common_config import PROJECT_ROOT, json_file_lock


BUNDLE_DIR = PROJECT_ROOT / 'Offline/chatlan'
RUNTIME_DIR = Path(__file__).resolve().parent / 'runtime/linux-x64'
BUILD = 'llama-b12532'
ARCHIVE_NAME = 'llama-b12532-bin-ubuntu-x64.tar.gz'
ARCHIVE_HASH = '887205c688f0f1a8829d2b74be1a1c20978c2afe45201a2659a7bea213220d15'
DEPENDENCY_NAME = 'libgomp1_14.2.0-4ubuntu2~24.04.1_amd64.deb'
DEPENDENCY_HASH = 'e8a95ec58125b4933597f30ff56c2ae10edf90f287262e366d4b6edea3019144'
LIB_DIRECTORY = 'dependencies/usr/lib/x86_64-linux-gnu'


class RuntimeUnavailable(RuntimeError):
    pass


def bundled_env(slot):
    return {**os.environ, 'LD_LIBRARY_PATH': os.pathsep.join(
        value for value in (str(slot / LIB_DIRECTORY), str(slot), os.getenv('LD_LIBRARY_PATH')) if value)}


def verified_asset(name, digest):
    path = BUNDLE_DIR / name
    if not path.is_file():
        raise RuntimeUnavailable(f'Файл офлайн-комплекта ChatLAN отсутствует: {name}')
    with path.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != digest:
            raise RuntimeUnavailable(f'Контрольная сумма офлайн-комплекта ChatLAN не совпала: {name}')
    return path


def prepare_bundled_runtime():
    if sys.platform != 'linux' or platform.machine().lower() not in {'x86_64', 'amd64'}:
        raise RuntimeUnavailable('Офлайн-сборка ChatLAN рассчитана на Linux x86_64. Укажи подходящий llama-server.')
    slot = RUNTIME_DIR / BUILD
    executable = slot / 'llama-server'
    if executable.is_file() and (slot / '.ready').is_file():
        return executable, bundled_env(slot)

    try:
        with json_file_lock(RUNTIME_DIR / 'install'):
            if executable.is_file() and (slot / '.ready').is_file():
                return executable, bundled_env(slot)
            if slot.exists():
                raise RuntimeUnavailable(f'Неполная папка движка ChatLAN: {slot}')
            archive = verified_asset(ARCHIVE_NAME, ARCHIVE_HASH)
            dependency = verified_asset(DEPENDENCY_NAME, DEPENDENCY_HASH)
            extractor = which('dpkg-deb')
            if extractor is None:
                raise RuntimeUnavailable('Для распаковки libgomp из Offline нужен dpkg-deb.')
            with TemporaryDirectory(prefix='.install-', dir=RUNTIME_DIR) as staging:
                with tarfile.open(archive, 'r:gz') as bundle:
                    bundle.extractall(staging, filter='data')
                candidate = Path(staging) / BUILD
                subprocess.run([extractor, '-x', str(dependency), str(candidate / 'dependencies')],
                               check=True, timeout=20, capture_output=True)
                subprocess.run([str(candidate / 'llama-server'), '--version'], env=bundled_env(candidate),
                               check=True, timeout=15, capture_output=True)
                (candidate / '.ready').write_text(ARCHIVE_HASH + '\n', encoding='ascii')
                candidate.rename(slot)
    except (OSError, tarfile.TarError, subprocess.SubprocessError) as error:
        raise RuntimeUnavailable('Не удалось распаковать или запустить офлайн-сборку llama-server. Проверь права и совместимость Linux.') from error
    return executable, bundled_env(slot)


def resolve_runtime(config):
    configured = config['llama_server']
    executable = which(configured)
    if executable:
        return Path(executable).resolve(), None
    if configured != 'llama-server':
        raise RuntimeUnavailable('Не найден llama-server. Проверь путь в конфиге ChatLAN.')
    if config['gpu_layers'] or config['devices'] or config['gpu_split']:
        raise RuntimeUnavailable('В Offline лежит CPU-сборка. Для GPU укажи путь к подходящему llama-server в конфиге.')
    return prepare_bundled_runtime()
