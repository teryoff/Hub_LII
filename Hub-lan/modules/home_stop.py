"""Остановка HomeLAN через общее состояние Common с проверенной очисткой дерева процессов.

Сетевого маршрута остановки нет. Право записи в локальный Config задаёт границу доступа.
Идентификатор запуска и время создания процесса защищают от повторного использования PID.
"""
from pathlib import Path
import time

import psutil
from common_config import load_named_config, update_named_config
from config_errors import ConfigReadError, JsonStructureError

HOME_PATH = Path(__file__).resolve().parents[2] / 'Project' / 'Home-lan'


def is_home_project(path):
    return Path(path).resolve() == HOME_PATH.resolve()


def home_roots(processes):
    """При поиске могут встретиться внешние инструменты с рабочей папкой HomeLAN.

    Владельцем считаем только штатную точку входа Python HomeLAN. Принадлежность дочернего
    процесса проверяем по дереву ОС. Одного порта или рабочей папки недостаточно.
    """
    roots = []
    for process in processes:
        try:
            args = process.cmdline()
            if not args or not Path(args[0]).name.lower().startswith(('python', 'pypy')):
                continue
            if '-c' in args or '-m' in args:
                continue
            for arg in args[1:]:
                if Path(arg).name.lower() == 'app.py':
                    script = Path(arg)
                    if not script.is_absolute():
                        script = Path(process.cwd()) / script
                    if script.resolve() == (HOME_PATH/'app.py').resolve():
                        roots.append(process)
                    break
        except (psutil.Error, OSError, ValueError):
            continue
    return roots


def alive(process):
    try:
        return process.is_running() and process.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


def capture_tree(processes):
    """Запоминаем дочерние процессы до завершения родителей и перепривязки процессов в ОС."""
    found = {}
    for process in processes:
        try:
            parent = process if isinstance(process, psutil.Process) else psutil.Process(process.pid)
            if not alive(parent):
                continue
            for item in [parent, *parent.children(recursive=True)]:
                found[(item.pid, item.create_time())] = item
        except psutil.NoSuchProcess:
            continue
    return list(found.values())


def request_stop(processes):
    try:
        record = load_named_config('homelan_runtime').get('lifecycle', {})
        owner = next((p for p in processes if p.pid == record.get('pid')
                      and p.create_time() == record.get('create_time') and alive(p)), None)
        if owner is None or record.get('state') == 'stopped':
            return False
        changed = False
        def change(data):
            nonlocal changed
            current = data.get('lifecycle', {})
            if all(current.get(key) == record.get(key) for key in ('boot_id', 'pid', 'create_time')):
                current['stop_requested'] = True
                changed = True
        update_named_config('homelan_runtime', change)
        return changed
    except (ConfigReadError, JsonStructureError, OSError, psutil.Error):
        return False


def stop_home(processes, *, grace_seconds=8, kill_seconds=3):
    owned = capture_tree(processes)
    if not owned:
        return False
    if request_stop(owned):
        deadline = time.monotonic() + grace_seconds
        while any(alive(p) for p in owned) and time.monotonic() < deadline:
            time.sleep(.05)
    # Пока родитель ещё работает, учитываем дочерние процессы, созданные во время остановки.
    owned = capture_tree([p for p in owned if alive(p)]) + owned
    unique = {(p.pid, p.create_time()):p for p in owned}
    for process in reversed(list(unique.values())):
        if alive(process):
            try:
                process.kill()
            except psutil.NoSuchProcess:
                pass
            except psutil.AccessDenied:
                return False
    _, remaining = psutil.wait_procs(list(unique.values()), timeout=kill_seconds)
    return not any(alive(p) for p in remaining)
