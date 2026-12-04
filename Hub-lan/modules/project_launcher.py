import os
import sys
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import psutil
from modules.start_guard import serialize_lifecycle


running_processes = {}
started_projects = set()
BASE_DIR = Path(__file__).resolve().parent.parent.parent
sys.path.append(str(BASE_DIR / "Common"))
from common_config import HUB_RUNTIME_FILE as RUNTIME_FILE, HUB_RUNTIME_DEFAULT, load_json, update_json
from audit_logging import log_event
from process_entry import startup_script as _startup_script
process_scan_cache = {
    "time": 0,
    "items": []
}

PROCESS_SCAN_TTL = 2.0


@dataclass(frozen=True)
class ManagedProcess:
    process: subprocess.Popen
    service_id: str
    startup_file: str


def _console_message(*values):
    # У отделённого процесса Hub может остаться канал stdout уже закрытой консоли.
    try:
        print(*values, flush=True)
    except (OSError, ValueError):
        pass


def _project_key(project_path):

    return str(Path(project_path).resolve())


def _load_started_projects():
    return set(load_json(RUNTIME_FILE, HUB_RUNTIME_DEFAULT)['started_projects'])


def _remember_project(project, enabled):
    def change(data):
        current = set(data['started_projects'])
        if enabled:
            current.add(project)
        else:
            current.discard(project)
        data['started_projects'] = sorted(current)
    saved = update_json(RUNTIME_FILE, change, HUB_RUNTIME_DEFAULT)
    started_projects.clear()
    started_projects.update(saved['started_projects'])


started_projects.update(
    _load_started_projects()
)


def _normalize_path_text(path):
    return os.path.normcase(os.path.normpath(str(path)))


def _get_cached_process_items(force=False):

    now = time.monotonic()

    if (
        not force and
        now - process_scan_cache["time"] <
        PROCESS_SCAN_TTL
    ):

        return process_scan_cache["items"]

    items = []

    for process in psutil.process_iter():

        if process.pid == os.getpid():

            continue

        cwd_text = ""
        cmdline_text = ""

        try:

            cwd = process.cwd()

            if cwd:

                cwd_text = _normalize_path_text(
                    Path(cwd).resolve()
                )

        except Exception:

            pass

        try:

            cmdline_text = _normalize_path_text(
                " ".join(
                    process.cmdline()
                )
            )

        except Exception:

            pass

        if cwd_text or cmdline_text:

            items.append(
                (
                    process,
                    cwd_text,
                    cmdline_text
                )
            )

    process_scan_cache["time"] = now
    process_scan_cache["items"] = items

    return items


def _process_matches_project(item, project_dir):

    project_text = _normalize_path_text(
        project_dir
    )

    process, cwd_text, cmdline_text = item

    if (
        cwd_text == project_text or
        cwd_text.startswith(project_text + os.sep)
    ):

        return True

    return project_text in cmdline_text

def _process_matches_script(process, script_path):
    return _startup_script(process) == _normalize_path_text(script_path)


def _discovered_processes(project_path, force=False):

    project_dir = Path(project_path).resolve()
    processes = []

    for item in _get_cached_process_items(force):

        matches = (_process_matches_script(item[0], project_dir)
                   if project_dir.suffix.lower() == '.py'
                   else _process_matches_project(item, project_dir))
        if matches:

            processes.append(
                item[0]
            )

    return processes


def _reap_project(project_dir, *, report=True):
    alive = []
    for managed in running_processes.get(project_dir, []):
        code = managed.process.poll()
        if code is None:
            alive.append(managed)
        elif report:
            level = 'ERROR' if code else 'WARNING'
            log_event('hub', 'SERVICE_EXIT_UNEXPECTED',
                      f'service_id={managed.service_id} file={managed.startup_file} '
                      f'pid={managed.process.pid} exit_code={code} level={level}')
    if alive:
        running_processes[project_dir] = alive
    else:
        running_processes.pop(project_dir, None)
    return [managed.process for managed in alive]


@serialize_lifecycle
def reap_exited_projects():
    for project_dir in tuple(running_processes):
        _reap_project(project_dir)


def _live_processes(project_path, discover=True):
    managed_processes = _reap_project(_project_key(project_path))

    if not discover:

        return managed_processes

    # Храним объекты Popen, принадлежащие Hub, отдельно от результатов поиска psutil.
    # Результаты поиска нужны только для проверок состояния и остановки. Здесь их не кешируем.
    processes = list(managed_processes)

    discovered = _discovered_processes(project_path)

    known_pids = {
        process.pid
        for process in processes
    }

    for process in discovered:

        if process.pid not in known_pids:

            processes.append(
                process
            )

    return processes


@serialize_lifecycle
def is_project_running(
    project_path,
    discover=True,
    remembered=True
):

    project_dir = _project_key(
        project_path
    )

    live_processes = _live_processes(
        project_path,
        discover=discover
    )

    if live_processes:

        if project_dir not in started_projects:

            _remember_project(project_dir, True)

        return True

    return remembered and project_dir in started_projects


@serialize_lifecycle
def has_startup_process(project_path, startup_files):
    """Поиск запущенных скриптов Python без осиротевших дочерних процессов FFmpeg и MQTT."""
    if _live_processes(project_path, discover=False):
        return True
    target = Path(project_path).resolve()
    directory = target.parent if target.suffix.lower() == '.py' else target
    entries = [directory / name for name in startup_files]
    return any(_process_matches_script(item[0], entry)
               for item in _get_cached_process_items() for entry in entries)


def startup_process_times(targets):
    """Старейший запущенный скрипт из настроенных точек входа каждого сервиса, включая подхваченные процессы."""
    times = {}
    missing_entries = {}

    def record(site_id, process):
        try:
            if process.is_running() and process.status() != psutil.STATUS_ZOMBIE:
                created = process.create_time()
                times[site_id] = min(times.get(site_id, created), created)
        except psutil.Error:
            pass

    for site_id, (project_path, startup_files) in targets.items():
        target = Path(project_path).resolve()
        directory = target.parent if target.suffix.lower() == '.py' else target
        for managed in tuple(running_processes.get(str(target), ())):
            if managed.process.poll() is None:
                try:
                    record(site_id, psutil.Process(managed.process.pid))
                except psutil.Error:
                    continue
        if site_id not in times:
            for filename in startup_files:
                entry = _normalize_path_text((directory / filename).resolve())
                missing_entries.setdefault(entry, []).append(site_id)

    if missing_entries:
        for process, *_ in _get_cached_process_items():
            for site_id in missing_entries.get(_startup_script(process), ()):
                record(site_id, process)
    return times


def _launch_command(file_path, file_name):

    suffix = file_path.suffix.lower()

    if suffix != ".py":
        raise ValueError(f"Only Python startup files are supported: {file_name}")
    return [sys.executable, "-B", file_name]


def _kill_process_tree(process):

    try:
        if isinstance(
            process,
            subprocess.Popen
        ):

            parent = psutil.Process(process.pid)

        else:

            parent = process

        for child in parent.children(recursive=True):
            try:
                child.kill()
            except Exception:
                pass
        parent.kill()
        return True
    except Exception:
        try:

            process.kill()

            return True

        except Exception:

            return False


@serialize_lifecycle
def launch_project(
    project_path,
    startup_files,
    *,
    service_id=None
):
    gateway = False
    try:

        project_key = _project_key(project_path)
        target = Path(project_path).resolve()
        project_dir = target.parent if target.suffix.lower() == '.py' else target

        if _live_processes(target, discover=False):
            return False, "ALREADY RUNNING"

        if target.suffix.lower() == '.py' and startup_files != [target.name]:
            return False, "START FILE MUST MATCH SCRIPT PATH"

        env = os.environ.copy()

        env.pop("WERKZEUG_RUN_MAIN", None)
        env.pop("WERKZEUG_SERVER_FD", None)

        started = []
        processes = []

        # Проверяем весь список до запуска любого процесса.
        commands = []
        from modules.module_manager import module_launch_options
        module = module_launch_options(BASE_DIR, service_id, target)
        if module:
            project_dir, command, env = module
            commands.append((startup_files[0], command))
            if env.get('HUB_LII_MODULE_GATEWAY_KEY') and env['HUB_LII_MODULE_PORT'] != env['HUB_LII_MODULE_PUBLIC_PORT']:
                from modules.module_web import start_gateway
                start_gateway(service_id, int(env['HUB_LII_MODULE_PUBLIC_PORT']), int(env['HUB_LII_MODULE_PORT']))
                gateway = True
        for file_name in (() if module else startup_files):
            file_path = project_dir / file_name
            argument = str(target) if target.suffix.lower() == '.py' else file_name
            command = _launch_command(file_path, argument)
            if not file_path.is_file():
                return False, f"START FILE NOT FOUND: {file_name}"
            commands.append((file_name, command))

        for file_name, command in commands:
            _console_message(f"STARTING: {file_name}")

            stream_options = {
                "stdin": subprocess.DEVNULL,
                "stdout": subprocess.DEVNULL,
                "stderr": subprocess.DEVNULL,
            }

            platform_options = {}
            if os.name == "nt":
                platform_options["creationflags"] = subprocess.CREATE_NO_WINDOW
            else:
                platform_options["start_new_session"] = True

            process = subprocess.Popen(
                command,
                cwd=str(project_dir),
                env=env,
                **platform_options,
                **stream_options
            )

            processes.append(ManagedProcess(process, service_id or project_dir.name, Path(file_name).name))
            running_processes[project_key] = processes
            started.append(file_name)

        if not started:

            return False, "NO START FILES FOUND"

        _remember_project(project_key, True)

        return True, "STARTED: " + ", ".join(started)

    except Exception as error:
        if gateway:
            from modules.module_web import stop_gateway
            stop_gateway(service_id)
        _console_message("LAUNCH ERROR:", error)

        return False, str(error)


@serialize_lifecycle
def stop_project(project_path, port=None):

    from modules.home_stop import is_home_project, home_roots, stop_home
    if is_home_project(project_path):
        project_dir = _project_key(project_path)
        processes = _live_processes(project_path, discover=False)
        processes += home_roots(_discovered_processes(project_path, force=True))
        try:
            stopped = stop_home(processes)
        except (psutil.Error, OSError) as error:
            _console_message('HOME STOP ERROR:', error)
            stopped = False
        _reap_project(project_dir, report=False)
        if stopped or not processes:
            running_processes.pop(project_dir, None)
            _remember_project(project_dir, False)
        return stopped

    stopped = False

    project_dir = _project_key(project_path)
    handled_pids = set()

    _remember_project(project_dir, False)

    for process in _reap_project(project_dir):
        if _kill_process_tree(process):
            stopped = True
        handled_pids.add(process.pid)
    running_processes.pop(project_dir, None)

    for process in _discovered_processes(project_path, force=True):

        if process.pid in handled_pids:

            continue

        if _kill_process_tree(process):

            stopped = True

    if port is not None:

        if stop_port(port):
            stopped = True

    return stopped


def stop_port(port):

    stopped = False

    for conn in psutil.net_connections():

        if not conn.laddr:
            continue

        if conn.laddr.port != port:
            continue

        if not conn.pid:
            continue

        try:

            _console_message(f"KILLING PID {conn.pid} ON PORT {port}")

            stopped = _kill_process_tree(psutil.Process(conn.pid)) or stopped

        except Exception as error:

            _console_message("STOP ERROR:", error)

    return stopped
