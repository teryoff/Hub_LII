"""Рабочие события записываются в журнал Hub, показания остаются в истории устройств."""
from threading import RLock
from audit_logging import log_event


def event(action, **fields):
    # Передаём только идентификаторы, состояния и публичные сообщения об ошибках.
    # Тела запросов, значения команд, заголовки API и учётные данные MQTT или шунта в журнал не передаются.
    try:
        if action.rsplit('_',1)[-1] in {'ERROR','FAILED','TIMEOUT'} or fields.get('status') in {'error','backoff','stop_failed'}:
            fields['level'] = 'ERROR'  # Учитывается общим фильтром журналов.
        text = ' '.join(f'{key}={str(value).replace(chr(13), " ").replace(chr(10), " ")[:400]}'
                        for key, value in fields.items() if value not in (None, ''))
        log_event('homelan', action, text)
    except Exception:
        pass  # Недоступность журнала не должна мешать управлению или восстановлению.


class StateLog:
    """Одно событие на изменение состояния без повторов при каждом опросе."""
    def __init__(self):
        self.lock = RLock()
        self.previous = {}

    def changed(self, component, status, reason=''):
        with self.lock:
            token = (status, reason)
            if self.previous.get(component) == token:
                return
            self.previous[component] = token
            event('HOME_COMPONENT_STATE', component=component, status=status, reason=reason)

    def recovered(self, component):
        with self.lock:
            if self.previous.get(component, ('',))[0] == 'error':
                self.changed(component, 'ready')


def runtime_statuses(document):
    result = {group: {key: row['status'] for key, row in document[group].items()}
              for group in ('commands', 'scenario_runs')}
    result['api_sources'] = {key: row.get('error','') for key, row in document['api_sources'].items()}
    return result


def runtime_events(document, previous):
    events = []
    for group, prefix, identity in [('commands', 'HOME_COMMAND_', 'device_id'),
                                    ('scenario_runs', 'HOME_SCENARIO_', 'scenario_id')]:
        for key, row in document[group].items():
            status = row['status']
            if previous[group].get(key) == status or status in {'sent','queued','running','waiting'}:
                continue
            fields = dict(id=key, **{identity:row[identity]}, actor=row['actor_id'], reason=row.get('error',''))
            if group == 'commands': fields['capability_id'] = row['capability_id']
            else: fields['step'] = row['step']
            events.append((prefix+status.upper(), fields))
    for key, row in document['api_sources'].items():
        error = row.get('error','')
        old = previous['api_sources'].get(key,'')
        if error != old:
            events.append(('HOME_API_FAILED' if error else 'HOME_API_RECOVERED',dict(id=key,reason=error)))
    return events
