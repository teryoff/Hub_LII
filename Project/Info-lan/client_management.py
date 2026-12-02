"""Действия над сохранёнными клиентами и адресатами WakeLAN с проверкой прав."""
from ipaddress import IPv4Address
import re
from flask import jsonify, request
from common_config import update_named_config


class DuplicateDevice(ValueError):
    pass


def install_client_management(app, clients, clients_lock, update_lock, pending_commands, history):
    @app.post('/api/devices')
    def api_add_device():
        request.max_content_length = 16384
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return jsonify(ok=False, error='Нужны название и MAC-адрес'), 400
        name, ip, mac = (payload.get(key, '') for key in ('name', 'ip', 'mac'))
        if not all(isinstance(value, str) for value in (name, ip, mac)):
            return jsonify(ok=False, error='Неверный формат полей'), 400
        name, ip = name.strip(), ip.strip()
        compact = mac.strip().replace(':', '').replace('-', '')
        if not name or len(name) > 120 or any(ord(c) < 32 or c in '/\\' for c in name):
            return jsonify(ok=False, error='Укажите название до 120 символов без / и \\'), 400
        if not re.fullmatch(r'[0-9a-fA-F]{12}', compact):
            return jsonify(ok=False, error='Укажите MAC-адрес вида AA:BB:CC:DD:EE:FF'), 400
        if ip:
            try:
                ip = str(IPv4Address(ip))
            except ValueError:
                return jsonify(ok=False, error='Укажите корректный IPv4-адрес'), 400
        mac = ':'.join(compact[i:i + 2].upper() for i in range(0, 12, 2))
        def add(config):
            devices = config['wakelan']['devices']
            if any(row['name'].casefold() == name.casefold() or
                   row.get('mac', '').replace(':', '').replace('-', '').casefold() == compact.casefold()
                   for row in devices):
                raise DuplicateDevice('Устройство с таким названием или MAC уже добавлено')
            devices.append({'name': name, 'ip': ip, 'mac': mac})
        try:
            update_named_config('infolan', add)
        except DuplicateDevice as error:
            return jsonify(ok=False, error=str(error)), 409
        return jsonify(ok=True), 201

    @app.delete('/api/devices/<name>')
    def api_delete_device(name):
        found = False
        def remove(config):
            nonlocal found
            devices = config['wakelan']['devices']
            remaining = [device for device in devices if device['name'] != name]
            found = len(remaining) != len(devices)
            config['wakelan']['devices'] = remaining
        update_named_config('infolan', remove)
        if not found:
            return jsonify(ok=False, error='Устройство не найдено'), 404
        return jsonify(ok=True)

    @app.delete('/api/clients/<hostname>')
    def api_delete_client(hostname):
        if hostname.casefold() == 'server':
            return jsonify(ok=False, error='Сервер удалить нельзя'), 400
        with update_lock:
            with clients_lock:
                found = hostname in clients
            def remove(config):
                nonlocal found
                found = config['clients'].pop(hostname, None) is not None or found
                if found:
                    config['agents'] = {key: row for key, row in config['agents'].items()
                        if row.get('hostname', '').casefold() != hostname.casefold()}
            update_named_config('infolan', remove)
            if not found:
                return jsonify(ok=False, error='Клиент не найден'), 404
            with clients_lock:
                clients.pop(hostname, None)
                pending_commands.pop(hostname, None)
                history.forget(hostname)
        return jsonify(ok=True)
