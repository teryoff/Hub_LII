"""Bounded telemetry history collected even when no dashboard is open."""
from copy import deepcopy
import math
from threading import Lock


class TelemetryHistory:
    def __init__(self, seconds=60, limit=120):
        self.seconds = seconds
        self.limit = limit
        self._lock = Lock()
        self._hosts = {}

    def append(self, hostname, metrics):
        stamp = metrics.get('timestamp')
        if type(stamp) not in (int, float) or not math.isfinite(stamp):
            return
        def fields(value, names):
            return {key: deepcopy(value[key]) for key in names if key in value}
        sample = {'timestamp': stamp, 'uptime_seconds': metrics.get('uptime_seconds')}
        for name, names in {
            'cpu': ('percent', 'temperature', 'per_core'),
            'ram': ('percent',), 'network': ('recv_speed', 'sent_speed'),
            'disk_io': ('read_speed', 'write_speed'),
        }.items():
            sample[name] = fields(metrics.get(name, {}), names)
        sample['gpu'] = [fields(row, ('name', 'load', 'memory_percent', 'temperature'))
                         for row in metrics.get('gpu', [])]
        sample['disks'] = [fields(row, ('device', 'mountpoint', 'name', 'percent', 'available'))
                           for row in metrics.get('disks', [])]
        with self._lock:
            previous = self._hosts.get(hostname, [])
            if previous:
                old, boot = previous[-1], sample['uptime_seconds']
                old_boot = old.get('uptime_seconds')
                if stamp < old['timestamp'] or (type(boot) in (int, float)
                        and type(old_boot) in (int, float) and boot + 2 < old_boot):
                    previous = []
                elif stamp == old['timestamp']:
                    return
            previous.append(sample)
            self._hosts[hostname] = [row for row in previous if stamp - row['timestamp'] <= self.seconds][-self.limit:]

    def snapshot(self, hostname):
        with self._lock:
            return deepcopy(self._hosts.get(hostname, []))

    def forget(self, hostname):
        with self._lock:
            self._hosts.pop(hostname, None)
