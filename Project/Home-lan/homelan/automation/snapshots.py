"""Именованные снимки устройств в пределах одного сценария."""
from copy import deepcopy

from .catalog import capability, snapshot_targets
from .storage import Journal
from .values import known
from ..models import validate_value


def step_snapshot(engine, db, run, token, node, values):
    params = node['params']
    mode = params['mode']
    slot = {'id': params['name'], 'type': node['type']}
    if 'restore_snapshot' not in token:
        targets = snapshot_targets(run['graph'], node)
        config = engine.core.store.config()
        if mode == 'save':
            entries = []
            for target in targets:
                device = values.device(target['device_id'])
                cap_id = target['capability_id']
                value = device['state'].get(cap_id) if device else None
                if (device is None or device['availability'] != 'online'
                        or not device.get('state_fresh', {}).get(cap_id) or value is None):
                    engine._failure(db, run, token, node, 'Нет свежего состояния: '+target['device_id'], 'unknown')
                    return
                _, cap = capability(config, {'params': target})
                validate_value(cap, value)
                entries.append({**target, 'value': deepcopy(value)})
            engine._node_state(db, run, slot, {'states': entries})
        else:
            entries = engine._node_state(db, run, slot).get('states', [])
            key = lambda item: (item['id'], item['device_id'], item['capability_id'])
            if not entries or {key(item) for item in entries} != {key(item) for item in targets}:
                engine._failure(db, run, token, node, 'Сохраните снимок для текущего набора устройств', 'unknown')
                return
            for entry in entries:
                _, cap = capability(config, {'params': entry})
                validate_value(cap, entry['value'])
        outputs = {'states': known(entries), **{
            'state:'+item['id']: known(item['value']) for item in entries
        }}
        if mode in {'save', 'read'}:
            engine._advance(db, run, token, node, outputs=outputs)
            return
        commands = [entry for entry in entries if mode != 'restore_on' or entry['value'] is True]
        token['restore_snapshot'] = {'commands': commands, 'index': 0, 'outputs': outputs}

    state = token['restore_snapshot']
    index = state['index']
    if index == len(state['commands']):
        engine._advance(db, run, token, node, outputs=state['outputs'])
        return
    entry = state['commands'][index]
    if run['debug']:
        device = values.device(entry['device_id'])
        if device is None:
            engine._failure(db, run, token, node, 'Для устройства нет тестовых показаний', 'unknown')
            return
        device['state'][entry['capability_id']] = deepcopy(entry['value'])
        device.setdefault('state_fresh', {})[entry['capability_id']] = True
        outcome = ('next', 'simulated')
    else:
        command = {'type': 'device.command', 'params': {
            'device_id': entry['device_id'], 'capability_id': entry['capability_id'], 'timeout': params['timeout'],
        }}
        outcome = engine._command_outcome(db, run, token, command, entry['value'], f':snapshot:{index}')
    if outcome is None:
        return
    port, result = outcome
    Journal.trace(db, run, node['id'], 'simulated' if run['debug'] else 'message',
                  {'device_id': entry['device_id'], 'capability_id': entry['capability_id'], 'result': result})
    if port != 'next':
        engine._failure(db, run, token, node, result, port, state['outputs'])
        return
    if result in {'reported', 'accepted', 'dispatched'}:
        run['delivery'].append(result)
    token.pop('intent', None)
    token.pop('due', None)
    state['index'] += 1
    if state['index'] == len(state['commands']):
        engine._advance(db, run, token, node, outputs=state['outputs'])
