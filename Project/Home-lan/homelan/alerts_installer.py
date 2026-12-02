"""Явные задания установки по SSH. Реквизиты SSH существуют только в памяти обработчика."""
import base64
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import tarfile
from threading import Lock,Thread
from time import monotonic
from uuid import uuid4
from . import alerts_config as config
from .alerts_crypto import provision,fingerprint
from .alerts_transport import connect
from .models import HomeError

logging.getLogger('paramiko').setLevel(logging.CRITICAL)

def ssh_fingerprint(key):
    return 'SHA256:'+base64.b64encode(hashlib.sha256(key.asbytes()).digest()).decode().rstrip('=')

def ssh_port(value):
    if type(value) is not int or not 1<=value<=65535:raise HomeError('Некорректный SSH-порт')
    return value

def probe(server,port):
    import paramiko
    transport=None
    sock=connect(server['host'],ssh_port(port))
    try:
        transport=paramiko.Transport(sock);transport.start_client(timeout=8)
        return ssh_fingerprint(transport.get_remote_server_key())
    except Exception:raise HomeError('Не удалось получить SSH-ключ VPS') from None
    finally:
        if transport:transport.close()
        sock.close()

def package():
    path=config.ARCHIVE
    if not path.is_file() or path.stat().st_size>8*1024*1024:raise HomeError('Архив шунта не найден в Offline')
    data=path.read_bytes()
    try:
        digest=path.with_name(path.name+'.sha256').read_text().split()[0]
        if hashlib.sha256(data).hexdigest()!=digest:raise ValueError
        with tarfile.open(fileobj=io.BytesIO(data),mode='r:gz') as archive:
            markers=[m for m in archive.getmembers() if re.fullmatch(r'homelan-alerts/V_[0-9]{1,6}(?:_[0-9]{1,6}){1,3}',m.name)]
            if len(markers)!=1 or not markers[0].isfile():raise ValueError
            version=markers[0].name.split('/')[-1]
    except (ValueError,OSError,IndexError,tarfile.TarError):raise HomeError('Повреждён архив шунта или его SHA-256') from None
    return data,version

class Installer:
    def __init__(self,core):self.core=core;self.lock=Lock();self.jobs={};self.active=set()

    def get(self,identity):
        with self.lock:
            row=self.jobs.get(identity)
            if not row:raise HomeError('Задание SSH не найдено','NOT_FOUND',404)
            return {k:v for k,v in row.items() if k!='created'}

    def busy(self,server):
        with self.lock:return server in self.active

    def start(self,server,data,allowed):
        archive,version=package()
        return self._start(server,data,allowed,'install',archive,version)

    def remove(self,server,data,allowed):
        return self._start(server,data,allowed,'remove')

    def _start(self,server,data,allowed,operation,archive=None,version=None):
        expected={'ssh_port','username','password','fingerprint'}
        if not isinstance(data,dict) or set(data)!=expected:raise HomeError('Укажите SSH-доступ и подтвердите ключ VPS')
        ssh_port(data['ssh_port'])
        if (not isinstance(data['username'],str) or not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',data['username'])
                or not isinstance(data['password'],str) or not 1<=len(data['password'])<=1024
                or not isinstance(data['fingerprint'],str) or not re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}',data['fingerprint'])):
            raise HomeError('Проверьте SSH-доступ и отпечаток')
        if self.core.stopping or not allowed():raise HomeError('Операция отменена: нет доступа','FORBIDDEN',403)
        identity=uuid4().hex
        with self.lock:
            self.jobs={key:row for key,row in self.jobs.items() if monotonic()-row['created']<600 or row['status']=='running'}
            if len(self.active)>=2 or len(self.jobs)>=32 or server['id'] in self.active:raise HomeError('Операция с VPS уже выполняется','BUSY',409)
            self.active.add(server['id'])
            self.jobs[identity]={'id':identity,'server_id':server['id'],'operation':operation,'status':'running','message':'Подключение SSH','created':monotonic()}
        credentials=dict(data)
        def work():
            try:
                self._state(identity,'running','Проверка SSH и '+('удаление · до 5 минут' if operation=='remove' else 'установка · до 10 минут'))
                if operation=='remove':self.uninstall(server,credentials,allowed)
                else:self.install(server,credentials,archive,version,allowed)
                self._state(identity,'done','Шунт и подключение удалены' if operation=='remove' else 'Установлено · '+version)
            except HomeError as error:self._state(identity,'failed',str(error))
            except Exception:self._state(identity,'failed','Удаление не завершено. Подключение сохранено; проверьте SSH и root / sudo без пароля' if operation=='remove'
                                         else 'Установка не завершена. Проверьте SSH, sudo и интернет VPS')
            finally:
                credentials.clear()
                with self.lock:self.active.discard(server['id'])
        try:Thread(target=work,name='home-alert-'+operation,daemon=True).start()
        except Exception:
            credentials.clear()
            with self.lock:self.active.discard(server['id']);self.jobs.pop(identity,None)
            raise HomeError('Не удалось начать операцию с VPS') from None
        return self.get(identity)

    def _state(self,identity,status,message):
        with self.lock:self.jobs[identity].update(status=status,message=message)

    def install(self,server,credentials,archive,version,allowed):
        import paramiko
        import shlex
        if not allowed() or self.core.stopping:raise HomeError('Установка отменена: нет доступа')
        sock=connect(server['host'],credentials['ssh_port']);transport=None;sftp=None;remote=''
        try:
            transport=paramiko.Transport(sock);transport.start_client(timeout=8)
            actual=ssh_fingerprint(transport.get_remote_server_key())
            if actual!=credentials['fingerprint'] or server['ssh_fingerprint'] and actual!=server['ssh_fingerprint']:
                raise HomeError('SSH-ключ изменился или не совпадает с подтверждённым')
            transport.auth_password(credentials['username'],credentials.pop('password'),fallback=False)
            if not transport.is_authenticated():raise HomeError('SSH не авторизован')
            transport.set_keepalive(15)
            latest=config.get(server['id'])
            if latest!=server:raise HomeError('Настройки VPS изменились; повторите установку')
            if not server['ca']:
                config.update(server['id'],provision(server['host'])|{'ssh_fingerprint':actual})
                server=config.get(server['id'])
            else:config.update(server['id'],{'ssh_fingerprint':actual})
            sftp=paramiko.SFTPClient.from_transport(transport)
            remote='/tmp/homelan-alerts-'+uuid4().hex
            sftp.mkdir(remote,mode=0o700)
            access={role:[fingerprint(server[role+'_cert'])] for role in ('ingest','reader','manage')}
            payload={key:server[key] for key in ('ca','server_cert','server_key','port')}
            payload['listen']='::' if ':' in server['host'] else '0.0.0.0'
            payload['access']=access
            files={'package.tar.gz':archive,'identity.json':json.dumps(payload).encode(),
                   'install.py':Path(__file__).with_name('alerts_remote_install.py').read_bytes()}
            for name,content in files.items():
                with sftp.open(remote+'/'+name,'wx') as output:output.write(content)
                sftp.chmod(remote+'/'+name,0o600)
            if not allowed() or self.core.stopping:raise HomeError('Установка отменена: нет доступа')
            prefix='' if credentials['username']=='root' else 'sudo -n '
            channel=transport.open_session(timeout=8)
            command=prefix+'python3 '+shlex.quote(remote+'/install.py')+' '+shlex.quote(remote)
            channel.exec_command(command);deadline=monotonic()+600
            while not channel.exit_status_ready():
                if monotonic()>deadline:raise HomeError('Истекло время установки; SSH-пароль удалён из памяти задания')
                if channel.recv_ready():channel.recv(4096)
                if channel.recv_stderr_ready():channel.recv_stderr(4096)
                import time;time.sleep(.1)
            if channel.recv_exit_status()!=0:raise HomeError('Установка на VPS не завершена; проверьте root / sudo без пароля, пакеты и firewall')
            if not allowed() or self.core.stopping:raise HomeError('Установка завершена; проверка отменена')
            from .alerts_transport import request
            actual_version=request(server,'GET','/v1/health')
            if actual_version!=version:raise HomeError('VPS запустил другую версию; отправка пока выключена')
            config.update(server['id'],{'installed':True,'enabled':True})
        finally:
            if sftp:
                if remote:
                    for name in ('package.tar.gz','identity.json','install.py'):
                        try:sftp.remove(remote+'/'+name)
                        except Exception:pass
                    try:sftp.rmdir(remote)
                    except Exception:pass
                try:sftp.close()
                except Exception:pass
            if transport:transport.close()
            sock.close()

    def uninstall(self,server,credentials,allowed):
        import paramiko
        import shlex
        if not allowed() or self.core.stopping:raise HomeError('Удаление отменено: нет доступа')
        sock=connect(server['host'],credentials['ssh_port']);transport=None;sftp=None;remote=''
        try:
            transport=paramiko.Transport(sock);transport.start_client(timeout=8)
            actual=ssh_fingerprint(transport.get_remote_server_key())
            if actual!=credentials['fingerprint'] or server['ssh_fingerprint'] and actual!=server['ssh_fingerprint']:
                raise HomeError('SSH-ключ изменился или не совпадает с подтверждённым')
            transport.auth_password(credentials['username'],credentials.pop('password'),fallback=False)
            if not transport.is_authenticated():raise HomeError('SSH не авторизован')
            transport.set_keepalive(15)
            if config.get(server['id'])!=server:raise HomeError('Настройки VPS изменились; повторите удаление')
            if not server['server_cert']:raise HomeError('Нет сертификата установленного шунта; удаление с VPS отменено')
            if not allowed() or self.core.stopping:raise HomeError('Удаление отменено: нет доступа')
            config.update(server['id'],{'enabled':False})
            sftp=paramiko.SFTPClient.from_transport(transport)
            remote='/tmp/homelan-alerts-'+uuid4().hex;sftp.mkdir(remote,mode=0o700)
            payload={'certificate_sha256':fingerprint(server['server_cert']),'port':server['port']}
            for name,content in {'identity.json':json.dumps(payload).encode(),
                    'remove.py':Path(__file__).with_name('alerts_remote_remove.py').read_bytes()}.items():
                with sftp.open(remote+'/'+name,'wx') as output:output.write(content)
                sftp.chmod(remote+'/'+name,0o600)
            if not allowed() or self.core.stopping:raise HomeError('Удаление отменено; отправка на VPS выключена')
            prefix='' if credentials['username']=='root' else 'sudo -n '
            channel=transport.open_session(timeout=8)
            channel.exec_command(prefix+'python3 -B '+shlex.quote(remote+'/remove.py')+' '+shlex.quote(remote))
            deadline=monotonic()+300;output=bytearray()
            while not channel.exit_status_ready():
                if monotonic()>deadline:raise HomeError('Истекло время удаления. Подключение сохранено, отправка выключена; повторите удаление')
                if channel.recv_ready():
                    chunk=channel.recv(4096)
                    if len(output)<8192:output.extend(chunk[:8192-len(output)])
                if channel.recv_stderr_ready():channel.recv_stderr(4096)
                import time;time.sleep(.1)
            code=channel.recv_exit_status()
            while channel.recv_ready():
                if monotonic()>deadline or len(output)>=8192:raise HomeError('Неверное подтверждение удаления. Подключение сохранено, отправка выключена')
                chunk=channel.recv(4096)
                if not chunk:break
                if len(output)<8192:output.extend(chunk[:8192-len(output)])
            text=output.decode('ascii',errors='replace').splitlines()
            if code!=0 or text!=['HOMELAN_REMOVED_V1']:
                reasons={'identity':'Сертификат VPS не совпал или не удалось подтвердить установку',
                    'unsafe_path':'На VPS обнаружен неподходящий путь или ссылка',
                    'mounted_path':'В папке шунта обнаружена точка монтирования',
                    'account':'Учётка или группа шунта используется нештатно',
                    'account_busy':'Под учёткой шунта остались процессы',
                    'unit':'Служба VPS отличается от установленной HomeLAN',
                    'root':'Нужен root или sudo без пароля','remaining':'Удаление не подтверждено полностью'}
                reasons['busy']='На VPS уже выполняется удаление; дождитесь завершения и повторите'
                reason=next((reasons[line.partition(':')[2]] for line in text if line.startswith('REMOVE_FAILED:') and line.partition(':')[2] in reasons),
                            'Удаление на VPS не завершено; проверьте SSH и root / sudo без пароля')
                raise HomeError(reason+'. Подключение сохранено, отправка выключена')
            if not allowed():raise HomeError('Шунт удалён с VPS, но доступ отозван; подключение сохранено')
            latest=config.get(server['id'])
            if (latest['host'],latest['port'],latest['server_cert'])!=(server['host'],server['port'],server['server_cert']):
                raise HomeError('Шунт удалён с VPS, но настройки HomeLAN изменились; подключение сохранено')
            self.core.alerts.outbox.cancel(server['id'])
            config.remove(server['id'])
        finally:
            if sftp:
                if remote:
                    for name in ('identity.json','remove.py'):
                        try:sftp.remove(remote+'/'+name)
                        except Exception:pass
                    try:sftp.rmdir(remote)
                    except Exception:pass
                try:sftp.close()
                except Exception:pass
            if transport:transport.close()
            sock.close()
