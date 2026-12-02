"""Время работы ОС и суммарная скорость дисков. Импорт не запускает сбор данных и потоки."""
import time
import math
import psutil


def cpu_temperature():
    try:
        sensors=psutil.sensors_temperatures()
    except (AttributeError,OSError,RuntimeError):
        return None
    for name,rows in sensors.items():
        for row in rows:
            label=str(getattr(row,'label','')).casefold()
            if name.casefold() not in {'coretemp','k10temp','cpu_thermal','zenpower'} and not any(part in label for part in ('cpu','package','tctl')):
                continue
            value=getattr(row,'current',None)
            if type(value) in {int,float} and math.isfinite(value) and 0<=value<=150:
                return round(value,1)
    return None


def uptime_seconds():
    try:
        return max(0,int(time.time()-psutil.boot_time()))
    except (OSError,ValueError,OverflowError):
        return None


class DiskRates:
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.previous=None

    def sample(self):
        try:
            counters=psutil.disk_io_counters()
        except (OSError,RuntimeError):
            counters=None
        if counters is None:
            self.previous=None
            return {'read_speed':None,'write_speed':None}
        now=self.clock()
        current=(now,counters.read_bytes,counters.write_bytes)
        old=self.previous;self.previous=current
        result={'read_speed':None,'write_speed':None}
        if old and now>old[0] and current[1]>=old[1] and current[2]>=old[2]:
            result.update(read_speed=round((current[1]-old[1])/(now-old[0])),
                          write_speed=round((current[2]-old[2])/(now-old[0])))
        return result
