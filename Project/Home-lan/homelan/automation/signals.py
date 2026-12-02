"""Надёжная локальная доставка сигналов через действующую очередь событий движка."""
from hashlib import sha256

from .portal import MAX_DEPTH, MAX_RECIPIENTS, SIGNAL_TTL, accepts, payload
from .storage import Journal
from ..models import HomeError


def send(engine, db, run, token, node, value):
    params = node['params']
    depth = run['event'].get('depth', 0) + 1
    if depth > MAX_DEPTH:
        raise HomeError('Превышена глубина цепочки сигналов', 'RATE_LIMIT', 429)
    path = run.get('call_path', [run['graph_id']])
    identity = sha256(f"signal:{run['id']}:{token['id']}".encode()).hexdigest()
    event = dict(kind='signal', name=params['channel'], id=identity,
                 value=payload(value, params['value_type']), value_type=params['value_type'],
                 sender=run['graph_id'], sender_run=run['id'], sender_node=node['id'],
                 occurred_at=engine.core.clock(), root=run['event'].get('root', run['id']), depth=depth)
    targets, cyclic = [], False
    for row in sorted(engine.rows(), key=lambda row: row['id']):
        graph = row['published']
        if not graph or not graph['enabled']:
            continue
        subscribers = sorted((n['id'] for n in graph['nodes'] if accepts(n, event)))
        if not subscribers:
            continue
        if row['id'] in path:
            cyclic = True
            continue
        if params['delivery'] == 'one':
            subscribers = subscribers[:1]
        targets.extend(dict(graph=row['id'], node=entry, revision=row['revision']) for entry in subscribers)
        if len(targets) > MAX_RECIPIENTS:
            raise HomeError('Слишком много получателей сигнала', 'RATE_LIMIT', 429)
        if params['delivery'] == 'one':
            break
    if not targets:
        message = 'Обнаружен цикл между сценариями' if cyclic else 'Нет доступных подписчиков на сигнал'
        raise HomeError(message)
    if not run['debug']:
        envelope = {**event, 'targets': targets, 'path': path,
                    'actor': run['actor'], 'source': run['source']}
        engine._enqueue_event(db, envelope, identity)
    Journal.trace(db, run, node['id'], 'simulated' if run['debug'] else 'signal_sent',
                  {'event_id': identity, 'channel': event['name'], 'targets': targets})


def deliver(engine, db, rows, envelope, created):
    internal = {'targets', 'path', 'actor', 'source'}
    event = {key: value for key, value in envelope.items() if key not in internal}
    targets = {}
    for target in envelope['targets']:
        targets.setdefault(target['graph'], []).append(target)
    active = {row['id']: row for row in rows}
    sender = db.execute('SELECT id FROM runs WHERE id=?', (event['sender_run'],)).fetchone()
    trace = dict(event_id=event['id'], channel=event['name'])
    for identity, subscriptions in targets.items():
        row = active.get(identity)
        entries = [target['node'] for target in subscriptions]
        try:
            if engine.core.clock() - created > SIGNAL_TTL:
                raise HomeError('Истёк срок доставки сигнала')
            if not row or not row['published'] or not row['published']['enabled'] or row['revision'] != subscriptions[0]['revision']:
                raise HomeError('Сценарий получателя изменён или выключен')
            engine.authorize_graph(row['published'], envelope['actor'], envelope['source'])
            request = sha256((event['id'] + ':' + identity).encode()).hexdigest()
            received = engine._admit(db, row, None, event, envelope['actor'], request, envelope['source'],
                                     entries=entries, internal=True)
            received['call_path'] = [*envelope['path'], identity]
            Journal.write_run(db, received)
            for entry in entries:
                Journal.trace(db, received, entry, 'signal_received',
                              {**trace, 'sender': event['sender'], 'sender_node': event['sender_node'],
                               'sender_run': event['sender_run']})
            result = {'receiver_run': received['id']}
        except HomeError as error:
            result = {'message': str(error)}
        if sender:
            origin = {'id': sender['id'], 'now': engine.core.clock()}
            Journal.trace(db, origin, event['sender_node'],
                          'signal_delivered' if 'receiver_run' in result else 'signal_skipped',
                          {**trace, 'targets': subscriptions, **result})
