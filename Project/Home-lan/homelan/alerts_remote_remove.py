"""Фиксированное удаление через SSH без произвольных путей, команд оболочки или удаления пакетов."""
import grp
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import shlex
import ssl
import stat
import subprocess
import sys
from uuid import uuid4

ACCOUNT='homelan-alerts'
UNITS=('homelan-alerts.service','homelan-alerts-firewall.service')
JOURNAL_UNITS=('systemd-journald@homelan-alerts.socket','systemd-journald@homelan-alerts.service')
RECEIPT='/var/lib/homelan-alerts-removal.json'
LOCK='/run/lock/homelan-alerts-removal.lock'
ROOTS=('/opt/homelan-alerts','/opt/homelan-alerts.next','/etc/homelan-alerts','/var/lib/homelan-alerts',
       '/etc/systemd/journald@homelan-alerts.conf.d')
UNIT_PATHS=tuple('/etc/systemd/system/'+name for name in UNITS)
BACKUP=re.compile(r'/opt/homelan-alerts\.(?:backup|failed)-[a-f0-9]{32}\Z')
JOURNAL=re.compile(r'/(?:var|run)/log/journal/[a-f0-9]{32}\.homelan-alerts\Z')


class RemovalError(Exception):
    def __init__(self,code):self.code=code;super().__init__(code)


def command(*args):
    return subprocess.run(args,capture_output=True,text=True,timeout=45,check=False,env=os.environ|{'LC_ALL':'C'})


class Removal:
    def __init__(self,settings,*,base=Path('/'),runner=command):
        self.base=Path(base).absolute();self.run=runner
        self.fingerprint=settings.get('certificate_sha256','');self.port=settings.get('port')
        if not re.fullmatch(r'[a-f0-9]{64}',self.fingerprint) or type(self.port) is not int or not 1<=self.port<=65535:
            raise RemovalError('identity')
        self.paths=[];self.receipt=False

    def path(self,value):return self.base/value.lstrip('/')

    def allowed(self,value):return value in ROOTS+UNIT_PATHS or bool(BACKUP.fullmatch(value) or JOURNAL.fullmatch(value))

    def safe(self,value):
        if not self.allowed(value) and value not in (RECEIPT,LOCK):raise RemovalError('unsafe_path')
        target=self.path(value)
        for part in (target,*target.parents):
            if part.is_symlink():raise RemovalError('unsafe_path')
            if part==self.base:break
        mounts=self.path('/proc/self/mountinfo')
        if mounts.is_file():
            for line in mounts.read_text().splitlines():
                fields=line.split()
                if len(fields)<5:continue
                mount=Path(re.sub(r'\\([0-7]{3})',lambda m:chr(int(m[1],8)),fields[4]))
                mapped=self.path(str(mount))
                if mapped==target or target in mapped.parents:raise RemovalError('mounted_path')
        return target

    def call(self,*args):
        result=self.run(*args)
        if result.returncode:raise RemovalError('command')
        return result.stdout

    def lookup(self):
        try:user=pwd.getpwnam(ACCOUNT)
        except KeyError:user=None
        try:group=grp.getgrnam(ACCOUNT)
        except KeyError:group=None
        if user and (user.pw_uid==0 or user.pw_gid==0 or user.pw_shell not in ('/sbin/nologin','/usr/sbin/nologin')
                or group and user.pw_gid!=group.gr_gid
                or any(u.pw_name!=ACCOUNT and u.pw_uid==user.pw_uid for u in pwd.getpwall())):
            raise RemovalError('account')
        if group and (group.gr_gid==0 or any(name!=ACCOUNT for name in group.gr_mem)
                or any(u.pw_name!=ACCOUNT and u.pw_gid==group.gr_gid for u in pwd.getpwall())):
            raise RemovalError('account')
        return user,group

    def prepare(self):
        receipt=self.safe(RECEIPT)
        if receipt.exists():
            meta=receipt.stat()
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o077:raise RemovalError('identity')
            data=json.loads(receipt.read_text())
            if data.get('certificate_sha256')!=self.fingerprint or not isinstance(data.get('paths'),list):raise RemovalError('identity')
            self.paths=data['paths'];self.port=data['port'];self.receipt=True
            if type(self.port) is not int or not 1<=self.port<=65535 or len(self.paths)>128:raise RemovalError('identity')
        else:
            self.paths=[value for value in ROOTS+UNIT_PATHS if self.path(value).exists() or self.path(value).is_symlink()]
            opt=self.path('/opt')
            if opt.is_dir():self.paths.extend('/opt/'+p.name for p in opt.iterdir() if BACKUP.fullmatch('/opt/'+p.name))
            for parent in ('/var/log/journal','/run/log/journal'):
                folder=self.path(parent)
                if folder.is_dir():self.paths.extend(parent+'/'+p.name for p in folder.iterdir() if JOURNAL.fullmatch(parent+'/'+p.name))
            cert=self.path('/etc/homelan-alerts/server.crt')
            self.safe('/etc/homelan-alerts')
            if cert.is_symlink():raise RemovalError('unsafe_path')
            if cert.is_file():
                digest=hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
                if digest!=self.fingerprint:raise RemovalError('identity')
            else:
                user,group=self.lookup()
                if self.paths or user or group or self.table_exists():raise RemovalError('identity')
                if any(self.loaded(unit) for unit in UNITS):raise RemovalError('identity')
                return False
        for value in self.paths:
            self.safe(value)
            if not self.receipt and (value.startswith('/opt/')) and self.path(value).exists():
                if not (self.path(value)/'alerts_server.py').is_file() and any(self.path(value).iterdir()):raise RemovalError('unsafe_path')
        self.lookup()
        for value in UNIT_PATHS:
            unit=self.safe(value)
            if not unit.is_file():continue
            text=unit.read_text()
            expected='/opt/homelan-alerts/alerts_server.py' if value.endswith('/homelan-alerts.service') else '/etc/homelan-alerts/apply-firewall.py'
            if expected not in text or re.search(r'^Exec(?:Stop|StopPost|StartPre|StartPost)=',text,re.M):raise RemovalError('unit')
            if value.endswith('/homelan-alerts.service'):
                match=re.search(r'--port ([0-9]{1,5})(?:\s|$)',text)
                if not match or not 1<=int(match[1])<=65535:raise RemovalError('unit')
                self.port=int(match[1])
        # При неизвестной загруженной службе прекращаем работу до команды остановки.
        for unit in UNITS:
            if self.loaded(unit):
                fragment=self.call('systemctl','show','--property=FragmentPath','--value',unit).strip()
                if fragment!='/etc/systemd/system/'+unit:raise RemovalError('unit')
        if not self.receipt:
            receipt.parent.mkdir(parents=True,exist_ok=True)
            data={'certificate_sha256':self.fingerprint,'port':self.port,'paths':self.paths}
            with receipt.open('x') as out:os.chmod(receipt,0o600);json.dump(data,out)
        return True

    def loaded(self,unit):
        result=self.run('systemctl','show','--property=LoadState','--value',unit)
        state=result.stdout.strip()
        if state=='not-found':return False
        if result.returncode or not state:raise RemovalError('command')
        return True

    def table_exists(self):
        result=self.run('nft','list','table','inet','homelan_alerts')
        if result.returncode==0:return True
        if result.returncode==1 and ('No such file or directory' in result.stderr or 'does not exist' in result.stderr):return False
        raise RemovalError('command')

    def remove_ufw(self):
        # Удаляем только точные правила с меткой нашего установщика. Общие разрешения порта сохраняем.
        if not shutil.which('ufw'):return
        result=self.run('ufw','show','added')
        if result.returncode:raise RemovalError('command')
        expected=['ufw','allow',str(self.port)+'/tcp','comment','HomeLAN Alerts']
        found=False
        for line in result.stdout.splitlines():
            if shlex.split(line)==expected:found=True
        if found:self.call('ufw','--force','delete',*expected[1:])
        remaining=self.run('ufw','show','added')
        if remaining.returncode or any(shlex.split(line)==expected for line in remaining.stdout.splitlines()):raise RemovalError('command')

    def processes(self,uid):
        proc=self.path('/proc')
        if not proc.is_dir():raise RemovalError('account')
        for entry in proc.iterdir():
            if not entry.name.isdigit():continue
            try:text=(entry/'status').read_text()
            except FileNotFoundError:continue
            match=re.search(r'^Uid:\s+(\d+)',text,re.M)
            if match and int(match[1])==uid:raise RemovalError('account_busy')

    def execute(self):
        lock=self.safe(LOCK);lock.parent.mkdir(parents=True,exist_ok=True)
        descriptor=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        success=False
        try:
            meta=os.fstat(descriptor)
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid!=0 or meta.st_mode&0o077:raise RemovalError('unsafe_path')
            try:fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:raise RemovalError('busy') from None
            self._execute();success=True
        finally:
            if success:lock.unlink(missing_ok=True)
            os.close(descriptor)

    def _execute(self):
        if not self.prepare():return
        for unit in UNITS:
            if self.loaded(unit):self.call('systemctl','disable','--now',unit)
        for unit in JOURNAL_UNITS:
            if self.loaded(unit):self.call('systemctl','stop',unit)
        if self.table_exists():self.call('nft','delete','table','inet','homelan_alerts')
        self.remove_ufw()
        user,group=self.lookup()
        if user:
            self.processes(user.pw_uid)
            self.call('userdel','--',ACCOUNT)
        try:group=grp.getgrnam(ACCOUNT)
        except KeyError:group=None
        if group:self.call('groupdel','--',ACCOUNT)
        # Сохраняем учётные данные до конца. Запись установщика от root позволяет безопасно повторить удаление.
        for value in sorted(self.paths,key=lambda p:p=='/etc/homelan-alerts'):
            path=self.safe(value)
            if path.is_dir():
                if not shutil.rmtree.avoids_symlink_attacks:raise RemovalError('unsafe_path')
                shutil.rmtree(path)
            elif path.exists():path.unlink()
        self.call('systemctl','daemon-reload')
        for unit in UNITS:
            result=self.run('systemctl','is-active','--quiet',unit)
            if result.returncode not in (3,4):raise RemovalError('remaining')
        if any(self.path(value).exists() or self.path(value).is_symlink() for value in self.paths) or self.table_exists():raise RemovalError('remaining')
        if any(self.lookup()):raise RemovalError('remaining')
        self.safe(RECEIPT).unlink()


def main():
    if os.geteuid()!=0:raise RemovalError('root')
    stage=Path(sys.argv[1])
    if not re.fullmatch(r'/tmp/homelan-alerts-[a-f0-9]{32}',str(stage)) or stage.is_symlink():raise RemovalError('unsafe_path')
    os.umask(0o077)
    Removal(json.loads((stage/'identity.json').read_text())).execute()
    print('HOMELAN_REMOVED_V1',flush=True)


if __name__=='__main__':
    try:main()
    except RemovalError as error:print('REMOVE_FAILED:'+error.code,flush=True);sys.exit(1)
    except Exception:print('REMOVE_FAILED:internal',flush=True);sys.exit(1)
