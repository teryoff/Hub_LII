"""Разовые относительные команды сценариев, выполняемые только после проверки полномочий."""
from .models import HomeError, find


def wake(engine, run, action):
    from .wake_on_lan import resolve, send
    resolve(action['wol_target'])
    claimed=[]
    def claim(doc):
        current=doc['scenario_runs'].get(run['id'])
        if current and current['status'] in {'running','waiting'} and current['step']==run['step'] and not current['command_id']:
            current.update(status='waiting',command_id='wol-dispatching');claimed.append(True)
    engine.core.store.update_runtime(claim)
    if not claimed:return
    if engine.closed.is_set() or engine.core.stopping:raise HomeError('HomeLAN останавливается')
    send(action['wol_target'])
    engine._update(run['id'],status='running',step=run['step']+1,command_id='',wake_sent=True)


def toggle(engine, run, action):
    core=engine.core
    target=(action['device_id'],action['capability_id'])
    owner=(run['id'],run['step'])
    current=engine.toggle_owners.get(target)
    if current is not None and current!=owner:return
    engine.toggle_owners[target]=owner
    if any(c['device_id']==target[0] and c['capability_id']==target[1] and c['status']=='sent'
           for c in core.runtime()['commands'].values()):return
    device=find(core.store.config()['devices'],action['device_id']);cap=find(device['capabilities'],action['capability_id'])
    if cap['type']!='boolean' or not cap['writable'] or not device['enabled']:raise HomeError('Переключение недоступно')
    snapshot=next(d for d in core.snapshot()['devices'] if d['id']==device['id'])
    value=snapshot['state'].get(cap['id'])
    if not (snapshot['availability']=='online' and snapshot['state_fresh'].get(cap['id']) and type(value) is bool):
        key=(run['id'],run['step'])
        started=engine.refreshes.get(key)
        if started is None:
            engine.refreshes[key]=engine.timer()
            adapter=core.adapters.get(device['adapter'])
            if not adapter:raise HomeError('Адаптер не подключён')
            if hasattr(adapter,'request_state'):adapter.request_state(device,cap)
            elif hasattr(adapter,'read'):adapter.read(device)
            else:raise HomeError('Нельзя запросить состояние для переключения')
            engine._update(run['id'],status='waiting');return
        if engine.timer()-started>=10:raise HomeError('Нет свежего состояния для переключения; команду не отправляли')
        return
    # Не вычисляем результат переключения, пока выход занят. Когда он свободен,
    # один раз отправляем абсолютную команду обычным путём и удерживаем выход до получения состояния.
    engine._command_action(run,dict(type='command',device_id=device['id'],capability_id=cap['id'],value=not value))
