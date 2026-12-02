"""Обмен телеметрией между сервисами только для чтения. Показания публикует InfoLAN."""
from contextlib import closing
from copy import deepcopy
import json
import math
import sqlite3
from threading import Lock
from time import time, monotonic
from audit_logging import log_event
from common_config import CONFIG_DIR, INFOLAN_CATALOG_DIR, load_named_config

TTL = 30
AFK_TTL = 120
LIMIT = 513
TELEMETRY_FILE = INFOLAN_CATALOG_DIR / 'infolan_telemetry.sqlite3'
_status_lock = Lock()
_warning_at = float('-inf')
_recovery_pending = False
FIELDS = {
    'cpu': ('percent','temperature','cores_logical','cores_physical','freq_current','freq_max','per_core'),
    'ram': ('total','used','available','percent','swap_total','swap_used','swap_percent'),
    'network': ('bytes_sent','bytes_recv','sent_speed','recv_speed'),
    'disk_io': ('read_speed','write_speed'),
    'gpu': ('name','load','memory_used','memory_total','memory_percent','temperature','driver'),
    'disks': ('name','mountpoint','device','fstype','available','total','used','free','percent','sampled_at'),
}


def _scalar(value):
    if value is None or type(value) is bool:return value
    if isinstance(value,str):return value[:256]
    if type(value) in (int,float) and math.isfinite(value) and abs(value)<=1e18:return value
    return None


def sanitize(metrics):
    result={key:_scalar(metrics.get(key)) for key in ('os','uptime_seconds','timestamp')}
    for group,fields in FIELDS.items():
        def clean(row):
            if not isinstance(row,dict):return {}
            return {key:([_scalar(v) for v in row[key][:256]] if key=='per_core' and isinstance(row[key],list)
                         else _scalar(row[key])) for key in fields if key in row}
        if group in ('disks','gpu'):
            rows=metrics.get(group,[])
            result[group]=[clean(row) for row in rows[:128 if group=='disks' else 16]] if isinstance(rows,list) else []
        else:result[group]=clean(metrics.get(group,{}))
    return result


def _cache_status(error=None):
    global _warning_at, _recovery_pending
    with _status_lock:
        if error is None:
            if _recovery_pending:
                _recovery_pending = False
                log_event('infolan', 'TELEMETRY_CACHE_RECOVERED')
            return
        now = monotonic()
        if now - _warning_at >= 60:
            _warning_at = now
            _recovery_pending = True
            code = getattr(error, 'sqlite_errorname', None) or type(error).__name__
            log_event('infolan', 'TELEMETRY_CACHE_FAILED', f'code={code} level=ERROR')


def publish(hostname, metrics, *, path=None, clock=time):
    """Ошибка кеша телеметрии не должна прерывать приём данных агента или сбор показаний."""
    try:
        if not isinstance(hostname,str) or not 1<=len(hostname)<=128 or not isinstance(metrics,dict):return False
        document=json.dumps(sanitize(metrics),ensure_ascii=False,allow_nan=False,separators=(',',':'))
        if len(document.encode())>65536:return False
        target=path or TELEMETRY_FILE
        target.parent.mkdir(parents=True,exist_ok=True)
        now=clock()
        with closing(sqlite3.connect(target,timeout=.2)) as db, db:
            page_size=db.execute('PRAGMA page_size').fetchone()[0]
            db.execute('PRAGMA max_page_count='+str(64*1024*1024//page_size))
            db.execute('CREATE TABLE IF NOT EXISTS samples(host TEXT PRIMARY KEY,received REAL NOT NULL,document TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS heartbeat(id INTEGER PRIMARY KEY CHECK(id=1),received REAL NOT NULL)')
            db.execute('INSERT OR REPLACE INTO samples VALUES(?,?,?)',(hostname,now,document))
            db.execute('DELETE FROM samples WHERE host IN (SELECT host FROM samples WHERE host!=? ORDER BY received DESC LIMIT -1 OFFSET ?)',
                       ('SERVER',LIMIT-1))
            db.execute('INSERT OR REPLACE INTO heartbeat VALUES(1,?)',(now,))
        _cache_status()
        return True
    except (OSError,ValueError,TypeError,sqlite3.Error) as error:
        _cache_status(error)
        return False


def configuration():
    if not (CONFIG_DIR/'infolan.json').is_file():return {'clients':{},'server':{'disks':[]}}
    return load_named_config('infolan')


def snapshot(*,path=None):
    target=path or TELEMETRY_FILE
    if not target.is_file():return {'received':None,'hosts':{}}
    try:
        with closing(sqlite3.connect(target.resolve().as_uri()+'?mode=ro',uri=True,timeout=.2)) as db:
            db.execute('PRAGMA query_only=ON')
            beat=db.execute('SELECT received FROM heartbeat WHERE id=1').fetchone()
            hosts={}
            for host,received,document in db.execute('SELECT host,received,document FROM samples LIMIT ?',(LIMIT,)):
                if len(document)>65536:continue
                value=json.loads(document)
                if isinstance(value,dict):hosts[host]={'received':received,'metrics':value}
            return {'received':beat[0] if beat else None,'hosts':hosts}
    except (OSError,ValueError,sqlite3.Error):return {'received':None,'hosts':{}}


def fresh(stamp,now,ttl=TTL):
    return type(stamp) in (int,float) and math.isfinite(stamp) and 0<=now-stamp<ttl


def sources(*,config=None,data=None):
    config=configuration() if config is None else config
    data=snapshot() if data is None else data
    hosts=[{'id':'SERVER','name':'Сервер InfoLAN'}]
    hosts.extend({'id':host,'name':row.get('name') or host} for host,row in config['clients'].items() if host!='SERVER')
    for host in hosts:
        metrics=data['hosts'].get(host['id'],{}).get('metrics',{})
        disks=deepcopy(metrics.get('disks',[]))
        if host['id']=='SERVER':
            selected=config['server']['disks']
            disks=[next((d for d in disks if d.get('mountpoint')==s['mountpoint']),s) for s in selected]
        host['disks']=[{'id':d.get('mountpoint') or d.get('device'),'name':d.get('name') or d.get('mountpoint') or d.get('device')}
                       for d in disks if d.get('mountpoint') or d.get('device')]
        host['gpus']=[{'id':str(i),'name':str(i+1)+' · '+(g.get('name') or 'Видеокарта')} for i,g in enumerate(metrics.get('gpu',[]))]
    return hosts
