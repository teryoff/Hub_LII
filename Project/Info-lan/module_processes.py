"""Статистика серверных процессов настроенных модулей Hub по запросу."""
from collections import defaultdict, deque
from dataclasses import dataclass
import os
from pathlib import Path
import sys
from threading import Lock
from time import monotonic, time

from flask import g, jsonify
import psutil

from account_auth import ADMIN_ONLY_SERVICES
from common_config import PROJECT_ROOT, get_site_project_path, get_site_startup_files, load_sites
from process_entry import startup_script


@dataclass(frozen=True)
class ProcessInfo:
    process: psutil.Process
    parent_pid: int
    started_at: float
    state: str
    script: str | None


@dataclass(frozen=True)
class Counters:
    cpu_seconds: float
    rss_bytes: int
    threads: int
    read_bytes: int | None
    write_bytes: int | None
    wait_seconds: float | None


def configured_processes(sites):
    modules = {'hub': 'Hub'}
    scripts = {os.path.normcase(str((PROJECT_ROOT / 'Hub-lan/server.py').resolve())): 'hub'}
    for site in sites:
        identity = site['id']
        path = get_site_project_path(site)
        if path is None or identity == 'hub':
            continue
        modules[identity] = site.get('name') or site.get('title') or identity
        directory = path.parent if path.suffix.lower() == '.py' else path
        for entry in get_site_startup_files(site):
            scripts.setdefault(os.path.normcase(str((directory / entry).resolve())), identity)
    return modules, scripts


def local_processes():
    uid = os.geteuid()
    for pid in psutil.pids():
        try:
            process = psutil.Process(pid)
            with process.oneshot():
                if process.uids().effective != uid:
                    continue
                state = process.status()
                if state in {psutil.STATUS_ZOMBIE, psutil.STATUS_DEAD}:
                    continue
                yield ProcessInfo(process, process.ppid(), process.create_time(), state, startup_script(process))
        except psutil.Error:
            continue


def process_groups(processes, scripts):
    children = defaultdict(list)
    roots = {}
    owners = {}
    for pid, row in processes.items():
        parent = processes.get(row.parent_pid)
        if parent and parent.started_at <= row.started_at:
            children[row.parent_pid].append(pid)
        if row.script in scripts:
            roots[pid] = owners[pid] = scripts[row.script]
    queue = deque(roots)
    groups = defaultdict(list)
    while queue:
        pid = queue.popleft()
        owner = owners[pid]
        groups[owner].append((pid, processes[pid], pid in roots))
        for child in children[pid]:
            if child not in owners:
                owners[child] = owner
                queue.append(child)
    return groups


def read_cpu_wait(pid, proc=Path('/proc')):
    """Суммарное время ожидания планировщика для текущих потоков, в секундах."""
    waits = []
    try:
        for thread in (proc / str(pid) / 'task').iterdir():
            try:
                waits.append(int((thread / 'schedstat').read_text().split()[1]))
            except (OSError, ValueError, IndexError):
                continue
    except OSError:
        return None
    return sum(waits) / 1e9 if waits else None


def schedstats_enabled():
    try:
        return Path('/proc/sys/kernel/sched_schedstats').read_text().strip() == '1'
    except OSError:
        return False


def read_counters(process, measure_wait):
    with process.oneshot():
        cpu = process.cpu_times()
        rss = process.memory_info().rss
        threads = process.num_threads()
        try:
            io = process.io_counters()
        except psutil.AccessDenied:
            io = None
    return Counters(cpu.user + cpu.system, rss, threads,
                    io.read_bytes if io else None, io.write_bytes if io else None,
                    read_cpu_wait(process.pid) if measure_wait else None)


def delta_rate(samples, previous, field, elapsed):
    if elapsed <= 0:
        return None
    changes = []
    for key, sample in samples.items():
        old = getattr(previous.get(key), field, None)
        current = getattr(sample, field)
        if old is not None and current is not None and current >= old:
            changes.append(current - old)
    return sum(changes) / elapsed if changes else None


def live_state(states):
    if psutil.STATUS_DISK_SLEEP in states:
        return 'disk_wait'
    if psutil.STATUS_RUNNING in states:
        return 'running'
    if states <= {psutil.STATUS_STOPPED, psutil.STATUS_TRACING_STOP}:
        return 'suspended'
    return 'sleeping'


class ModuleProcesses:
    def __init__(self, *, sites=load_sites, processes=local_processes, counters=read_counters,
                 wait_enabled=schedstats_enabled, clock=monotonic, wall_time=time):
        self.sites = sites
        self.processes = processes
        self.counters = counters
        self.wait_enabled = wait_enabled
        self.clock = clock
        self.wall_time = wall_time
        self.lock = Lock()
        self.sample_time = None
        self.previous = {}
        self.rows = []

    def snapshot(self):
        with self.lock:
            now = self.clock()
            if self.sample_time is None or now - self.sample_time >= 4:
                self._sample(now)
            return self.rows

    def _sample(self, now):
        elapsed = now - self.sample_time if self.sample_time is not None else 0
        names, scripts = configured_processes(self.sites())
        processes = {row.process.pid: row for row in self.processes()}
        groups = process_groups(processes, scripts)
        measure_wait = self.wait_enabled()
        cores = psutil.cpu_count() or 1
        wall_time = self.wall_time()
        latest = {}
        rows = []
        for identity, name in names.items():
            samples = {}
            states = set()
            started = []
            group = groups[identity]
            for pid, info, primary in group:
                states.add(info.state)
                if primary:
                    started.append(info.started_at)
                try:
                    samples[pid, info.started_at] = self.counters(info.process, measure_wait)
                except psutil.Error:
                    continue
            row = {'id': identity, 'name': name, 'processes': len(group)}
            if not group:
                rows.append(dict(row, state='offline'))
                continue
            waits = [sample.wait_seconds for sample in samples.values() if sample.wait_seconds is not None]
            cpu = delta_rate(samples, self.previous, 'cpu_seconds', elapsed)
            rows.append(dict(row, state=live_state(states),
                uptime_seconds=max(0, int(wall_time - min(started))),
                cpu_percent=None if cpu is None else round(min(100, 100 * cpu / cores), 2),
                rss_bytes=sum(sample.rss_bytes for sample in samples.values()) if samples else None,
                threads=sum(sample.threads for sample in samples.values()) if samples else None,
                wait_seconds=sum(waits) if waits else None,
                read_speed=delta_rate(samples, self.previous, 'read_bytes', elapsed),
                write_speed=delta_rate(samples, self.previous, 'write_bytes', elapsed)))
            latest.update(samples)
        self.rows = rows
        self.previous = latest
        self.sample_time = now


def install_module_processes(app, monitor):
    @app.get('/api/module-processes')
    def api_module_processes():
        supported = sys.platform == 'linux'
        rows = monitor.snapshot() if supported else []
        if not g.account['is_admin']:
            allowed = set(g.account.get('allowed_services', [])) | {'hub'}
            rows = [row for row in rows if row['id'] in allowed and row['id'] not in ADMIN_ONLY_SERVICES]
        response = jsonify(supported=supported, modules=rows)
        response.headers['Cache-Control'] = 'no-store'
        return response
