"""Явная офлайн-установка HomeLAN без запуска сервисов и связи с координатором."""
import argparse
from contextlib import nullcontext
from copy import deepcopy
import ipaddress
import os
from pathlib import Path
import platform
import re
import secrets
import socket
import subprocess
import sys
from uuid import uuid4

BASE = Path(__file__).resolve().parents[1]
DEFAULT_COORDINATOR = '192.168.0.155'
sys.path[:0] = [str(BASE), str(BASE.parents[1] / 'Common')]
import psutil
import yaml
from common_config import CONFIG_DIR, HOMELAN_RUNTIME_FILE, json_file_lock, read_json_resource, load_named_config, save_json, update_named_config
from homelan import update_files as files, update_package as package
from homelan.process_environment import component_environment
from deployment.bundle_identity import matches


def require_linux():
    if sys.platform != 'linux' or platform.machine().lower() not in {'x86_64', 'amd64'}:
        raise ValueError('Этот комплект предназначен для Linux x86_64')


def stopped_home():
    if not HOMELAN_RUNTIME_FILE.exists():
        return
    record = load_named_config('homelan_runtime').get('lifecycle', {})
    if record.get('state') in {'running', 'stopping'}:
        try:
            process = psutil.Process(record['pid'])
            if process.create_time() == record.get('create_time'):
                raise ValueError('Сначала остановите HomeLAN через Hub')
        except (psutil.NoSuchProcess, KeyError):
            pass


def selected_config(config):
    return deepcopy({key: config[key] for key in ('supervisor', 'updates')} | {'zigbee': config['integrations']['zigbee']})


def pristine(config, credentials, *, preserve_credentials=False):
    if config['integrations']['zigbee']['enabled'] or config['integrations']['zigbee']['host'] or any(
            p['mode'] == 'managed' or p['executable'] for p in config['supervisor'].values()
    ) or config['updates']['root'] or (any(credentials.values()) and not preserve_credentials):
        raise ValueError('Уже есть настройки MQTT/компонентов. Автоматическая замена запрещена')
    if preserve_credentials and any(credentials.values()) and (
            not credentials['username'] or not credentials['password'] or
            any(c in credentials['username'] for c in ':\r\n') or any(c in credentials['password'] for c in '\r\n')):
        raise ValueError('Неполные или некорректные реквизиты MQTT; данные сохранены')


def native_run(command, *, cwd, env=None):
    try:
        result = subprocess.run(command, cwd=cwd, env=component_environment(executable=command[0]) if env is None else env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=45, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError('Не удалось выполнить Linux-компонент; проверьте x86_64, права и noexec') from error
    if result.returncode:
        raise ValueError('Проверка Linux-компонента не прошла; конфиг Home не переключён')
    return result.stdout.strip()


def runtime_command(slot, component, binary):
    directory = slot / 'package' / component
    return [str(directory / 'lib/ld-musl-x86_64.so.1'), '--library-path',
            str(directory / 'lib') + ':' + str(directory / 'usr/lib'), str(directory / binary)]


def verify_versions(slot, versions):
    zigbee, broker = versions
    app = read_json_resource(slot / 'package/zigbee/app/package.json')
    result = native_run(runtime_command(slot, 'broker', 'usr/sbin/mosquitto') + ['-h'], cwd=slot)
    if app.get('version') != zigbee or not re.search(r'^mosquitto version ' + re.escape(broker) + r'(?:\s|$)', result, re.M):
        files.failure('Версии скачанных компонентов не совпали с выбранным релизом')


def probe(slot):
    """Проверяем версии и загрузку модулей без создания контроллера и подключения к MQTT."""
    package.manifest(slot / 'package')
    node = runtime_command(slot, 'zigbee', 'usr/bin/node')
    version = native_run(node + ['--version'], cwd=slot)
    native_run(runtime_command(slot, 'broker', 'usr/sbin/mosquitto') + ['-h'], cwd=slot)
    script = (
        "for(const locale of ['en-US','ru-RU']){"
        "const value=new Intl.DateTimeFormat(locale,{dateStyle:'full',timeStyle:'long',timeZone:'Europe/Moscow'}).format(new Date(0));"
        "if(!value)throw new Error('ICU date formatting failed');}"
        "const {createRequire}=require('node:module'); const r=createRequire(process.argv[1]);"
        "const h=createRequire(r.resolve('zigbee-herdsman')); h('@serialport/bindings-cpp');"
        "import(require('node:url').pathToFileURL(process.argv[2]).href)"
        ".then(()=>console.log('MODULES OK')).catch(()=>process.exit(1));"
    )
    app = slot / 'package/zigbee/app'
    env = component_environment({'ZIGBEE2MQTT_DATA':str(slot / 'data/zigbee')},executable=node[0])
    native_run(node + ['-e', script, str(app / 'package.json'), str(app / 'dist/controller.js')], cwd=slot, env=env)
    return version


def prepare_data(slot, coordinator, port, password, *, username='homelan', base_topic='zigbee2mqtt', coordinator_port=6638):
    import pwd
    broker, zigbee = slot / 'data/broker', slot / 'data/zigbee'
    broker.mkdir(parents=True)
    zigbee.mkdir(parents=True)
    user = pwd.getpwuid(os.geteuid()).pw_name
    (broker / 'mosquitto.conf').write_text(
        f'user {user}\nlistener {port} 127.0.0.1\nallow_anonymous false\n'
        'password_file data/broker/passwords\npersistence true\npersistence_location data/broker/\n'
        'log_dest file data/broker/mosquitto.log\n', encoding='utf-8')
    # Хеш вычисляет штатная утилита пакета. Секрет не передаётся в аргументах процесса.
    password_file = broker / 'passwords'
    password_file.write_text(username + ':' + password + '\n', encoding='utf-8')
    native_run(runtime_command(slot, 'broker', 'usr/bin/mosquitto_passwd') + ['-U', str(password_file)], cwd=slot)
    if not password_file.read_text(encoding='utf-8').startswith(username + ':$7$'):
        raise ValueError('Mosquitto не преобразовал пароль в хеш')
    settings = dict(version=5, mqtt=dict(server=f'mqtt://127.0.0.1:{port}', base_topic=base_topic,
                    user=username, password=password),
                    serial=dict(port=f'tcp://{coordinator}:{coordinator_port}', adapter='ember', baudrate=115200, rtscts=False),
                    frontend=dict(enabled=False), homeassistant=dict(enabled=False),
                    advanced=dict(network_key=list(secrets.token_bytes(16)), pan_id=secrets.randbelow(0xFFFE) + 1,
                                  ext_pan_id=list(secrets.token_bytes(8)), log_output=['file'],
                                  log_directory='data/zigbee/log'), availability=dict(enabled=True))
    (zigbee / 'configuration.yaml').write_text(yaml.safe_dump(settings, sort_keys=False), encoding='utf-8')


def descriptor(directory):
    data = read_json_resource(directory / 'linux-x64.json')
    if not isinstance(data, dict):raise ValueError('Некорректный манифест комплекта HomeLAN')
    if data.get('platform') != 'linux' or data.get('architecture') != 'x86_64' or data.get('file') != 'linux-x64.zip':
        raise ValueError('Некорректный комплект HomeLAN')
    archive = files.local(directory / data['file'])
    if not matches(archive, data):
        raise ValueError('Повреждён архив HomeLAN: SHA-256 не совпала')
    return data, archive


def free_port(port):
    with socket.socket() as listener:
        try:
            listener.bind(('127.0.0.1', port))
        except OSError as error:
            raise ValueError('MQTT-порт уже занят; ничего не останавливалось') from error


def install(root, bundle_dir, coordinator, port, *, runtime_locked=False, preserve_credentials=False, coordinator_port=6638):
    """runtime_locked предназначен для внутренних вызовов. Вызывающий код уже держит блокировку владельца HomeLAN."""
    require_linux()
    address = ipaddress.IPv4Address(coordinator)
    if not address.is_private or address.is_loopback or address.is_unspecified or not 1024 <= port <= 65535 or type(coordinator_port) is not int or not 1 <= coordinator_port <= 65535:
        raise ValueError('Нужен локальный IPv4 координатора и MQTT-порт 1024–65535')
    root = files.local(root)
    if sys.platform == 'linux' and ':' in str(root):
        raise ValueError('Двоеточие в пути несовместимо с Linux library-path')
    root.mkdir(parents=True, exist_ok=True)
    files.root_path(root)
    stopped_home()
    owner = nullcontext() if runtime_locked else json_file_lock(CONFIG_DIR / 'homelan-runtime-owner')
    with owner, json_file_lock(CONFIG_DIR / 'homelan-upgrade-owner'):
        stopped_home()
        files.no_running_slots(root)
        meta, archive = descriptor(bundle_dir)
        config = load_named_config('homelan')
        credentials = load_named_config('homelan_secrets')['mqtt']
        marker = root / 'bootstrap.json'
        if marker.exists():
            from homelan.restored_slot import read_marker
            state = read_marker(root)
            if state['id'] != meta['id'] or state['coordinator'] != coordinator or state['port'] != port or state.get('coordinator_port',6638) != coordinator_port:
                raise ValueError('Существующая установка использует другие параметры; данные сохранены')
            slot = files.slot(root, state['slot'])
            if state.get('complete'):
                if config['updates']['root'] != str(root):
                    raise ValueError('Путь установки изменился; требуется отдельный перенос настроек')
                current = files.slot(root, config['updates']['active_slot'])
                version = probe(current)
                print('Уже подготовлено; настройки, пароли и данные сохранены. Node ' + version)
                return current
            if state.get('phase') == 'assembling':
                pristine(config, credentials, preserve_credentials=preserve_credentials)
                if selected_config(config) != state['previous']:
                    raise ValueError('Настройки изменились после прерванной подготовки')
                # После прерванной распаковки могли остаться неполные файлы. Сохраняем их и выбираем
                # новый слот. Эти данные ещё не использовались в HomeLAN.
                if slot.exists():
                    state['slot'] = 'initial-' + uuid4().hex
                    slot = files.slot(root, state['slot'])
                    save_json(marker, state)
        else:
            pristine(config, credentials, preserve_credentials=preserve_credentials)
            free_port(port)
            if (root / 'slots').exists():
                raise ValueError('Есть незавершённая папка slots без bootstrap; автоматическая перезапись запрещена')
            slot = files.slot(root, 'initial')
            state = dict(id=meta['id'], slot='initial', coordinator=coordinator, coordinator_port=coordinator_port, port=port,
                         complete=False, phase='assembling', previous=selected_config(config))
            save_json(marker, state)
        if state.get('phase') == 'assembling':
            free_port(port)
            package.unpack(archive, slot / 'package')
            package.manifest(slot / 'package')
            reuse = preserve_credentials and all(credentials.values())
            password = credentials['password'] if reuse else secrets.token_urlsafe(32)
            prepare_data(slot, coordinator, port, password,
                         username=credentials['username'] if reuse else 'homelan',
                         base_topic=config['integrations']['zigbee']['base_topic'], coordinator_port=coordinator_port)
            state['phase'] = 'prepared'
            save_json(marker, state)
        # Проверки не запускают брокер и не обращаются к Zigbee.
        free_port(port)
        version = probe(slot)
        local_settings = yaml.safe_load((slot / 'data/zigbee/configuration.yaml').read_text(encoding='utf-8'))
        wanted_secret = dict(username=local_settings['mqtt']['user'], password=local_settings['mqtt']['password'])
        wanted = deepcopy(state['previous'])
        wanted['supervisor'] = package.processes(slot)
        wanted['updates'].update(root=str(root), active_slot=state['slot'], enabled=False, automatic=False)
        wanted['zigbee'].update(enabled=True, host='127.0.0.1', port=port,
                               base_topic=local_settings['mqtt']['base_topic'], tls=False)

        def commit(doc):
            if selected_config(doc) not in (state['previous'], wanted):
                raise ValueError('Настройки Home изменились во время подготовки; перезапись запрещена')
            def secret_update(secret_doc):
                if secret_doc['mqtt'] not in ({'username': '', 'password': ''}, wanted_secret):
                    raise ValueError('MQTT-реквизиты уже изменены; перезапись запрещена')
                secret_doc['mqtt'] = wanted_secret
            update_named_config('homelan_secrets', secret_update)
            doc['supervisor'], doc['updates'] = wanted['supervisor'], wanted['updates']
            doc['integrations']['zigbee'] = wanted['zigbee']
            doc['installation']['requested'] = False
            doc['installation'].update(coordinator=coordinator, coordinator_port=coordinator_port)
        update_named_config('homelan', commit)
        state['complete'] = True
        save_json(marker, state)
        print('HomeLAN: компоненты подготовлены. Node ' + version + '.', flush=True)
        return slot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Check an installed bundle without starting services')
    parser.add_argument('--root', type=Path, default=BASE / 'runtime/linux-x64')
    parser.add_argument('--coordinator', default=DEFAULT_COORDINATOR)
    parser.add_argument('--coordinator-port', type=int, default=6638)
    parser.add_argument('--mqtt-port', type=int, default=1883)
    args = parser.parse_args()
    old_mask = os.umask(0o077)
    try:
        require_linux()
        if args.check:
            stopped_home()
            with json_file_lock(CONFIG_DIR / 'homelan-runtime-owner'):
                config = load_named_config('homelan')
                root = files.root_path(str(args.root.resolve()))
                if config['updates']['root'] != str(root):
                    raise ValueError('HomeLAN ещё не настроен на этот комплект')
                files.no_running_slots(root)
                print('COMPONENTS OK; Node ' + probe(files.slot(root, config['updates']['active_slot'])))
        else:
            install(args.root.resolve(), BASE / 'components', args.coordinator, args.mqtt_port,
                    coordinator_port=args.coordinator_port)
    except Exception as error:
        message = str(error) if isinstance(error, ValueError) else 'Ошибка подготовки файлов/конфига; исходные данные сохранены'
        print('ERROR: ' + message, file=sys.stderr)
        return 1
    finally:
        os.umask(old_mask)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
