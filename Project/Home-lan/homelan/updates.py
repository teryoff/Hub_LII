"""Обновляем управляемые компоненты вместе в новых папках. После сбоя выполняем откат."""
from copy import deepcopy
import platform
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock, Thread
from time import monotonic
from uuid import uuid4
from common_config import CONFIG_DIR, json_file_lock, load_json, save_json, update_named_config
from audit_logging import log_event
from .models import HomeError
from . import update_files as files, update_package as package, update_upstream as upstream

PAIR=('broker','zigbee')
PENDING={'stopping','snapshot','testing','committing','rolling_back','blocked'}

class Updates:
    def __init__(self,core,supervisor):
        self.core,self.supervisor=core,supervisor
        self.closed=Event();self.wake=Event();self.lock=Lock();self.worker=None;self.operation=None
        self.checked=None
        self.error='';self.block_commands=False
        record=self.record()
        if record.get('phase') in PENDING:
            self.block_commands=True;supervisor.maintenance.update(PAIR);self.operation='recover'

    def record(self):return self.core.store.runtime().get('upgrade',{})
    def settings(self):return self.core.store.config()['updates']
    def write(self,**fields):
        def apply(doc):doc.setdefault('upgrade',{}).update(fields)
        self.core.store.update_runtime(apply)

    def status(self):
        data=self.settings();record=self.record()
        installed=package.installed_release(data);operation=self.operation;checked=self.checked
        target=checked[1] if checked and checked[0]==installed else ''
        phase={'check':'checking','rollback':'rolling_back','recover':'rolling_back'}.get(operation,record.get('phase','idle'))
        return dict(configured=bool(data['root'] and data['active_slot']),
            supported=sys.platform=='linux' and platform.machine().lower() in {'x86_64','amd64'},
            target=target,phase=phase,
            busy=operation is not None,blocked=self.block_commands,
            error=self.error or (record.get('error','') if self.block_commands else ''),
            can_rollback=record.get('phase')=='committed',
            installed_release=installed,bundled_release=data['bundled_release'])

    def request(self,operation):
        if not isinstance(operation,str) or operation not in {'check','apply','rollback'}:raise HomeError('Неизвестная операция обновления')
        with self.lock:
            if self.closed.is_set() or self.core.stopping:raise HomeError('Home останавливается','STOPPING',503)
            if not self.worker or not self.worker.is_alive():raise HomeError('Менеджер обновлений не запущен','UNAVAILABLE',503)
            if self.operation or self.block_commands:raise HomeError('Обновление или восстановление уже выполняется','BUSY',409)
            data=self.settings();record=self.record()
            if operation=='rollback' and record.get('phase')!='committed':raise HomeError('Нет завершённого обновления для отката')
            if operation in {'check','apply'}:
                if sys.platform!='linux' or platform.machine().lower() not in {'x86_64','amd64'}:
                    raise HomeError('Обновление встроенных компонентов доступно на Linux x86_64')
                installed=package.installed_release(data)
                upstream.versions(installed)
                if operation=='apply' and (not self.checked or self.checked[0]!=installed or self.checked[1]==installed):
                    raise HomeError('Сначала проверьте наличие обновлений')
            self.operation=operation;self.wake.set()

    def start(self):
        self.worker=Thread(target=self._loop,name='homelan-updates',daemon=True);self.worker.start()
        self.wake.set()
    def stop(self):
        self.closed.set();self.wake.set()
        if self.worker:self.worker.join(timeout=8)

    def _loop(self):
        while not self.closed.is_set():
            self.wake.wait()
            self.wake.clear()
            if self.closed.is_set():break
            operation=None
            try:
                with self.lock:
                    operation=self.operation
                if operation=='check':
                    self.error='';self.checked=None
                    installed=package.installed_release(self.settings())
                    self.checked=(installed,upstream.latest(installed))
                elif operation:self.run(operation)
            except HomeError as error:self.error=str(error)
            except Exception:self.error='Не удалось прочитать состояние обновлений'
            finally:
                with self.lock:
                    if operation is not None and self.operation==operation:self.operation=None

    def _cancelled(self):return self.closed.is_set() or self.core.stopping
    def _checkpoint(self):
        if self._cancelled():files.failure('Операция остановлена вместе с Home')

    def _stop_pair(self,*,graceful=False):
        self.block_commands=True
        with self.supervisor.lock:
            self.supervisor.maintenance.update(PAIR)
            for name in reversed(PAIR):
                if not self.supervisor._stop(name,graceful=graceful):files.failure('Нет подтверждённой штатной остановки компонента')

    def _healthy(self,name):
        process=self.supervisor.processes.get(name)
        return bool(process and process.poll() is None and self.supervisor.health(name))

    def _launch(self,processes):
        data=self.settings();deadline=monotonic()+data['health_timeout']
        for name in PAIR:
            self._checkpoint()
            with self.supervisor.lock:
                self._checkpoint()
                if self.supervisor.closed.is_set():files.failure('Supervisor остановлен')
                if name in self.supervisor.processes:files.failure('Прежний процесс ещё не завершён')
                self.supervisor.config[name]=deepcopy(processes[name])
                self.supervisor.processes[name]=self.supervisor.factory(processes[name])
            while not self._healthy(name):
                self._checkpoint()
                if self.supervisor.processes[name].poll() is not None or monotonic()>=deadline:files.failure('Компонент не подтвердил готовность')
                self.closed.wait(.1)
        stable=None
        while True:
            self._checkpoint();now=monotonic()
            if all(self._healthy(name) for name in PAIR):
                if stable is None:stable=now
                if now-stable>=data['health_seconds']:return
            else:stable=None
            if now>=deadline:files.failure('Нет устойчивой готовности MQTT и Zigbee сети')
            self.closed.wait(.1)

    def _resume(self):
        with self.supervisor.lock:
            for name in PAIR:
                self.supervisor.retry.pop(name,None);self.supervisor.attempts.pop(name,None)
                self.supervisor.unhealthy.pop(name,None);self.supervisor.healthy_since.pop(name,None)
                self.supervisor.rows[name]=dict(state='starting',ready=False,error='')
            self.supervisor.maintenance.difference_update(PAIR)
        self.block_commands=False

    def _select(self,root,slot_name,processes):
        record=self.record()
        def apply(doc):
            data=doc['updates']
            if files.root_path(data['root'])!=root or data['active_slot'] not in {record['old_slot'],record['candidate_slot'],record.get('rollback_slot',''),record.get('restore_from','')}:
                files.failure('Deployment-конфиг изменился во время обновления')
            data['active_slot']=slot_name
            for name in PAIR:doc['supervisor'][name]=deepcopy(processes[name])
        update_named_config('homelan',apply)

    def _verify_snapshot(self,snapshot):
        path=files.child(snapshot,'checksums.json')
        if not path.is_file() or not 1<=path.stat().st_size<=16*1024**2:files.failure('Нет завершённого снимка')
        expected=load_json(path);actual={}
        for section in ('package','data'):
            for source,relative,_ in files.tree(snapshot/section)[0]:actual[section+'/'+relative.as_posix()]=files.sha(source)
        if actual!=expected:files.failure('Снимок повреждён: откат не запущен')

    def _copy_snapshot_section(self,old,destination,section):
        files.copy_tree(old/section,destination/section,self._cancelled)
        return {section+'/'+relative.as_posix():files.sha(source)
                for source,relative,_ in files.tree(destination/section)[0]}

    def _rollback(self):
        record=self.record();root=files.root_path(record['root']);policy=self.settings()
        if files.root_path(policy['root'])!=root or policy['active_slot'] not in {record['old_slot'],record['candidate_slot'],record.get('rollback_slot',''),record.get('restore_from','')}:
            files.failure('Deployment-конфиг изменился: автоматический откат заблокирован')
        self.write(phase='rolling_back',restore_from=policy['active_slot'])
        self._stop_pair();files.no_running_slots(root);self._checkpoint()
        if record['snapshot_ready']:
            snapshot=files.child(root,'snapshots/'+record['id']);self._verify_snapshot(snapshot)
            name='rollback-'+uuid4().hex;destination=files.slot(root,name)
            for section in ('package','data'):files.copy_tree(snapshot/section,destination/section,self._cancelled)
            self.write(rollback_slot=name)
        else:
            name=record['old_slot'];destination=files.slot(root,name)
        processes=package.processes(destination)
        self._select(root,name,processes);self._launch(processes)
        self.checked=None
        self.write(phase='rolled_back',retry_after=0)
        self._resume();log_event('homelan','UPDATE_ROLLED_BACK','transaction='+record['id'])

    def _apply(self):
        policy=self.settings()
        root=files.root_path(policy['root']);old=files.slot(root,policy['active_slot'])
        old_manifest=package.manifest(old/'package');current=package.processes(old,old_manifest)
        configured=self.core.store.config()['supervisor']
        if any(configured[name]!=current[name] or self.supervisor.config[name]!=configured[name] for name in PAIR):files.failure('Обновлять можно только собственный согласованный deployment')
        if not all(self._healthy(name) for name in PAIR):files.failure('Сначала нужна работающая связка MQTT и Zigbee')
        if any(not getattr(self.supervisor.processes[name],'supports_graceful_stop',True) for name in PAIR):
            files.failure('Для обновлений нужен штатный stop компонентов; Windows-канал ещё не установлен')
        installed=old_manifest['id'];checked=self.checked
        if not checked or checked[0]!=installed or checked[1]==installed:files.failure('Сначала проверьте наличие обновлений')
        target=checked[1]
        identity=uuid4().hex;candidate='candidate-'+identity;next_dir=files.slot(root,candidate)
        previous=self.record()
        record=dict(id=identity,boot_id=self.core.boot_id,phase='preparing',root=str(root),old_slot=policy['active_slot'],
            candidate_slot=candidate,target=target,snapshot_ready=False,rollback_slot='',error='',retry_after=0,
            previous={k:previous[k] for k in ('id','old_slot','candidate_slot','target') if k in previous})
        downloads=files.child(root,'downloads');downloads.mkdir(exist_ok=True)
        files.space(downloads,768*1024**2)
        snapshot=files.child(root,'snapshots/'+identity)
        with TemporaryDirectory(prefix='upstream-',dir=downloads) as directory:
            stage=Path(directory);slot=stage/'slot'
            archive=upstream.build(stage,installed,target,self._checkpoint)
            package.unpack(archive,slot/'package',self._cancelled)
            candidate_manifest=package.manifest(slot/'package')
            if candidate_manifest['id']!=target or installed not in candidate_manifest['compatible_from']:
                files.failure('Пакет несовместим с текущей версией')
            from deployment.install_bundle import verify_versions
            verify_versions(slot,upstream.versions(target))
            size=sum(files.tree(old/section)[1] for section in ('package','data'))
            files.space(root,size*3)
            # Остановка процессов требуется только для изменяемых данных сети.
            staged_snapshot=stage/'snapshot'
            checksums=self._copy_snapshot_section(old,staged_snapshot,'package')
            self._checkpoint()
            if self.settings()!=policy:files.failure('Настройки обновления изменились')
            snapshot.parent.mkdir(exist_ok=True)
            staged_snapshot.rename(snapshot)
            slot.rename(next_dir)
        self._checkpoint()
        if self.settings()!=policy:files.failure('Настройки обновления изменились')
        self.core.store.update_runtime(lambda doc:doc.update(upgrade=record))
        self.write(phase='stopping')
        try:self._stop_pair(graceful=True)
        except HomeError:
            self.write(phase='failed');self._resume();raise
        files.no_running_slots(root)
        self.write(phase='snapshot')
        checksums.update(self._copy_snapshot_section(old,snapshot,'data'))
        save_json(snapshot/'checksums.json',checksums)
        self.write(snapshot_ready=True)
        files.copy_tree(snapshot/'data',next_dir/'data',self._cancelled)
        self.write(phase='testing');candidate_processes=package.processes(next_dir,candidate_manifest)
        self._launch(candidate_processes)
        self.write(phase='committing');self._select(root,candidate,candidate_processes)
        self.write(phase='committed',error='',retry_after=0);self._resume()
        self.checked=(target,target)
        log_event('homelan','UPDATE_COMMITTED','transaction='+identity+' release='+target)

    def run(self,operation):
        self.error=''
        with json_file_lock(CONFIG_DIR/'homelan-upgrade-owner'):
            initial=self.record().get('id')
            try:
                if operation=='apply':self._apply()
                else:self._rollback()
            except Exception as error:
                log_event('homelan','UPDATE_FAILED','operation='+str(operation)+' exception='+type(error).__name__+' level=ERROR')
                message=str(error) if isinstance(error,HomeError) else 'Ошибка файлов, пакета или запуска компонентов'
                self.error=message;record=self.record()
                if not record or operation=='apply' and record.get('id')==initial:return
                try:
                    self.write(error=message,retry_after=0)
                    if self._cancelled():
                        # Журнал переживает остановку и отключение питания. При старте сначала выполняем откат, затем штатный запуск.
                        if record['phase']=='preparing':self.write(phase='failed')
                        return
                    if record['phase'] in PENDING or operation!='apply':
                        try:self._rollback()
                        except Exception:
                            self._stop_pair();self.write(phase='blocked',error='Откат не завершён; компоненты оставлены остановленными')
                    else:self.write(phase='failed')
                except Exception:
                    self.block_commands=True;self.supervisor.maintenance.update(PAIR)
                    self.error='Ошибка сохранения журнала; компоненты заблокированы до восстановления'
