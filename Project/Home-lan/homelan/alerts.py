"""Домашний сервис уведомлений. Импорт и создание объекта не запускают сетевую активность."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event,Lock,Thread
import re
import sqlite3
from time import monotonic
from uuid import uuid4
from common_config import load_named_config
from account_auth import can_access_service
from service_permissions.homelan import home_settings_allowed
from . import alerts_config as config, alerts_transport as transport
from .alerts_queue import Outbox
from .models import HomeError
from .diagnostics import StateLog, event

class Alerts:
    def __init__(self,core):
        self.core=core;self.outbox=Outbox();self.closed=Event();self.worker=None
        self.sender=transport.request;self.errors={}
        self.error_lock=Lock()
        self.delivery_log=StateLog()

    def submit(self,level,text,allowed=lambda:True,*,server='all',category='ALERT',actor='',request_id=None):
        text=config.notification(level,text)
        if not isinstance(category,str) or not re.fullmatch(r'[A-Z]{1,8}',category):raise HomeError('Категория: 1–8 латинских заглавных букв')
        servers=[s for s in config.records() if s['enabled'] and s['installed'] and (server=='all' or s['id']==server)]
        if not servers:raise HomeError('Нет включённых VPS для уведомления')
        if self.closed.is_set() or self.core.stopping or not allowed():raise HomeError('Отправка отменена')
        try:identity=self.outbox.enqueue(servers,level,text,category,actor,request_id or uuid4().hex)
        except (sqlite3.Error,OSError) as error:
            self._error('HOME_ALERT_QUEUE_UNAVAILABLE', phase='enqueue', error=error)
            raise HomeError('Очередь уведомлений недоступна; событие не принято','BUSY',503) from None
        return {'id':identity,'status':'accepted','message':'Сохранено в очередь HomeLAN'}

    def deliver(self,server):
        row=self.outbox.next(server['id'])
        if not row:return
        relay='alerts:'+server['id']
        try:
            latest=config.get(server['id'])
            if latest!=server or not latest['enabled'] or self.closed.is_set() or self.core.stopping:return
            if row['actor'] and row['actor']!='home_automation':
                account=load_named_config('hub_accounts')['users'].get(row['actor'])
                if not account or not can_access_service(account,'homelan'):
                    self.outbox.reject(row,'У отправителя больше нет доступа');return
            import json
            self.sender(server,'POST','/v1/events',json.loads(row['document']))
            self.outbox.complete(row)
            self.delivery_log.recovered(relay)
        except HomeError as error:
            self.outbox.complete(row,str(error))
            self.delivery_log.changed(relay,'error',error.code)
        except Exception as error:
            self.outbox.complete(row,'Нет подтверждения VPS')
            self.delivery_log.changed(relay,'error',type(error).__name__)

    def start(self):
        if self.worker:return
        self.worker=Thread(target=self._run,name='homelan-alerts',daemon=True);self.worker.start()

    def _run(self):
        with ThreadPoolExecutor(max_workers=8,thread_name_prefix='home-alert-send') as pool:
            pending={}
            while not self.closed.wait(.5):
                try:
                    for identity,future in list(pending.items()):
                        if future.done():
                            try:future.result()
                            except Exception as error:self._error('HOME_ALERT_WORKER_FAILED',identity,phase='delivery',error=error)
                            pending.pop(identity)
                    for server in config.records():
                        if server['enabled'] and server['installed'] and server['id'] not in pending:
                            pending[server['id']]=pool.submit(self.deliver,server)
                except Exception as error:self._error('HOME_ALERT_QUEUE_UNAVAILABLE',phase='worker',error=error)

    def _error(self,kind,identity='',*,phase,error):
        now=monotonic();key=(kind,identity,phase)
        with self.error_lock:
            self.errors={k:t for k,t in self.errors.items() if now-t<60}
            if key in self.errors:return
            self.errors[key]=now
        reason=getattr(error,'sqlite_errorname',None) or type(error).__name__
        event(kind,server_id=identity,phase=phase,reason=reason,level='ERROR')

    def get(self,identity):
        try:return self.outbox.get(identity)
        except (sqlite3.Error,OSError) as error:
            self._error('HOME_ALERT_QUEUE_UNAVAILABLE',phase='status',error=error)
            raise HomeError('Очередь уведомлений недоступна','BUSY',503) from None

    def stop(self):self.closed.set()
