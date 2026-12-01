"""Authorization shared by HomeLAN reads, device commands and settings sections."""
from account_access_rules import action_allowed, allowed_ids
from service_permissions.homelan import home_room_allowed
from .models import HomeError


SCENARIO_ENDPOINTS = {
    'automation.catalog', 'automation.checking', 'automation.save', 'automation.remove',
    'automation.enabled', 'automation.debug', 'scenarios.wol_devices', 'scenarios.cameras',
    'scenarios.add', 'scenarios.edit', 'scenarios.delete', 'scenarios.external',
}


def endpoint_allowed(account, endpoint):
    if endpoint is None:
        return None
    if endpoint in SCENARIO_ENDPOINTS or endpoint.startswith('api_sources.'):
        return action_allowed(account, 'home_edit_scenarios')
    if endpoint.startswith('alerts.'):
        return action_allowed(account, 'home_relays')
    if endpoint.startswith('updates.') or endpoint == 'monitoring.restart_component':
        return action_allowed(account, 'home_components')
    return None


def visible_rooms(account, rooms):
    return [room for room in rooms if home_room_allowed(account, room['id'])]


def visible_device_ids(account, core):
    if allowed_ids(account, 'home_rooms') is None:
        return None
    return [device['id'] for device in core.store.config('devices')['devices']
            if home_room_allowed(account, device['room_id'])]


def require_visible_device(account, core, identity):
    ids = visible_device_ids(account, core)
    if ids is not None and identity not in ids:
        raise HomeError('Устройство не найдено', 'NOT_FOUND', 404)
