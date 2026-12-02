"""Редактирование и публикация графов после входа и изолированные сеансы отладки."""
from copy import deepcopy
from hashlib import sha256
from uuid import uuid4

from flask import Blueprint, g, jsonify, request
from common_config import update_named_config
from schemas.home_graphs import graph_shape, identifier, check_json
from service_permissions.homelan import home_settings_allowed, home_scenario_allowed
from account_access_rules import action_allowed, info_client_allowed
from .catalog import NODES, dashboard_gestures, ports
from .storage import encode, Journal
from .validation import inspect_graph, validate, node_issues, set_scenarios_enabled, DEFAULT_POLICY
from .engine import ACTIVE
from ..models import HomeError, find, validate_value


def routes(core):
    api=Blueprint('automation',__name__)
    engine=core.automation

    def body(required,optional=()):
        data=request.get_json(silent=True)
        if not isinstance(data,dict) or not set(required)<=data.keys() or data.keys()-set(required)-set(optional):
            raise HomeError('Некорректные поля запроса')
        try:check_json(data)
        except ValueError as error:raise HomeError(str(error)) from error
        return data

    def run_for_user(identity):
        run=engine.journal.get(identity)
        if not run or not (action_allowed(g.account, 'home_edit_scenarios') or run['actor']==g.account['user_id']):
            raise HomeError('Запуск не найден','NOT_FOUND',404)
        return run

    @api.get('/api/automation/catalog')
    def catalog():
        config=core.store.config()
        from camera_motion import camera_sources
        from ..wake_on_lan import targets
        from ..alerts_config import records
        from account_auth import can_access_service
        from info_telemetry import sources as info_sources
        return jsonify(nodes=NODES,order=list(NODES),rooms=config['rooms'],devices=core.snapshot()['devices'],sources=config['api_sources'],
                       cameras=camera_sources(),wake=targets(),relays=[{'id':s['id'],'name':s['name']} for s in records()],
                       infolan=[host for host in info_sources() if info_client_allowed(g.account, host['id'])]
                       if can_access_service(g.account,'infolan') else [],policy=DEFAULT_POLICY)

    @api.get('/api/automation/graphs')
    def listing():
        editor=action_allowed(g.account, 'home_edit_scenarios')
        result=[]
        rows=engine.rows()
        with engine.journal.transaction() as db:
            for row in rows:
                graph=row['published']
                launch_allowed = home_scenario_allowed(g.account, row['id'])
                if not editor and (not graph or not launch_allowed):continue
                item=deepcopy(row) if editor else dict(id=row['id'],revision=row['revision'],name=graph['name'])
                last=db.execute('SELECT document FROM runs WHERE graph_id=? AND json_extract(document,\'$.debug\')=0 ORDER BY created DESC LIMIT 1',(row['id'],)).fetchone()
                if not editor and last:
                    import json
                    if json.loads(last['document'])['actor']!=g.account['user_id']:last=None
                if last:
                    import json
                    item['last_run']=engine.public(json.loads(last['document']))
                else:item['last_run']=None
                permitted = bool(graph and graph['enabled'] and launch_allowed
                                 and (home_settings_allowed(g.account) or graph['allow_manual']))
                item['can_run'] = permitted and any(node['type'] == 'trigger.manual' for node in graph['nodes'])
                item['dashboard_gestures'] = dashboard_gestures(graph) if permitted else []
                result.append(item)
        return jsonify(graphs=result,error=engine.error)

    @api.post('/api/automation/validate')
    def checking():
        graph=body({'graph'})['graph']
        config=core.store.config()
        active, errors=inspect_graph(graph,config)
        signatures={}
        if not errors:
            signatures={n['id']:ports(n,active,config) for n in active['nodes']}
        diagnostics=node_issues(graph,config) if active is not None else errors
        return jsonify(valid=not errors,shape_valid=active is not None,issues=errors,ports=signatures,node_issues=diagnostics)

    @api.post('/api/automation/graphs')
    @api.put('/api/automation/graphs/<graph_id>')
    def save(graph_id=None):
        data=body({'graph','revision','publish'}, {'base_enabled'})
        if type(data['publish']) is not bool or type(data['revision']) is not int:raise HomeError('Некорректная ревизия')
        if 'base_enabled' in data and type(data['base_enabled']) is not bool:
            raise HomeError('Некорректное исходное состояние сценария')
        try:graph_shape(data['graph'])
        except (ValueError,KeyError,TypeError) as error:raise HomeError(str(error)) from error
        identity=graph_id or uuid4().hex
        result={}
        def change(config):
            row=find(config['graphs'],identity) if graph_id else None
            if data['revision']!=(row['revision'] if row else 0):raise HomeError('Сценарий изменён в другом окне. Откройте его заново','CONFLICT',409)
            if (row and 'base_enabled' in data and data['base_enabled']!=row['draft']['enabled']
                    and data['graph']['enabled']!=row['draft']['enabled']):
                raise HomeError('Состояние сценария изменилось. Проверьте переключатель «Включён»','CONFLICT',409)
            published = validate(data['graph'],config,bind_calls=True) if data['publish'] else row['published'] if row else None
            candidate=dict(id=identity,revision=data['revision']+1,draft=deepcopy(data['graph']),
                           published=deepcopy(published))
            config['graphs']=[r for r in config['graphs'] if r['id']!=identity]+[candidate]
            result.update(candidate)
        with engine.lock:update_named_config('homelan',change)
        return jsonify(graph=result),200 if graph_id else 201

    @api.delete('/api/automation/graphs/<graph_id>')
    def remove(graph_id):
        def change(config):config['graphs'].remove(find(config['graphs'],graph_id))
        with engine.lock:update_named_config('homelan',change)
        engine.signal.set()
        return jsonify(ok=True)

    @api.post('/api/automation/graphs/<graph_id>/enabled')
    def enabled(graph_id):
        data=body({'enabled','revision'})
        if type(data['enabled']) is not bool or type(data['revision']) is not int:raise HomeError('Некорректное состояние или ревизия')
        def change(config):
            set_scenarios_enabled(config,[graph_id],data['enabled'],revision=data['revision'])
        with engine.lock:update_named_config('homelan',change)
        engine.signal.set()
        return jsonify(ok=True)

    @api.post('/api/automation/graphs/<graph_id>/run')
    def launch(graph_id):
        data=body({'request_id'})
        return jsonify(run=engine.launch(graph_id,g.account['user_id'],data['request_id'])),202

    @api.post('/api/automation/graphs/<graph_id>/dashboard-run')
    def dashboard_launch(graph_id):
        data=body({'request_id'}, {'gesture'})
        return jsonify(run=engine.launch(graph_id,g.account['user_id'],data['request_id'],
                       activation='dashboard',gesture=data.get('gesture','single'))),202

    @api.post('/api/automation/graphs/<graph_id>/dashboard-switch')
    def dashboard_switch(graph_id):
        data=body({'request_id','entry_id','key'})
        if not identifier(data['entry_id']):
            raise HomeError('Некорректный ID выключателя')
        run,value=engine.launch_dashboard_switch(graph_id,data['entry_id'],data['key'],
                                                 g.account['user_id'],data['request_id'])
        return jsonify(run=run,value=value),202

    @api.post('/api/automation/graphs/<graph_id>/debug')
    def debug(graph_id):
        data=body({'request_id','entry','event','devices'})
        if not isinstance(data['event'],dict) or not isinstance(data['devices'],dict):raise HomeError('Некорректные тестовые данные')
        snapshot={d['id']:d for d in core.snapshot()['devices']}
        devices={}
        for identity,overrides in data['devices'].items():
            if identity not in snapshot or not isinstance(overrides,dict) or set(overrides)-{'state','availability'}:raise HomeError('Неизвестное тестовое устройство')
            device=deepcopy(snapshot[identity]);device['state']={};device['state_fresh']={}
            if not isinstance(overrides.get('state',{}),dict):raise HomeError('Некорректные тестовые показания')
            for key,value in overrides.get('state',{}).items():
                cap=find(device['capabilities'],key)
                if cap['type'] not in {'event','object'}:validate_value(cap,value)
                device['state'][key]=value;device['state_fresh'][key]=True
            device['availability']=overrides.get('availability','online')
            if device['availability'] not in {'online','offline','unknown'}:raise HomeError('Некорректная доступность')
            devices[identity]=device
        return jsonify(run=engine.launch(graph_id,g.account['user_id'],data['request_id'],debug=True,paused=True,
                       event=data['event'],entry=data['entry'],devices=devices)),202

    @api.get('/api/automation/runs/<run_id>')
    def state(run_id):
        run=run_for_user(run_id)
        try:after=max(0,int(request.args.get('after','0')))
        except ValueError:raise HomeError('Некорректный номер записи')
        return jsonify(run=engine.public(run),trace=engine.journal.traces(run_id,after),
                       waiting=[dict(node=t['node'],due=t.get('due')) for t in run['tokens']])

    @api.post('/api/automation/runs/<run_id>/control')
    def control(run_id):
        data=body({'action'}, {'seconds','event','devices'})
        if data['action'] not in {'step','continue','pause','cancel','advance','event','devices'}:raise HomeError('Неизвестная команда отладки')
        with engine.lock:
            run=run_for_user(run_id)
            if run['status'] not in ACTIVE:raise HomeError('Запуск уже завершён')
            if data['action']!='cancel' and (not run['debug'] or not action_allowed(g.account, 'home_edit_scenarios')):
                raise HomeError('Доступно только в тестовом режиме','FORBIDDEN',403)
            action=data['action']
            if action=='cancel':run.update(status='cancelled',tokens=[])
            elif action in {'step','pause','continue'}:run['paused']=action!='continue'
            elif action=='advance':
                seconds=data.get('seconds')
                if type(seconds) not in (int,float) or not 0<=seconds<=86400:raise HomeError('Некорректный сдвиг времени')
                run['now']+=seconds
            elif action=='event':
                event=data.get('event')
                if not isinstance(event,dict):raise HomeError('Некорректное событие')
                run['test_events']=run.get('test_events',[])+[deepcopy(event)]
            elif action=='devices':
                if not isinstance(data.get('devices'),dict):raise HomeError('Некорректные тестовые устройства')
                for identity,state in data.get('devices',{}).items():
                    device=run['devices'].get(identity)
                    if not device or not isinstance(state,dict):raise HomeError('Неизвестное тестовое устройство')
                    for key,value in state.items():
                        cap=find(device['capabilities'],key)
                        if cap['type'] not in {'event','object'}:validate_value(cap,value)
                        device['state'][key]=value;device['state_fresh'][key]=True
            with engine.journal.transaction() as db:Journal.write_run(db,run)
        if data['action'] in {'step','advance'}:engine.tick(only=run_id,force=True)
        engine.signal.set()
        return jsonify(ok=True)

    @api.post('/api/automation/events')
    def external():
        data=body({'name','value','request_id'})
        if not identifier(data['name']) or not identifier(data['request_id']):raise HomeError('Некорректное событие')
        key=sha256((g.account['user_id']+'\0'+data['request_id']).encode()).hexdigest()
        engine.emit(dict(kind='external',name=data['name'],value=data['value']),key)
        return jsonify(ok=True),202

    return api
