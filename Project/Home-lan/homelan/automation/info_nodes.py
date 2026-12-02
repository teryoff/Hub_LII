"""Типизированные данные InfoLAN. Ноды читают готовые показания без сбора и управления хостами."""
from copy import deepcopy
from info_telemetry import snapshot, configuration, fresh, TTL, AFK_TTL

HOST={'host':dict(label='Компьютер',kind='info_host',default='SERVER')}
FIELDS={
    'infolan.server': {'hostname':('string','Имя'), 'display_name':('string','Подпись'), 'os':('string','ОС'), 'uptime_seconds':('number','Аптайм, с')},
    'infolan.cpu': {'percent':('number','Нагрузка, %'),'temperature':('number','Температура, °C'),
        'cores_logical':('number','Потоков'),'cores_physical':('number','Ядер'),
        'freq_current':('number','Частота, МГц'),'freq_max':('number','Макс., МГц'),'per_core':('list','По потокам, %')},
    'infolan.memory': {'percent':('number','ОЗУ, %'),'total':('number','Всего, байт'),'used':('number','Занято, байт'),
        'available_bytes':('number','Свободно, байт'),'swap_percent':('number','Подкачка, %'),
        'swap_total':('number','Подкачка, байт'),'swap_used':('number','Занято swap, Б')},
    'infolan.network': {'sent_speed':('number','Отправка, Б/с'),'recv_speed':('number','Приём, Б/с'),
        'bytes_sent':('number','Отправлено, Б'),'bytes_recv':('number','Получено, Б')},
    'infolan.disk': {'name':('string','Название'),'mountpoint':('string','Том / путь'),'device':('string','Устройство'),
        'fstype':('string','Файловая система'),'mounted':('boolean','Смонтирован'),'percent':('number','Занято, %'),
        'total':('number','Всего, байт'),'used':('number','Занято, байт'),'free':('number','Свободно, байт'),
        'sampled_at':('number','Время замера')},
    'infolan.gpu': {'name':('string','Название'),'load':('number','Нагрузка, %'),
        'temperature':('number','Температура, °C'),'memory_percent':('number','VRAM, %'),
        'memory_used':('number','Занято, МиБ'),'memory_total':('number','Всего, МиБ'),'driver':('string','Драйвер')},
    'infolan.clients': {'total':('number','Всего'),'online':('number','Онлайн'),'afk':('number','Неактивны'),
        'offline':('number','Офлайн'),'names':('list','Имена'),'clients':('list','Список')},
}


def definitions(definition,field):
    labels={'server':'Сервер','clients':'Клиенты','cpu':'Процессор','memory':'Память','disk':'Диск','network':'Сеть','gpu':'Видеокарта'}
    result={}
    for kind,fields in FIELDS.items():
        params={} if kind=='infolan.clients' else deepcopy(HOST)
        if kind=='infolan.disk':params['disk']=field('Том / диск','info_disk')
        if kind=='infolan.gpu':params['gpu']=field('Видеокарта','info_gpu','0')
        result[kind]=definition(labels[kind.split('.')[1]],'InfoLAN',params,
            outputs={**{key:t for key,(t,_) in fields.items()},'available':'boolean','observed_at':'number'},pure=True)
        result[kind]['output_order']=list(result[kind]['outputs'])
        result[kind]['output_labels']={key:label for key,(_,label) in fields.items()}|{'observed_at':'Обновлено'}
    return result


def evaluate(kind,params,run,*,data=None,config=None):
    from .values import known,unknown
    from .catalog import value_matches
    now=run['now']
    if run['debug']:
        fixture=run['event'].get('infolan',{})
        if not isinstance(fixture,dict):fixture={}
        data={'received':now if fixture else None,'hosts':{host:{'received':metrics.get('timestamp',now),'metrics':metrics}
            for host,metrics in fixture.items() if isinstance(metrics,dict)}}
    elif data is None:data=snapshot()
    config=configuration() if config is None else config
    healthy=fresh(data.get('received'),now)
    result={key:unknown('Нет свежих данных InfoLAN') for key in FIELDS[kind]}
    result.update(available=known(False),observed_at=unknown('Нет времени замера'))
    if not healthy:return result
    if kind=='infolan.clients':
        clients=[]
        for host,row in config['clients'].items():
            received=data['hosts'].get(host,{}).get('received')
            state='online' if fresh(received,now) else 'afk' if fresh(received,now,AFK_TTL) else 'offline'
            clients.append({'hostname':host,'name':row.get('name') or host,'state':state})
        return {key:known(value) for key,value in dict(available=True,observed_at=data['received'],total=len(clients),
            online=sum(c['state']=='online' for c in clients),afk=sum(c['state']=='afk' for c in clients),
            offline=sum(c['state']=='offline' for c in clients),names=[c['name'] for c in clients],clients=clients).items()}
    host=params.get('host','SERVER')
    if host!='SERVER' and host not in config['clients']:return result
    sample=data['hosts'].get(host,{})
    if not fresh(sample.get('received'),now):return result
    metrics=sample.get('metrics',{})
    name=kind.split('.')[1]
    part=metrics if name=='server' else metrics.get({'memory':'ram'}.get(name,name),{})
    if name=='server':part={**metrics,'hostname':host,'display_name':'Сервер InfoLAN' if host=='SERVER' else config['clients'][host].get('name') or host}
    if name=='disk':
        if host=='SERVER' and params['disk'] not in {d['mountpoint'] for d in config['server']['disks']}:return result
        part=next((d for d in metrics.get('disks',[]) if (d.get('mountpoint') or d.get('device'))==params['disk']),None)
        if part is None:return result
        part={**part,'mounted':part.get('available',True)}
        if not part['mounted']:
            part={key:value for key,value in part.items() if key not in ('percent','total','used','free')}
    if name=='gpu':
        index=int(params['gpu']);rows=metrics.get('gpu',[])
        if index>=len(rows):return result
        part=rows[index]
    if not isinstance(part,dict):return result
    if name=='memory':part={**part,'available_bytes':part.get('available')}
    for key,(value_type,_) in FIELDS[kind].items():
        value=part.get(key)
        if value is not None and value_matches(value_type,value):result[key]=known(value)
    result.update(available=known(True),observed_at=known(sample['received']))
    return result
