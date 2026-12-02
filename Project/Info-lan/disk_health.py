"""Независимые снимки по расписанию. Браузер читает только последний снимок."""
import hashlib
import json
import logging
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from common_config import load_named_config, update_named_config
from server_storage import collect_server_disks
from disk_smart import decode_smart
from smart_client import SOCKET_PATH, ensure_started, request_smart
from audit_logging import log_event

HELPER = '/usr/local/libexec/hub-lii-smart-reader'
PHYSICAL = re.compile(r'/dev/(?:sd[a-z]+|hd[a-z]+|nvme\d+n\d+|mmcblk\d+)\Z')
LOG = logging.getLogger('infolan.disk_health')


def physical_devices(device, run=subprocess.run):
    """Обходим только родителей настроенного раздела, включая md и LVM."""
    if not str(device).startswith('/dev/'):
        return []
    result = run(['/usr/bin/lsblk','--json','--paths','--inverse','--output','NAME,TYPE', '--', device],
                 capture_output=True, text=True, timeout=10, check=False)
    if result.returncode:
        return []
    data = json.loads(result.stdout)
    found = set()
    def visit(rows):
        for row in rows:
            if row.get('type') == 'disk' and PHYSICAL.fullmatch(row.get('name', '')):
                found.add(row['name'])
            visit(row.get('children', []))
    visit(data.get('blockdevices', []))
    return sorted(found)[:64]


def read_device(device, request=None):
    if sys.platform != 'linux':
        return {'status':'unavailable','reason':'linux_required'}
    if not PHYSICAL.fullmatch(device):
        return {'status':'unavailable','reason':'unsupported'}
    try:
        payload = (request or request_smart)(device)
        if payload.get('error'):
            return {'status':'unavailable','reason':payload['error']}
        return decode_smart(payload.get('data'), payload.get('returncode', 0))
    except (subprocess.TimeoutExpired, TimeoutError):
        return {'status':'unavailable','reason':'timeout'}
    except (OSError, ValueError, TypeError, AttributeError):
        return {'status':'unavailable','reason':'helper_required'}


def collect_health(mounts, resolve=physical_devices, read=read_device):
    measured = {}; rows = []
    for mount in mounts:
        base = {key:mount.get(key) for key in ('name','mountpoint','device')}
        try:
            devices = resolve(mount.get('device', '')) if mount.get('available') else []
        except (OSError, ValueError, TypeError, subprocess.TimeoutExpired):
            devices = []
        physical = []
        for device in devices:
            if device not in measured:
                measured[device] = dict(read(device), device=device)
            physical.append(measured[device])
        rows.append(dict(base, physical=physical, reason='' if devices else 'not_mounted' if not mount.get('available') else 'unsupported'))
    return rows


class DiskHealth:
    def __init__(self, clock=time.time, config=load_named_config, update=update_named_config,
                 mounts=collect_server_disks, collect=collect_health):
        self.clock, self.config, self.update = clock, config, update
        self.mounts, self.collect = mounts, collect
        self.stop_event = threading.Event(); self.lock = threading.Lock(); self.thread = None

    def signature(self, server):
        # Установка или запуск помощника сбрасывает ошибки без десятичасового ожидания.
        try: helper_stamp = Path(HELPER).stat().st_mtime_ns
        except OSError: helper_stamp = 0
        try: socket_stamp = Path(SOCKET_PATH).stat().st_mtime_ns
        except OSError: socket_stamp = 0
        return hashlib.sha256(json.dumps(['socket-v1',server['disks'],helper_stamp,socket_stamp],sort_keys=True).encode()).hexdigest()

    def snapshot(self):
        server = self.config('infolan')['server']; cache = self.config('infolan_disk_health')
        current = cache['signature'] == self.signature(server)
        return {'checked_at':cache['checked_at'] if current else 0,
                'interval_seconds':server['disk_health_interval_seconds'],
                'disks':cache['disks'] if current else [],
                'configured':server['disks']}

    def tick(self):
        if not self.lock.acquire(blocking=False): return False
        try:
            server = self.config('infolan')['server']
            if server['disks']: ensure_started(server.get('disk_health_autostart',False))
            signature = self.signature(server)
            cache = self.config('infolan_disk_health'); now = int(self.clock())
            if cache['signature'] == signature and 0 <= now-cache['checked_at'] < server['disk_health_interval_seconds']:
                return False
            rows = self.collect(self.mounts()) if server['disks'] else []
            # Если настройки изменились во время медленного чтения, исключаем убранные диски из ответа.
            if self.signature(self.config('infolan')['server']) != signature: return False
            self.update('infolan_disk_health', lambda _: {'signature':signature,'checked_at':now,'disks':rows})
            LOG.info('Проверка дисков завершена: %s настроенных томов',len(rows))
            states = {disk['device']:disk.get('status','unknown') for row in rows for disk in row.get('physical',[])}
            log_event('infolan','DISK_HEALTH_CHECK',f'volumes={len(rows)} devices={len(states)} attention={sum(state in ("warning","failed") for state in states.values())}')
            return True
        finally: self.lock.release()

    def _loop(self):
        while not self.stop_event.is_set():
            try: self.tick()
            except Exception as error:
                LOG.exception('Не удалось проверить диски InfoLAN')
                log_event('infolan','DISK_HEALTH_FAILED',type(error).__name__)
            self.stop_event.wait(30)

    def start(self):
        if self.thread and self.thread.is_alive(): return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name='infolan-disk-health', daemon=True)
        self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread: self.thread.join(timeout=2)


def install_disk_health(app, health):
    @app.get('/api/disk-health')
    def api_disk_health():
        from flask import jsonify
        response = jsonify(health.snapshot())
        response.headers['Cache-Control'] = 'no-store'
        return response
