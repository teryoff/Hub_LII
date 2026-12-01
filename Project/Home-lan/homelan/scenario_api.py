from flask import Blueprint, g, jsonify, request
from service_permissions.homelan import home_settings_allowed, home_scenario_allowed, home_room_allowed
from account_access_rules import action_allowed
from .automation.catalog import dashboard_gestures, DASHBOARD_SCENARIOS
from .models import HomeError
from . import scenario_store


def routes(core):
    api=Blueprint('scenarios',__name__)

    def body(keys):
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or set(data)!=set(keys):raise HomeError('Некорректные поля запроса')
        return data

    @api.get('/api/scenarios')
    def listing():
        result=core.scenarios.listing(g.account)
        rows=core.automation.rows()
        rooms=core.store.config('rooms')['rooms']
        switches=core.automation.dashboard_switch_cards(rows,rooms)
        for row in rows:
            graph=row['published']
            if not graph:continue
            launch_allowed = home_scenario_allowed(g.account, row['id'])
            if not launch_allowed and not action_allowed(g.account, 'home_edit_scenarios'):continue
            gestures=dashboard_gestures(graph)
            permitted=graph['enabled'] and launch_allowed and (home_settings_allowed(g.account) or graph['allow_manual'])
            result['scenarios'].append(dict(id=row['id'],name=graph['name'],enabled=graph['enabled'],allow_manual=graph['allow_manual'],
                can_run=permitted and any(n['type']=='trigger.manual' for n in graph['nodes']),
                dashboard=bool(gestures),dashboard_gestures=gestures,can_run_dashboard=bool(gestures) and permitted,
                switches=[card for card in switches.get(row['id'],[]) if card['room_id'] == DASHBOARD_SCENARIOS
                          or home_room_allowed(g.account, card['room_id'])],can_run_switch=permitted,
                can_cancel=False,last_run=None,action_count=len(graph['nodes'])))
        return jsonify(result)

    @api.get('/api/scenario-wol-devices')
    def wol_devices():
        from .wake_on_lan import targets
        return jsonify(devices=targets())

    @api.get('/api/scenario-cameras')
    def cameras():
        from camera_motion import camera_sources
        return jsonify(cameras=camera_sources())

    @api.post('/api/scenarios')
    def add():return jsonify(scenario=scenario_store.save(core,request.get_json(silent=True))),201

    @api.put('/api/scenarios/<scenario_id>')
    def edit(scenario_id):return jsonify(scenario=scenario_store.save(core,request.get_json(silent=True),scenario_id))

    @api.delete('/api/scenarios/<scenario_id>')
    def delete(scenario_id):
        scenario_store.delete(core,scenario_id)
        return jsonify(ok=True)

    @api.post('/api/scenarios/<scenario_id>/run')
    def run(scenario_id):
        if not home_scenario_allowed(g.account, scenario_id):raise HomeError('Нет права запуска','FORBIDDEN',403)
        data=body({'request_id'})
        if any(r['id']==scenario_id for r in core.automation.rows()):
            return jsonify(run=core.automation.launch(scenario_id,g.account['user_id'],data['request_id'])),202
        return jsonify(run=core.scenarios.enqueue(scenario_id,g.account['user_id'],data['request_id'])),202

    @api.get('/api/scenario-runs/<run_id>')
    def get_run(run_id):
        try:return jsonify(run=core.scenarios.get_run(run_id,g.account['user_id'],home_settings_allowed(g.account)))
        except HomeError as error:
            if error.code!='NOT_FOUND':raise
        run=core.automation.journal.get(run_id)
        if not run or not (home_settings_allowed(g.account) or run['actor']==g.account['user_id']):raise HomeError('Запуск не найден','NOT_FOUND',404)
        return jsonify(run=core.automation.public(run))

    @api.post('/api/scenario-runs/<run_id>/cancel')
    def cancel(run_id):
        core.scenarios.cancel(run_id,g.account['user_id'],home_settings_allowed(g.account))
        return jsonify(ok=True)

    @api.post('/api/scenario-events')
    def external():
        data=body({'name','request_id'})
        return jsonify(event=core.scenarios.emit_external(data['name'],g.account['user_id'],data['request_id']))

    return api
