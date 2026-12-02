"""Подготовка venv проекта в Linux на стандартной библиотеке до импорта Hub."""
import argparse
from contextlib import contextmanager
from pathlib import Path
import errno
import os
import subprocess
import sys
import time

from fetch_packages import prepare_optional_packages, prepare_wheels

ROOT = Path(__file__).resolve().parent.parent
IMPORTS = ('PIL', 'pillow_heif', 'pillow_jxl', 'rawpy', 'resvg_py', 'gimpformats', 'defusedxml', 'flask', 'werkzeug', 'psutil', 'numpy', 'cv2', 'mutagen', 'pdfplumber',
           'pypdf', 'requests', 'pynvml', 'imageio_ffmpeg', 'paho.mqtt.client', 'yaml', 'libzim',
           'cryptography.hazmat.primitives.kdf.argon2', 'paramiko', 'wsproto')


class PreparationError(Exception):
    pass


@contextmanager
def preparation_lock(path, timeout=600):
    import fcntl
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:stream.write(b'0');stream.flush()
        deadline = time.monotonic()+timeout
        announced = False
        while True:
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError as error:
                if error.errno not in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}:raise
                if time.monotonic() >= deadline:raise PreparationError('Другая подготовка окружения не завершилась за 10 минут')
                if not announced:print('Hub: ожидаем другую подготовку Python…', flush=True);announced=True
                time.sleep(.25)
        try:yield
        finally:
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def run_checked(args, label, runner=subprocess.run):
    try:
        result = runner(args, check=False)
    except OSError as error:
        raise PreparationError(f'{label}: {error.strerror or type(error).__name__}') from error
    if result.returncode:raise PreparationError(f'{label}: процесс завершился с кодом {result.returncode}; причина указана выше')


def probe(python, requirements, runner=subprocess.run):
    # При импорте проверяем нативные зависимости и установленные метаданные.
    code = '''import importlib, importlib.metadata, pathlib, re, sys
assert sys.prefix != sys.base_prefix, "Expected a virtual environment"
for line in pathlib.Path(sys.argv[1]).read_text(encoding="utf-8-sig").splitlines():
 line=line.split("#",1)[0].strip()
 if not line:continue
 package, version=line.split("==",1)
 actual=importlib.metadata.version(package)
 if actual != version:raise RuntimeError(package+": required "+version+", found "+actual)
for name in sys.argv[2:]:importlib.import_module(name)
'''
    try:
        result = runner([str(python), '-B', '-c', code, str(requirements), *IMPORTS],
                        check=False, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=60)
        return result.returncode == 0, result.stderr.strip()
    except OSError as error:
        return False, error.strerror or type(error).__name__
    except subprocess.TimeoutExpired:
        return False, 'Проверка импортов не завершилась за 60 секунд'


def install_packages(pip, requirements, wheels, runner, *, repair=False):
    flags=['--force-reinstall','--no-cache-dir'] if repair else []
    if wheels.is_dir() and any(wheels.glob('*.whl')):
        print('Hub: пробуем локальные wheels…', flush=True)
        result=runner([*pip,*flags,'--no-index','--find-links',str(wheels),'-r',str(requirements)],check=False)
        if result.returncode==0:
            return
    print('Hub: устанавливаем зависимости из pip index; нужен доступ к пакетам…',flush=True)
    label='Восстановление файлов зависимостей' if repair else 'Установка Python-зависимостей'
    run_checked([*pip,*flags,'-r',str(requirements)],label,runner)


def prepare(root=ROOT, *, runner=subprocess.run):
    if sys.platform != 'linux':
        raise PreparationError('Автоматическая установка пакетов HUB поддерживается только в Linux. Запуск: sh start.sh')
    root = Path(root).resolve()
    target = Path(os.environ.get('FURRY_FEMBOY_VENV', str(root/'.venv')))
    if not target.is_absolute():target = root/target
    target = target.absolute()
    python = target/'bin/python'
    requirements = root/'Offline/imports.txt'
    if not requirements.is_file():raise PreparationError('Нет Offline/imports.txt; скопируйте проект полностью')
    if sys.version_info < (3, 12):raise PreparationError('Для проекта нужен Python 3.12 или новее')
    with preparation_lock(target.parent/(target.name+'.prepare.lock')):
        prepare_wheels(root)
        if python.is_file():
            good, reason = probe(python, requirements, runner)
            if good:
                prepare_optional_packages(root)
                print('Hub: Python-окружение готово', flush=True);return python
            print('Hub: окружение требует восстановления. ' + reason, flush=True)
        else:print('Hub: создаём Python-окружение ' + str(target), flush=True)
        # Без рекурсивного удаления и установки пакетов в системный Python.
        try:
            run_checked([getattr(sys, '_base_executable', sys.executable), '-B', '-m', 'venv', str(target)], 'Создание venv', runner)
        except PreparationError as error:
            hint = ' На Ubuntu/Kali нужен пакет python3-venv (или python3.X-venv для выбранной версии Python).'
            raise PreparationError(str(error)+hint) from error
        run_checked([str(python), '-B', '-m', 'ensurepip', '--upgrade'], 'Подготовка pip', runner)
        pip = [str(python), '-B', '-m', 'pip', 'install', '--disable-pip-version-check', '--only-binary=:all:']
        wheels = root/'Offline/wheels'
        install_packages(pip,requirements,wheels,runner)
        good, reason = probe(python, requirements, runner)
        if not good:
            print('Hub: проверка импортов не прошла. ' + reason, flush=True)
            # Метаданные пакетов могут остаться, даже если файлы модулей или нативных библиотек повреждены.
            install_packages(pip,requirements,wheels,runner,repair=True)
            good, reason = probe(python, requirements, runner)
            if not good:raise PreparationError('Проверка Python-зависимостей после установки: ' + reason)
        prepare_optional_packages(root)
        print('Hub: Python-окружение подготовлено', flush=True)
        return python


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', nargs=argparse.REMAINDER, metavar='SCRIPT',
                        help='Run a Python script in the prepared environment')
    args = parser.parse_args()
    if args.run == []:
        parser.error('--run requires a Python script')
    try:
        python = prepare()
        if args.run:
            os.execv(python, [str(python), '-B', *args.run])
    except (PreparationError, OSError) as error:
        print('ОШИБКА ПОДГОТОВКИ HUB: ' + str(error), file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
