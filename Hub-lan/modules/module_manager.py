"""Регистрация, окружение и переключение независимых версий модулей."""
import json
import os
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from uuid import uuid4

from flask import abort, g, jsonify, request
import psutil

from common_config import CONFIG_DIR, SITES_DEFAULT, find_site, load_json, load_named_config, load_sites, update_json, update_sites_data
from modules.module_package import (
    MANIFEST, ModuleError, RELEASE_ID, Repository, UpdateError, checked_id, fetch_package,
    github_url, local_path, prepared_tree, read_source, relative_parts, version, version_number,
)
from modules.module_transactions import ModuleTransactions, sync_folder, sync_release
from modules.start_guard import lifecycle_lock
from service_addresses import SERVICE_IDS
from user_storage import UserConfigUnavailable, require_active_user, user_storage_lock


AUTO_PORTS = range(10000, 65536)
FORBIDDEN_PORTS = frozenset({666, 6666, *range(7770, 7780), *range(8880, 8890), *range(9990, 10000)})


def module_root(root, site_id, *, config=False):
    return local_path(root, 'Modules_config' if config else 'Modules', checked_id(site_id))


def release_root(root, site_id, release):
    if not isinstance(release, str) or not RELEASE_ID.fullmatch(release):
        raise ModuleError('Некорректный идентификатор установленной сборки')
    return local_path(module_root(root, site_id), 'releases', release)


def python_path(environment):
    return environment / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def module_files_available(root, site):
    try:
        info = site['hub_module']
        release = release_root(root, site['id'], info['release'])
        project = local_path(release, *relative_parts(info['project'], root_allowed=True))
        return (local_path(project, *relative_parts(info['entry'])).is_file()
                and python_path(local_path(project, *relative_parts(info['venv']))).is_file())
    except (ModuleError, KeyError, TypeError, OSError):
        return False


def previous_preference(root, site):
    if site is None:
        return None
    info = site['hub_module']
    if 'requested_port' in info:
        return info['requested_port']
    path = local_path(release_root(root, site['id'], info['release']), MANIFEST)
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))['site']['port']
    except (OSError, ValueError, KeyError, TypeError):
        return site.get('port')


def python_environment():
    env = os.environ.copy()
    for name in ('VIRTUAL_ENV', 'PYTHONHOME', 'PYTHONPATH', '__PYVENV_LAUNCHER__', 'FURRY_FEMBOY_CONFIG_DIR',
                 'HUB_LII_MODULE_GATEWAY_KEY', 'HUB_LII_MODULE_CONFIG_DIR', 'HUB_LII_MODULE_PORT',
                 'HUB_LII_MODULE_PUBLIC_PORT', 'HUB_LII_MODULE_HOST'):
        env.pop(name, None)
    return env


def module_launch_options(root, site_id, target):
    site = find_site(site_id) if site_id else None
    info = site.get('hub_module') if site else None
    if not info:
        if target.is_relative_to(root / 'Modules'):
            raise ModuleError('Модуль не зарегистрирован в Hub')
        return None
    release = release_root(root, site_id, info['release'])
    project = local_path(release, *relative_parts(info['project'], root_allowed=True))
    entry = local_path(project, *relative_parts(info['entry']))
    if target != (entry if site.get('port') is None else project) or not entry.is_file():
        raise ModuleError('Путь запуска модуля изменился')
    interpreter = python_path(local_path(project, *relative_parts(info['venv'])))
    if not interpreter.is_file():
        raise ModuleError('Виртуальное окружение модуля отсутствует')
    config = prepare_config(root, site_id, info.get('config', {}))
    env = python_environment()
    env['HUB_LII_MODULE_CONFIG_DIR'] = str(config)
    env['HUB_LII_MODULE_PORT'] = str(info.get('backend_port') or site.get('port') or '')
    env['HUB_LII_MODULE_PUBLIC_PORT'] = str(site.get('port') or '')
    if info.get('hub_auth'):
        from modules.module_gateway import module_gateway_key
        env['HUB_LII_MODULE_GATEWAY_KEY'] = module_gateway_key(site_id)
        env['HUB_LII_MODULE_HOST'] = '127.0.0.1'
    env['VIRTUAL_ENV'] = str(interpreter.parent.parent)
    env['PATH'] = str(interpreter.parent) + os.pathsep + env.get('PATH', '')
    return project, [str(interpreter), '-B', str(entry), *info['arguments']], env


def run_setup(command, project, timeout, failure, observe=None):
    with subprocess.Popen(command, cwd=project, env=python_environment(), stdin=subprocess.DEVNULL,
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          start_new_session=os.name != 'nt') as process:
        try:
            if observe:
                try:
                    observe(process.pid, psutil.Process(process.pid).create_time())
                except psutil.NoSuchProcess:
                    pass
            if process.wait(timeout=timeout):
                raise ModuleError(failure)
        except subprocess.TimeoutExpired as error:
            if os.name == 'nt':
                for child in psutil.Process(process.pid).children(recursive=True):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                process.kill()
            else:
                os.killpg(process.pid, signal.SIGKILL)
            raise ModuleError(failure + ' (истекло время ожидания)') from error


def prepare_environment(release, manifest, observe=None):
    project = local_path(release, *relative_parts(manifest['project'], root_allowed=True))
    environment = local_path(project, *relative_parts(manifest['venv']))
    run_setup([sys.executable, '-m', 'venv', str(environment)], project, 120,
              'Не удалось создать виртуальное окружение модуля', observe)
    requirement = manifest['requirements']
    if requirement:
        path = local_path(project, *relative_parts(requirement))
        run_setup([str(python_path(environment)), '-m', 'pip', '--isolated', '--disable-pip-version-check',
                   '--no-input', 'install', '-r', str(path)], project, 600, 'Не удалось установить зависимости модуля', observe)


def stop_interrupted_setup(setup):
    if not setup:
        return
    pid, started = setup
    try:
        process = psutil.Process(pid)
        if process.create_time() != started or process.status() == psutil.STATUS_ZOMBIE:
            return
        if os.name != 'nt' and os.getpgid(pid) == pid:
            os.killpg(pid, signal.SIGKILL)
        else:
            for child in process.children(recursive=True):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            process.kill()
        process.wait(timeout=5)
    except (psutil.NoSuchProcess, ProcessLookupError):
        return


def merge_defaults(target, defaults):
    update_json(target, lambda data: merge_defaults_into(data, defaults), {})


def merge_defaults_into(data, defaults):
    for key, value in defaults.items():
        if key not in data:
            data[key] = value
        elif isinstance(data[key], dict) and isinstance(value, dict):
            merge_defaults_into(data[key], value)


def prepare_config(root, site_id, settings):
    directory = module_root(root, site_id, config=True)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    merge_defaults(local_path(directory, 'config.json'), settings.get('shared_defaults', {}))
    if settings.get('catalog'):
        local_path(directory, 'catalog').mkdir(mode=0o700, exist_ok=True)
    account_defaults = settings.get('account_defaults', {})
    if account_defaults:
        accounts = load_named_config('hub_accounts').get('users', {})
        for user_id in accounts:
            if user_id != 'admin' and not RELEASE_ID.fullmatch(user_id):
                continue
            with user_storage_lock(user_id):
                try:
                    require_active_user(user_id)
                except UserConfigUnavailable:
                    continue
                user = local_path(directory, 'users', user_id)
                user.mkdir(mode=0o700, parents=True, exist_ok=True)
                merge_defaults(local_path(user, 'config.json'), account_defaults)
    return directory


def port_in_use(protocol, port):
    kind = socket.SOCK_STREAM if protocol == 'tcp' else socket.SOCK_DGRAM
    families = [(socket.AF_INET, '0.0.0.0')]
    if socket.has_ipv6:
        families.append((socket.AF_INET6, '::'))
    for family, address in families:
        try:
            with socket.socket(family, kind) as connection:
                if family == socket.AF_INET6:
                    connection.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 1)
                if os.name == 'nt':
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                elif kind == socket.SOCK_STREAM:
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                connection.bind((address, port))
        except OSError as error:
            import errno
            if family == socket.AF_INET6 and error.errno in {errno.EAFNOSUPPORT, errno.EADDRNOTAVAIL, 10047, 10049}:
                continue
            return True
    return False


def resolve_registration(manifest, sites, existing=None, *, previous_port_request=None,
                         own_running=False, port_probe=port_in_use):
    site = manifest['site']
    reserved = {'hub', *SERVICE_IDS, *(current['id'] for current in SITES_DEFAULT['sites'])}
    if site['id'] in reserved or any(current['id'].casefold() == site['id'] and current is not existing for current in sites):
        raise ModuleError('ID модуля уже используется в HUB_LII')
    claimed = {
        load_named_config('settings')['hub']['port'],
        load_named_config('infolan')['server']['agent_port'],
    }
    for current in (*sites, *SITES_DEFAULT['sites']):
        if current is not existing:
            claimed.add(current.get('port'))
            claimed.update(port for _, port in current.get('hub_module', {}).get('ports', []))
    own = set()
    if existing is not None and own_running:
        own.update(tuple(port) for port in existing['hub_module']['ports'])
    if existing is not None and existing['hub_module'].get('backend_port'):
        from modules.module_web import has_gateway
        if has_gateway(existing['id'], existing['port']):
            own.add(('tcp', existing['port']))

    def available(port):
        return port not in FORBIDDEN_PORTS and port not in claimed and all(
            (protocol, port) in own or not port_probe(protocol, port) for protocol in ('tcp', 'udp')
        )

    extra = manifest['additional_ports']
    for port in sorted({port for _, port in extra}):
        if port in FORBIDDEN_PORTS:
            raise ModuleError(f'Дополнительный порт {port} запрещён для модулей')
        if not available(port):
            raise ModuleError(f'Дополнительный порт {port} занят')
        claimed.add(port)

    assigned = site['port']
    if assigned is None:
        return dict(manifest, ports=extra)
    current_port = existing.get('port') if existing else None
    if current_port and assigned in ('auto', previous_port_request) and available(current_port):
        assigned = current_port
    elif assigned == 'auto' or not available(assigned):
        if current_port and available(current_port):
            assigned = current_port
        else:
            assigned = next((port for port in AUTO_PORTS if available(port)), None)
        if assigned is None:
            raise ModuleError('Нет свободных портов в диапазоне 10000–65535')
    backend = None
    ports = [('tcp', assigned), *extra]
    if site.get('hub_auth'):
        claimed.add(assigned)
        current_backend = existing['hub_module'].get('backend_port') if existing else None
        if current_backend and available(current_backend):
            backend = current_backend
        else:
            backend = next((port for port in AUTO_PORTS if available(port)), None)
        if backend is None:
            raise ModuleError('Нет свободного внутреннего порта для шлюза модуля')
        ports.append(('tcp', backend))
    return dict(manifest, site=dict(site, port=assigned), ports=ports, backend_port=backend)


def make_site(root, release, manifest, sha, old, requested_port):
    site = {key: value for key, value in manifest['site'].items() if key not in ('entry', 'hub_auth')}
    site_id = site['id']
    active = release_root(root, site_id, release)
    project = active / manifest['project']
    if site['port'] is None:
        site.pop('port')
        site['path'] = (project / manifest['entry']).relative_to(root).as_posix()
    else:
        site['folder'] = '../' + project.relative_to(root).as_posix()
        site['entry'] = manifest['entry']
    site['hub_module'] = {key: manifest[key] for key in
                          ('version', 'source', 'project', 'entry', 'venv', 'arguments', 'ports', 'config')}
    site['hub_module'].update(sha=sha, release=release, hub_auth=manifest['site'].get('hub_auth', False),
                               requested_port=requested_port,
                              previous=old['hub_module']['release'] if old else None)
    if manifest.get('backend_port'):
        site['hub_module']['backend_port'] = manifest['backend_port']
    if old:
        for key in ('name', 'description', 'enabled', 'autostart'):
            if key in old:
                site[key] = old[key]
    return site


class ModuleManager:
    def __init__(self, root, *, running, has_process, stop, start, update_busy, repository=Repository, port_probe=port_in_use):
        self.root = Path(root).resolve()
        self.running, self.has_process, self.stop, self.start = running, has_process, stop, start
        self.update_busy, self.repository, self.port_probe = update_busy, repository, port_probe
        self.lock = threading.Lock()
        self.job = None
        self.candidate = None
        self.result = ''
        self.journal = CONFIG_DIR / 'hub_catalog' / 'module_operations.json'
        self.transactions = ModuleTransactions(self.root / 'Modules' / '.module-transactions.sqlite3')

    def log(self, message):
        def append(data):
            data['entries'] = [*data.get('entries', []), {'time': time.time(), 'text': message}][-100:]
        try:
            update_json(self.journal, append, {'entries': []})
        except (OSError, ValueError):
            pass

    def snapshot(self):
        expired = None
        with self.lock:
            if self.candidate and not self.job and time.monotonic() > self.candidate['expires']:
                expired, self.candidate = self.candidate, None
            candidate = self.candidate['public'] if self.candidate else None
            job, result = self.job, self.result
        if expired:
            expired['temp'].cleanup()
        modules = []
        for site in load_sites():
            if 'hub_module' not in site:
                continue
            if not module_files_available(self.root, site):
                continue
            info = site['hub_module']
            error = None
            try:
                source = read_source(module_root(self.root, site['id']))
            except ModuleError as exc:
                source, error = None, str(exc)
            modules.append(dict(id=site['id'], name=site['name'], description=site.get('description', ''),
                                port=site.get('port'), version=info['version'], repository=source,
                                error=error, running=self.running(site),
                                enabled=site.get('enabled', True)))
        log = load_json(self.journal, {'entries': []})['entries']
        return dict(modules=modules, candidate=candidate, busy=job is not None, job=job, result=result, entries=log)

    def queue(self, action, callback):
        with self.lock:
            if self.job or self.update_busy():
                raise ModuleError('Уже выполняется операция обновления')
            self.job, self.result = action, ''
            worker = threading.Thread(target=self._work, args=(callback,), name='hub-modules', daemon=True)
            try:
                worker.start()
            except Exception:
                self.job = None
                raise

    def _work(self, action):
        try:
            message = action()
        except (ModuleError, UpdateError) as error:
            message = str(error)
        except Exception as error:
            message = 'Ошибка операции с модулем (' + type(error).__name__ + ')'
        try:
            self.log(message)
        finally:
            with self.lock:
                self.result, self.job = message, None

    def discard_plan(self):
        with self.lock:
            candidate, self.candidate = self.candidate, None
        if candidate:
            candidate['temp'].cleanup()

    def installed(self, site_id):
        site = find_site(checked_id(site_id))
        if not site or 'hub_module' not in site:
            raise ModuleError('Модуль не установлен')
        return site

    def check(self, source, site_id=None):
        self.discard_plan()
        self.reconcile()
        old = self.installed(site_id) if site_id else None
        if old:
            source = read_source(module_root(self.root, site_id))
        storage = local_path(self.root, 'Modules')
        storage.mkdir(exist_ok=True)
        temporary = tempfile.TemporaryDirectory(dir=storage, prefix='.checking-')
        try:
            work = Path(temporary.name)
            content = work / 'source'
            content.mkdir()
            sha, manifest = fetch_package(self.repository(work / 'git'), source, content)
            current = old['hub_module'] if old else None
            current_version = None
            if old:
                current_release = release_root(self.root, site_id, current['release'])
                current_version = version(item.name for item in current_release.iterdir()
                                          if item.is_file() and not item.is_symlink())
                if current_version != current['version']:
                    raise ModuleError('Локальный маркер версии не совпадает с реестром Hub')
                if manifest['site']['id'] != site_id:
                    raise ModuleError('ID обновления отличается от установленного модуля')
                if version_number(manifest['version']) <= version_number(current_version):
                    return 'Установлена актуальная версия ' + current_version
            sites = load_sites()
            existing = next((site for site in sites if old and site['id'] == site_id), None)
            resolved = resolve_registration(manifest, sites, existing,
                                            previous_port_request=previous_preference(self.root, existing),
                                            own_running=bool(existing and self.has_process(existing)),
                                            port_probe=self.port_probe)
            if not old and module_root(self.root, manifest['site']['id']).exists():
                raise ModuleError('Каталог модуля уже существует')
            integrity = prepared_tree(content)
            public = dict(id=uuid4().hex, site_id=manifest['site']['id'], name=manifest['site']['name'],
                          repository=source, version=manifest['version'], current_version=current_version, sha=sha,
                          ports=resolved['ports'], requested_port=manifest['site']['port'],
                          assigned_port=resolved['site']['port'], backend_port=resolved.get('backend_port'),
                          previous_source=current['source'] if current and current['source'] != source else None)
            with self.lock:
                self.candidate = dict(public=public, temp=temporary, content=content, manifest=manifest,
                                      integrity=integrity, previous=current['release'] if current else None,
                                      expires=time.monotonic() + 1800)
            temporary = None
            return 'Проверен модуль ' + public['site_id'] + ' ' + public['version']
        finally:
            if temporary is not None:
                temporary.cleanup()

    def commit_plan(self, payload):
        with self.lock:
            candidate = self.candidate
        if not candidate or time.monotonic() > candidate['expires']:
            raise ModuleError('Проверка устарела. Проверьте репозиторий заново')
        public = candidate['public']
        if any(payload.get(key) != public[key] for key in ('id', 'repository', 'sha')):
            raise ModuleError('Подтверждённый репозиторий или коммит изменился')
        if public['previous_source'] and payload.get('source_changed') is not True:
            raise ModuleError('Подтвердите смену источника обновлений')
        self.queue('install', lambda: self.install(candidate))

    def replace_site(self, old, new):
        def change(data):
            sites = data['sites']
            if old:
                index = next((i for i, site in enumerate(sites) if site['id'] == old['id'] and
                              site.get('hub_module', {}).get('release') == old['hub_module']['release']), None)
                if index is None:
                    raise ModuleError('Запись модуля изменилась во время операции')
                if new:
                    sites[index] = new
                else:
                    sites.pop(index)
            else:
                sites.append(new)
        update_sites_data(change, project_root=self.root)

    def stop_and_wait(self, site):
        if not self.has_process(site):
            from modules.module_web import stop_gateway
            stop_gateway(site['id'])
            return
        self.stop(site)
        deadline = time.monotonic() + 6
        while self.has_process(site):
            if time.monotonic() >= deadline:
                raise ModuleError('Процесс модуля не остановился')
            time.sleep(.15)

    def check_launch(self, site):
        if not self.start(site)[0]:
            raise ModuleError('Новая версия модуля не запустилась')
        deadline = time.monotonic() + 10
        healthy_since = None
        while time.monotonic() < deadline:
            if not self.has_process(site):
                break
            if self.running(site):
                healthy_since = healthy_since or time.monotonic()
                if time.monotonic() - healthy_since >= .5:
                    return
            else:
                healthy_since = None
            time.sleep(.15)
        raise ModuleError('Новая версия модуля не прошла проверку запуска')

    def finish_transaction(self, transaction):
        site_id = checked_id(transaction['site_id'])
        release = release_root(self.root, site_id, transaction['release'])
        old = transaction.get('old')
        if transaction['phase'] == 'committed':
            previous = old and old['hub_module'].get('previous')
            if previous:
                self.remove_tree(release_root(self.root, site_id, previous))
        else:
            if transaction['phase'] == 'preparing':
                stop_interrupted_setup(transaction.get('setup'))
            active = find_site(site_id)
            if active and active.get('hub_module', {}).get('release') == release.name:
                self.stop_and_wait(active)
                self.replace_site(active, old)
                sync_folder(CONFIG_DIR)
            self.remove_tree(module_root(self.root, site_id) if transaction['fresh'] else release)
            if old and transaction.get('was_running') and not self.has_process(old):
                if not self.start(old)[0]:
                    self.log('Прежняя версия возвращена в реестр, но запуск не удался: ' + site_id)
        checkout = transaction.get('checkout', '')
        if re.fullmatch(r'\.checking-[a-zA-Z0-9_]+', checkout):
            self.remove_tree(local_path(self.root, 'Modules', checkout))
        if release.parent.is_dir():
            sync_folder(release.parent)
        sync_folder(self.root / 'Modules')
        self.transactions.write(None)

    def reconcile(self):
        with lifecycle_lock:
            local_path(self.root, 'Modules', '.module-transactions.sqlite3')
            pending = self.transactions.read()
            if pending:
                self.finish_transaction(pending)
                action = 'завершено' if pending['phase'] == 'committed' else 'откачено'
                self.log(f'После прерывания {action} изменение модуля {pending["site_id"]}')
            missing = {site['id'] for site in load_sites() if 'hub_module' in site
                       and not module_files_available(self.root, site)}
            if missing:
                def forget(data):
                    data['sites'] = [site for site in data['sites'] if site['id'] not in missing
                                     or 'hub_module' not in site or module_files_available(self.root, site)]
                update_sites_data(forget, project_root=self.root)
                sync_folder(CONFIG_DIR)
                self.log('Удалены записи модулей без локальной сборки: ' + ', '.join(sorted(missing)))

    def restore_gateways(self):
        from modules.module_web import start_gateway
        with lifecycle_lock:
            for site in load_sites():
                info = site.get('hub_module', {})
                if not site.get('enabled', True) or not info.get('hub_auth'):
                    continue
                try:
                    if not info.get('backend_port'):
                        self.migrate_gateway(site)
                    elif self.running(site):
                        start_gateway(site['id'], site['port'], info['backend_port'])
                except (ModuleError, RuntimeError, OSError) as error:
                    self.log(f'Шлюз {site["id"]}: {error}')

    def migrate_gateway(self, old):
        info = old['hub_module']
        extra = [tuple(item) for item in info['ports'] if tuple(item) != ('tcp', old['port'])]
        manifest = {'site': dict(old, hub_auth=True), 'additional_ports': extra}
        sites = load_sites()
        existing = next(site for site in sites if site['id'] == old['id'])
        was_running = self.has_process(old)
        resolved = resolve_registration(manifest, sites, existing, own_running=was_running, port_probe=self.port_probe)
        new = dict(old, port=resolved['site']['port'], hub_module=dict(
            info, ports=resolved['ports'], backend_port=resolved['backend_port']))
        self.stop_and_wait(old)
        self.replace_site(old, new)
        sync_folder(CONFIG_DIR)
        if was_running:
            try:
                self.check_launch(new)
            except Exception:
                self.stop_and_wait(new)
                self.replace_site(new, old)
                sync_folder(CONFIG_DIR)
                self.start(old)
                raise

    def install(self, candidate):
        manifest, public = candidate['manifest'], candidate['public']
        site_id, source = public['site_id'], public['repository']
        module_path = module_root(self.root, site_id)
        release = release_root(self.root, site_id, uuid4().hex)
        new_root = not candidate['previous']
        transaction = dict(phase='preparing', site_id=site_id, release=release.name, fresh=new_root,
                           checkout=candidate['content'].parent.name)
        journaled = False
        try:
            with lifecycle_lock:
                if self.transactions.read():
                    raise ModuleError('Предыдущая операция требует восстановления')
                if new_root and (module_path.exists() or find_site(site_id)):
                    raise ModuleError('Модуль уже зарегистрирован или каталог существует')
                if not new_root and read_source(module_path) != source:
                    raise ModuleError('Источник обновления изменился после проверки')
                self.transactions.write(transaction)
                journaled = True
                if new_root:
                    module_path.mkdir()
                    (module_path / 'xyz').write_text(source + '\n', encoding='utf-8')
                release.parent.mkdir(exist_ok=True)
            candidate['content'].rename(release)
            if prepared_tree(release) != candidate['integrity']:
                raise ModuleError('Файлы подготовленной сборки изменились после проверки')
            def observe_setup(pid, started):
                transaction['setup'] = [pid, started]
                self.transactions.write(transaction)

            prepare_environment(release, manifest, observe_setup)
            sync_release(release)
            if os.name != 'nt':
                with (module_path / 'xyz').open('rb') as address:
                    os.fsync(address.fileno())
            with lifecycle_lock:
                if self.update_busy():
                    raise ModuleError('Выполняется обновление Hub. Повторите после завершения')
                sites = load_sites()
                old = next((site for site in sites if site['id'] == site_id and
                            site.get('hub_module', {}).get('release') == candidate['previous']), None) if not new_root else None
                if not new_root and (not old or read_source(module_path) != source):
                    raise ModuleError('Модуль или его источник изменился после проверки')
                was_running = bool(old and self.has_process(old))
                preference = previous_preference(self.root, old)
                resolved = resolve_registration(manifest, sites, old, previous_port_request=preference,
                                                own_running=was_running, port_probe=self.port_probe)
                prepare_config(self.root, site_id, manifest['config'])
                transaction = dict(transaction, phase='switching', old=old, was_running=was_running)
                self.transactions.write(transaction)
                if was_running:
                    self.stop_and_wait(old)
                    resolved = resolve_registration(manifest, sites, old, previous_port_request=preference,
                                                    port_probe=self.port_probe)
                site = make_site(self.root, release.name, resolved, public['sha'], old, manifest['site']['port'])
                self.replace_site(old, site)
                sync_folder(CONFIG_DIR)
                if was_running:
                    self.check_launch(site)
                transaction = dict(transaction, phase='committed')
                self.transactions.write(transaction)
                self.finish_transaction(transaction)
            message = ('Установлен модуль ' if new_root else 'Обновлён модуль ') + f'{site_id} {manifest["version"]}'
            return message + (f' · порт {site["port"]}' if 'port' in site else '')
        except Exception:
            if journaled:
                with lifecycle_lock:
                    pending = self.transactions.read()
                    if pending:
                        self.finish_transaction(pending)
            raise
        finally:
            if not journaled or self.transactions.read() is None:
                self.discard_plan()

    def remove_tree(self, path):
        # Удаляем только проверенный каталог установки или временную копию внутри проекта.
        if not any(path.is_relative_to(self.root / name) and path != self.root / name
                   for name in ('Modules', 'Modules_config')):
            raise ModuleError('Недопустимый путь удаления модуля')
        local_path(self.root, *path.relative_to(self.root).parts)
        if path.exists():
            target = path
            if os.name == 'nt':
                # После переименования прежней версии вложенные пути venv могут превысить MAX_PATH.
                name = str(path)
                target = Path('\\\\?\\UNC\\' + name[2:] if name.startswith('\\\\') else '\\\\?\\' + name)
                def retry_readonly(remove, entry, error):
                    info = os.lstat(entry)
                    if (not isinstance(error, PermissionError) or not stat.S_ISREG(info.st_mode)
                            or info.st_mode & stat.S_IWRITE):
                        raise error
                    os.chmod(entry, info.st_mode | stat.S_IWRITE)
                    remove(entry)
                shutil.rmtree(target, onexc=retry_readonly)
            else:
                shutil.rmtree(target)

    def remove(self, site_id, purge):
        self.discard_plan()
        module = module_root(self.root, site_id)
        config = module_root(self.root, site_id, config=True)
        stored = local_path(module.parent, '.removed-' + uuid4().hex)
        stored_config = local_path(config.parent, '.removed-' + uuid4().hex)
        with lifecycle_lock:
            if self.update_busy():
                raise ModuleError('Выполняется обновление Hub')
            site = self.installed(site_id)
            was_running = self.has_process(site)
            self.stop_and_wait(site)
            try:
                if module.exists():
                    module.rename(stored)
                if purge and config.exists():
                    config.rename(stored_config)
                self.replace_site(site, None)
            except Exception:
                if stored.exists():
                    stored.rename(module)
                if stored_config.exists():
                    stored_config.rename(config)
                if was_running:
                    self.start(site)
                raise
        self.remove_tree(stored)
        self.remove_tree(stored_config)
        return 'Модуль удалён: ' + site_id + (' (данные удалены)' if purge else ' (настройки сохранены)')


def install_module_routes(app, manager):
    def require_admin():
        if not g.account['is_admin']:
            abort(404)

    def payload():
        if not request.is_json or not request.content_length or request.content_length > 4096:
            raise ModuleError('Некорректные данные операции')
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ModuleError('Некорректные данные операции')
        return data

    @app.get('/api/modules')
    def api_modules():
        require_admin()
        return jsonify(**manager.snapshot(), csrf_token=app.extensions['hub_csrf_token']())

    @app.post('/api/modules/check')
    def api_modules_check():
        require_admin()
        try:
            data = payload()
            if 'site_id' in data:
                site_id = checked_id(data['site_id'])
                manager.installed(site_id)
                manager.queue('check', lambda: manager.check(None, site_id))
            else:
                url = github_url(data.get('repository'))
                manager.queue('check', lambda: manager.check(url))
        except ModuleError as error:
            return jsonify(error=str(error)), 409
        return jsonify(success=True), 202

    @app.post('/api/modules/install')
    def api_modules_install():
        require_admin()
        try:
            manager.commit_plan(payload())
        except ModuleError as error:
            return jsonify(error=str(error)), 409
        return jsonify(success=True), 202

    @app.post('/api/modules/remove')
    def api_modules_remove():
        require_admin()
        try:
            data = payload()
            site_id = checked_id(data.get('site_id'))
            purge = data.get('purge', False)
            if type(purge) is not bool:
                raise ModuleError('Некорректный режим удаления')
            manager.installed(site_id)
            manager.queue('remove', lambda: manager.remove(site_id, purge))
        except ModuleError as error:
            return jsonify(error=str(error)), 409
        return jsonify(success=True), 202
