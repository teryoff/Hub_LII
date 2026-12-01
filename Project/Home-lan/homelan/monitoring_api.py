"""Component status and maintenance through the HomeLAN supervisor."""
from flask import Blueprint, jsonify
from .models import HomeError


def routes(core):
    api=Blueprint('monitoring',__name__)

    @api.get('/api/supervisor')
    def supervisor_status():
        supervisor=getattr(core,'supervisor',None)
        if supervisor:return jsonify(supervisor.status())
        config=core.store.config()['supervisor']
        return jsonify(components=[dict(id=name,mode=config[name]['mode'],state='not_started',ready=False,
            error='',retry_in=0,restart_allowed=False) for name in ('broker','zigbee')],restart_required=False,error='')

    @api.post('/api/supervisor/<name>/restart')
    def restart_component(name):
        supervisor = getattr(core, 'supervisor', None)
        if supervisor is None:
            raise HomeError('Управление компонентами ещё не запущено', 'UNAVAILABLE', 409)
        supervisor.restart(name)
        return jsonify(ok=True), 202

    return api
