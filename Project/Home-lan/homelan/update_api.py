"""Manual component check, installation and rollback."""
from flask import Blueprint, jsonify, request
from .models import HomeError
from .update_package import installed_release

def routes(core):
    api=Blueprint('updates',__name__)
    def manager():
        value=getattr(core,'updates',None)
        if not value:raise HomeError('Менеджер обновлений не запущен','UNAVAILABLE',503)
        return value

    @api.get('/api/updates')
    def update_status():
        value=getattr(core,'updates',None)
        if value:return jsonify(value.status())
        policy=core.store.config()['updates']
        return jsonify(configured=bool(policy['root'] and policy['active_slot']),supported=False,
            phase='not_started',busy=False,installed_release=installed_release(policy),bundled_release=policy['bundled_release'],
            target='',can_rollback=False,error='')

    @api.post('/api/updates/action')
    def update_action():
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or set(data)!={'operation'}:raise HomeError('Укажите операцию')
        manager().request(data['operation']);return jsonify(ok=True),202

    return api
