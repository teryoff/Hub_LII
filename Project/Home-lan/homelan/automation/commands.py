"""Постоянная очередь намерений команд поверх HomeCore. Отправка ограничена и не блокирует движок."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import time
from common_config import update_named_config
from config_errors import ConfigReadError, JsonStructureError
from .storage import encode
from .validation import set_scenarios_enabled
from ..models import HomeError, find


class Commands:
    def __init__(self,engine):
        self.engine=engine
        self.pool=None
        self.futures={}

    def execute(self,item):
        if item['operation'] == 'scenario.set_enabled':
            with self.engine.lock:
                self.check_dispatch(item)
                changed = []

                def toggle(config):
                    changed.extend(set_scenarios_enabled(config, item['params']['scenario_ids'],
                                                         None, source=item['graph_id']))

                try:
                    update_named_config('homelan', toggle)
                except (OSError, ConfigReadError, JsonStructureError) as error:
                    # Запись могла сохраниться ещё до исключения.
                    raise HomeError('Не удалось сохранить состояние сценариев; результат неизвестен',
                                    'UNKNOWN', 409) from error
                return {'id': item['id'], 'status': 'confirmed', 'result': changed}
        self.check_dispatch(item)
        core=self.engine.core
        if item['operation']=='action.wol':
            from ..wake_on_lan import resolve, send
            resolve(item['params']['wol_target']);send(item['params']['wol_target'])
            return {'status':'dispatched','id':item['id']}
        if item['operation']=='action.alerts':
            def allowed():
                current=self.engine.journal.get(item['run_id'])
                if self.engine.closed.is_set() or not current or current['status'] not in {'running','waiting'}:return False
                current_row=next((r for r in self.engine.rows() if r['id']==item['graph_id']),None)
                if not current_row or not current_row['published'] or not current_row['published']['enabled']:return False
                try:self.engine.authorize_graph(current_row['published'],item['actor'],item['source'],current_row['id']);return True
                except HomeError:return False
            job=core.alerts.submit(item['params']['level'],item['value'],allowed,
                                  server=item['params'].get('server','all'),category=item['params'].get('category','ALERT'),
                                  actor=item['actor'],request_id=item['id'])
            if job['status']!='accepted':raise HomeError(job.get('message','Уведомление не отправлено'))
            return {'status':'accepted','id':item['id']}
        device=find(core.store.config('devices')['devices'],item['device_id'])
        adapter=core.adapters.get(device['adapter'])
        if adapter is None or not getattr(adapter,'ready',True):
            raise HomeError('Адаптер ещё не готов','BUSY',409)
        value=item['value']
        if item.get('toggle'):
            snapshot=next(d for d in core.snapshot()['devices'] if d['id']==item['device_id'])
            if snapshot['availability']!='online' or not snapshot['state_fresh'].get(item['capability_id']):
                raise HomeError('Нет свежего состояния для переключения','UNKNOWN',409)
            value=not snapshot['state'][item['capability_id']]
        return core.command(item['device_id'],item['capability_id'],value,item['actor'],item['id'],
                            confirmation_timeout_seconds=item['timeout'])

    def check_dispatch(self,item):
        core=self.engine.core
        run=self.engine.journal.get(item['run_id'])
        if (self.engine.closed.is_set() or not run or run['status'] not in {'running','waiting'} or run['now']>=run['deadline']
                or not any(t.get('intent')==item['id'] for t in run['tokens'])):
            raise HomeError('Запуск остановлен','CANCELLED',409)
        # Повторно проверяем права и включённость непосредственно перед обращением к оборудованию.
        row=next((g for g in core.store.config('graphs')['graphs'] if g['id']==item['graph_id']),None)
        if not row or not row['published'] or not row['published']['enabled']:
            raise HomeError('Сценарий выключен','CANCELLED',409)
        self.engine.authorize_graph(row['published'],item['actor'],item['source'],row['id'])

    def tick(self,dispatch=True):
        engine=self.engine
        with engine.journal.transaction() as db:
            pending=db.execute("SELECT 1 FROM intents WHERE status IN ('prepared','dispatching','sent') LIMIT 1").fetchone()
        if not pending and not self.futures:return
        ledger=engine.core.runtime()['commands']
        with engine.journal.transaction() as db:
            for row in db.execute("SELECT * FROM intents WHERE status IN ('dispatching','sent')").fetchall():
                item=json.loads(row['document'])
                command=ledger.get(item.get('command_id'))
                status=None
                if command and command['status'] in {'confirmed','reported'}:
                    status='done';item['result']=command['status']
                elif item['boot_id']!=engine.core.boot_id:
                    status='unknown';item['error']='HomeLAN перезапущен; результат команды неизвестен'
                elif command and command['status'] in {'failed','timeout','cancelled'}:
                    status=command['status'];item['error']=command.get('error','Команда не выполнена')
                    if status=='failed' and ('результат неизвестен' in item['error'].lower() or item['error']=='Адаптер не смог отправить команду'):
                        status='unknown'
                if status:
                    db.execute('UPDATE intents SET status=?,document=? WHERE id=?',(status,encode(item),item['id']))
            for identity,future in list(self.futures.items()):
                if not future.done(): continue
                self.futures.pop(identity)
                row=db.execute('SELECT * FROM intents WHERE id=?',(identity,)).fetchone()
                if not row or row['status']!='dispatching': continue
                item=json.loads(row['document'])
                try:
                    command=future.result()
                    item['command_id']=command['id'];status='sent'
                    if command['status'] in {'accepted','dispatched'}:status='done';item['result']=command['status']
                    if item['operation'] == 'scenario.set_enabled':
                        status = 'done'
                        item['result'] = command['result']
                except HomeError as error:
                    status='prepared' if error.code=='BUSY' else 'unknown' if error.code=='UNKNOWN' else 'failed'
                    item['error']=str(error);item['retry_at']=engine.core.clock()+.25
                except Exception:
                    status='failed';item['error']='Адаптер не смог выполнить команду'
                db.execute('UPDATE intents SET status=?,document=? WHERE id=?',(status,encode(item),identity))
            if engine.closed.is_set() or not dispatch:return
            busy_targets=set()
            for pending in db.execute("SELECT document FROM intents WHERE status IN ('dispatching','sent')"):
                active=json.loads(pending['document'])
                if active.get('device_id'):busy_targets.add((active['device_id'],active['capability_id']))
            slots=4-len(self.futures)
            for row in db.execute("SELECT * FROM intents WHERE status='prepared' LIMIT 32").fetchall():
                if slots<=0: break
                item=json.loads(row['document'])
                target=(item['device_id'],item['capability_id'])
                if item['device_id'] and target in busy_targets:continue
                run_row=db.execute('SELECT status FROM runs WHERE id=?',(item['run_id'],)).fetchone()
                if not run_row or run_row['status'] not in {'running','waiting'}:
                    db.execute("UPDATE intents SET status='cancelled' WHERE id=?",(item['id'],));continue
                if item.get('retry_at',0)>engine.core.clock(): continue
                if item['operation'] == 'scenario.set_enabled':
                    item['boot_id'] = engine.core.boot_id
                # Фиксируем начало участка с неизвестным результатом до отправки команды в обработчик.
                db.execute("UPDATE intents SET status='dispatching',document=? WHERE id=?",(encode(item),item['id']))
                if item['device_id']:busy_targets.add(target)
                slots-=1
        # Адаптер получает только задания, закреплённые в транзакции. У движка один владелец.
        with engine.journal.transaction() as db:
            pending=db.execute("SELECT * FROM intents WHERE status='dispatching'").fetchall()
        for row in pending:
            item=json.loads(row['document'])
            if item['boot_id']!=engine.core.boot_id or item['id'] in self.futures: continue
            if self.pool is None: self.pool=ThreadPoolExecutor(max_workers=4,thread_name_prefix='home-graph-command')
            self.futures[item['id']]=self.pool.submit(self.execute,deepcopy(item))

    def reserve(self,db,run,token,node,value,suffix=''):
        p=node['params'];identity='graph:'+run['id']+':'+token['id']+suffix
        item=dict(id=identity,run_id=run['id'],graph_id=run['graph_id'],boot_id=self.engine.core.boot_id,
                  actor=run['actor'],source=run['source'],device_id=p.get('device_id'),capability_id=p.get('capability_id'),
                  value=value,timeout=int(p.get('timeout',5)),toggle=node['type']=='device.toggle',operation=node['type'],params=p)
        db.execute('INSERT OR IGNORE INTO intents(id,run_id,status,document) VALUES(?,?,?,?)',
                    (identity,run['id'],'prepared',encode(item)))
        token['intent']=identity
        token['due']=run['now']+35

    def close(self):
        if self.pool: self.pool.shutdown(wait=False,cancel_futures=True)
