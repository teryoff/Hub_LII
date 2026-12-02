"""Временные результаты вращения отдельно от сохраняемых настроек колеса."""
from copy import deepcopy
from datetime import datetime
from threading import Lock


class WheelHistory:
    def __init__(self):
        self._lock = Lock()
        self._owners = {}

    def snapshot(self, owner, wheels):
        with self._lock:
            results = self._owners.get(owner, {})
            current_ids = {wheel['id'] for wheel in wheels}
            for wheel_id in list(results):
                if wheel_id not in current_ids:
                    del results[wheel_id]
            response = deepcopy(wheels)
            for wheel in response:
                wheel.update(deepcopy(results.get(wheel['id'], {
                    'history': [], 'spin_count': 0,
                })))
            return response

    def record(self, owner, wheel_id, label):
        with self._lock:
            result = self._owners.setdefault(owner, {}).setdefault(wheel_id, {
                'history': [], 'spin_count': 0,
            })
            result['history'].insert(0, {
                'time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                'label': label,
            })
            del result['history'][80:]
            result['spin_count'] += 1
            return result['spin_count']
