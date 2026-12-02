"""Останавливаем только дочерние процессы, созданные здесь. Поиск по порту и имени не используется."""
import os
from pathlib import Path
import signal
import subprocess
import psutil
from .process_environment import component_environment
from .process_output import StderrTail


class OwnedProcess:
    def __init__(self,settings):
        executable=Path(settings['executable'])
        cwd=Path(settings['cwd'])
        # Пути установки задаются явно и должны быть локальными. Поиск в PATH и командные строки оболочки не используются.
        for path in (executable,cwd):
            if not path.is_absolute() or str(path).startswith(('\\\\','//')):
                raise ValueError('Expected absolute local deployment path')
            if os.name=='nt' and psutil.disk_partitions(all=True):
                mounts=[p for p in psutil.disk_partitions(all=True) if path.drive.lower()==Path(p.mountpoint).drive.lower()]
                if any('remote' in p.opts for p in mounts):raise ValueError('Network deployment path is not allowed')
        if executable.suffix.lower() in {'.bat','.cmd','.ps1','.sh'}:
            raise ValueError('Use a native executable with an explicit argument list')
        if not executable.is_file() or not cwd.is_dir():raise ValueError('Deployment files are missing')
        options=dict(cwd=str(cwd),stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,bufsize=0,shell=False,close_fds=True)
        options['env']=component_environment(settings.get('environment'),executable=executable)
        if os.name=='nt':options['creationflags']=subprocess.CREATE_NO_WINDOW
        else:options['start_new_session']=True
        self.job=None
        if os.name=='nt':
            from .windows_job import Job
            self.job=Job()
        try:
            self.process=subprocess.Popen([str(executable),*settings['arguments']],**options)
            self.stderr=StderrTail(self.process.stderr)
            if self.job:self.job.assign(self.process)
        except Exception:
            if self.job:self.job.close()
            if hasattr(self,'process'):
                self.process.kill();self.process.wait(timeout=2)
                if hasattr(self,'stderr'):self.stderr.finish()
                elif self.process.stderr:self.process.stderr.close()
            raise
        try:
            self.identity=psutil.Process(self.process.pid)
            self.birth=self.identity.create_time()
        except psutil.NoSuchProcess:
            self.identity=None;self.birth=None
        self.children={}
        self.closed=False

    @property
    def pid(self):return self.process.pid

    @property
    def supports_graceful_stop(self):return os.name!='nt'

    def poll(self):
        # Запоминаем дочерние процессы, пока родитель жив. После сбоя запись родителя может исчезнуть.
        if self.process.poll() is None and self.identity is not None:
            try:
                for child in self.identity.children(recursive=True):
                    self.children[(child.pid,child.create_time())]=child
            except psutil.Error:pass
        return self.process.poll()

    def stderr_tail(self):
        if self.process.poll() is not None:self.stderr.finish()
        return self.stderr.snapshot()

    def stop_gracefully(self):
        """Перед обновлением нужен подтверждённый останов процесса записи. Принудительное завершение не гарантирует согласованный снимок."""
        if os.name=='nt':return False # Для компонента не установлен отдельный способ штатной остановки.
        self.poll()
        if self.process.poll() is not None:return False
        try:
            os.killpg(self.pid,signal.SIGTERM)
            self.process.wait(timeout=15)
            live=[]
            for child in self.children.values():
                try:
                    if child.is_running() and child.status()!=psutil.STATUS_ZOMBIE:live.append(child)
                except psutil.NoSuchProcess:pass
            if live:return False
            self.stderr.finish()
            self.closed=True;return self.process.returncode==0
        except (OSError,subprocess.TimeoutExpired):return False

    def stop(self):
        if self.closed:return True
        self.poll()
        children=list(self.children.values())
        try:
            if self.identity and self.identity.is_running() and self.identity.create_time()==self.birth:
                children.extend(self.identity.children(recursive=True))
                children.append(self.identity)
        except psutil.Error:pass
        unique={}
        for process in children:
            try:unique[(process.pid,process.create_time())]=process
            except psutil.Error:pass
        children=list(unique.values())
        if os.name!='nt':
            # Этот объект создал сессию, включая дочерние процессы, перепривязанные после сбоя.
            try:os.killpg(self.pid,signal.SIGTERM)
            except ProcessLookupError:pass
        for process in reversed(children):
            try:process.terminate()
            except psutil.Error:pass
        _,remaining=psutil.wait_procs(children,timeout=.6)
        job_stopped=self.job.close() if self.job else True
        if os.name!='nt':
            try:os.killpg(self.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        for process in remaining:
            try:process.kill()
            except psutil.Error:pass
        _,remaining=psutil.wait_procs(remaining,timeout=.6)
        try:self.process.wait(timeout=.2)
        except subprocess.TimeoutExpired:pass
        self.closed=job_stopped and not remaining and self.process.poll() is not None
        if self.closed:self.stderr.finish()
        return self.closed
