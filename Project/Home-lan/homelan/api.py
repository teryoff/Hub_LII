from datetime import datetime

from flask import Blueprint, g, jsonify, request
from service_permissions.homelan import home_permissions_for, home_settings_allowed, home_control_allowed, home_can_open_settings, home_room_allowed
from account_access_rules import action_allowed, allowed_ids
from .access import require_visible_device, visible_rooms
from .models import HomeError
from . import integrations
from . import lan_registry
from .discovery import discover


def routes(core):
    api = Blueprint('home', __name__)

    def body(required, optional=()):
        data = request.get_json(silent=True)
        if not isinstance(data, dict) or not set(required) <= data.keys() or data.keys() - set(required) - set(optional):
            raise HomeError('Некорректные поля запроса')
        return data

    @api.get('/api/status')
    def status():
        return jsonify(ok=True, service='homelan', admin=home_settings_allowed(g.account),
            settings_access=home_can_open_settings(g.account),
            all_rooms=allowed_ids(g.account, 'home_rooms') is None,
            run_scenarios=action_allowed(g.account, 'home_run_scenarios'),
            edit_scenarios=action_allowed(g.account, 'home_edit_scenarios'),
            manage_components=action_allowed(g.account, 'home_components'),
            manage_relays=action_allowed(g.account, 'home_relays'),
            control=home_permissions_for(g.account)['control'],
            dashboard_control=home_permissions_for(g.account)['dashboard_control'],
            server_time=datetime.now().astimezone().isoformat(timespec='milliseconds'),
            integrations=integrations.status(core))

    @api.get('/api/zigbee/settings')
    def zigbee_settings():
        return jsonify(settings=integrations.public_settings(core))

    @api.patch('/api/zigbee/settings')
    def zigbee_save():
        return jsonify(integrations.save_settings(core,request.get_json(silent=True)))

    @api.post('/api/zigbee/permit-join')
    def zigbee_join():
        data=body({'seconds'})
        adapter=core.adapters.get('zigbee')
        if not adapter or not hasattr(adapter,'permit_join'):raise HomeError('Zigbee не подключён','UNAVAILABLE',409)
        return jsonify(pairing=adapter.permit_join(data['seconds']))

    @api.delete('/api/zigbee/devices/<device_id>')
    def zigbee_remove(device_id):
        data = body({'force'})
        if type(data['force']) is not bool:raise HomeError('Некорректный режим удаления')
        adapter = core.adapters.get('zigbee')
        if not adapter:
            if not data['force']:raise HomeError('Zigbee не подключён', 'UNAVAILABLE', 409)
            from .adapters.zigbee import ZigbeeAdapter
            adapter = ZigbeeAdapter(core, core.store.config()['integrations']['zigbee'])
        return jsonify(removal=adapter.remove(device_id, data['force'])), 202

    @api.get('/api/zigbee/removals/<request_id>')
    def zigbee_removal(request_id):
        adapter = core.adapters.get('zigbee')
        if not adapter:raise HomeError('Zigbee не подключён', 'UNAVAILABLE', 409)
        return jsonify(removal=adapter.removal_status(request_id))

    @api.post('/api/commands/<command_id>/cancel')
    def cancel_command(command_id):
        if not home_control_allowed(g.account):raise HomeError('Нет права управления устройствами', 'FORBIDDEN', 403)
        command = core.get_command(command_id, g.account['user_id'], home_settings_allowed(g.account))
        require_visible_device(g.account, core, command['device_id'])
        return jsonify(command=core.cancel_command(command_id, g.account['user_id'], home_settings_allowed(g.account)))

    @api.post('/api/zigbee/devices/<device_id>/configure')
    def zigbee_configure(device_id):
        body(set())
        adapter = core.adapters.get('zigbee')
        if not adapter:raise HomeError('Zigbee не подключён', 'UNAVAILABLE', 409)
        return jsonify(configuration=adapter.configure_device(device_id)), 202

    @api.get('/api/zigbee/configurations/<request_id>')
    def zigbee_configuration(request_id):
        adapter = core.adapters.get('zigbee')
        if not adapter:raise HomeError('Zigbee не подключён', 'UNAVAILABLE', 409)
        return jsonify(configuration=adapter.configuration_status(request_id))

    @api.get('/api/devices')
    def devices():
        snapshot = core.snapshot()
        snapshot['rooms'] = visible_rooms(g.account, snapshot['rooms'])
        snapshot['devices'] = [device for device in snapshot['devices'] if home_room_allowed(g.account, device['room_id'])]
        return jsonify(snapshot)

    @api.get('/api/device-icons')
    def device_icons():
        from .device_icons import available_device_icons, default_device_icon
        icons = available_device_icons()
        return jsonify(icons=icons, default=default_device_icon(icons))

    @api.get('/api/lan/connections')
    def lan_connections():
        return jsonify(devices=lan_registry.connections(core))

    @api.post('/api/lan/discover')
    def lan_discover():
        lan_registry.adapter(core)
        return jsonify(devices=discover(core.store.config()['integrations']['lan']['discovery_port'],
                                        cancelled=lambda:core.stopping))

    @api.post('/api/lan/devices')
    def lan_add():
        return jsonify(ok=True,device_id=lan_registry.register(core,request.get_json(silent=True))),201

    @api.put('/api/lan/devices/<device_id>')
    def lan_update(device_id):
        return jsonify(ok=True,device_id=lan_registry.register(core,request.get_json(silent=True),device_id))

    @api.delete('/api/lan/devices/<device_id>')
    def lan_revoke(device_id):
        return jsonify(lan_registry.revoke(core,device_id))

    @api.get('/api/rooms')
    def rooms():
        return jsonify(rooms=visible_rooms(g.account, core.store.config('rooms')['rooms']))

    @api.post('/api/rooms')
    def add_room():
        if allowed_ids(g.account, 'home_rooms') is not None:
            raise HomeError('Добавление комнат требует доступа ко всем комнатам', 'FORBIDDEN', 403)
        return jsonify(room=core.store.room(title=body({'name'})['name'])), 201

    @api.patch('/api/rooms/<room_id>')
    def edit_room(room_id):
        if not home_room_allowed(g.account, room_id):
            raise HomeError('Комната не найдена', 'NOT_FOUND', 404)
        return jsonify(room=core.store.room(room_id, title=body({'name'})['name']))

    @api.delete('/api/rooms/<room_id>')
    def delete_room(room_id):
        if not home_room_allowed(g.account, room_id):
            raise HomeError('Комната не найдена', 'NOT_FOUND', 404)
        core.store.room(room_id, delete=True)
        return jsonify(ok=True)

    @api.patch('/api/devices/<device_id>')
    def edit_device(device_id):
        require_visible_device(g.account, core, device_id)
        data = body(set(), {'name', 'room_id', 'enabled', 'capability_labels', 'icon'})
        if 'room_id' in data and not home_room_allowed(g.account, data['room_id']):
            raise HomeError('Комната не найдена', 'NOT_FOUND', 404)
        core.store.edit_device(device_id, data)
        return jsonify(ok=True)

    @api.post('/api/devices/<device_id>/commands')
    def command(device_id):
        if not home_control_allowed(g.account):
            raise HomeError('Нет права управления устройствами', 'FORBIDDEN', 403)
        require_visible_device(g.account, core, device_id)
        data = body({'capability_id', 'value', 'request_id'}, {'wait_for_device', 'ttl_seconds', 'confirmation_timeout_seconds'})
        return jsonify(command=core.command(device_id, data['capability_id'], data['value'],
            g.account['user_id'], data['request_id'],
            wait_for_device=data.get('wait_for_device', False), ttl_seconds=data.get('ttl_seconds', 900),
            confirmation_timeout_seconds=data.get('confirmation_timeout_seconds', 30)))

    @api.get('/api/commands/<command_id>')
    def get_command(command_id):
        command = core.get_command(command_id, g.account['user_id'], home_settings_allowed(g.account))
        require_visible_device(g.account, core, command['device_id'])
        return jsonify(command=command)

    return api
