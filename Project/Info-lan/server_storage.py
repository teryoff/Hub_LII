"""Explicit server mount selection. Windows agents have their own automatic list."""
import psutil
import time
import threading
from copy import deepcopy
from common_config import load_named_config
from schemas.info import mount_key


def _measure(selected):
    if not selected:
        return []
    try:
        mounts={mount_key(row.mountpoint):row for row in psutil.disk_partitions(all=True)}
    except OSError:
        mounts={}
    sampled_at=time.time()
    result=[]
    for chosen in selected:
        path=chosen['mountpoint'];partition=mounts.get(mount_key(path))
        row=dict(name=chosen['name'],mountpoint=path,device='',fstype='',available=False,
                 total=None,used=None,free=None,percent=None,sampled_at=sampled_at)
        if partition:
            row.update(device=partition.device,fstype=partition.fstype)
            try:
                usage=psutil.disk_usage(partition.mountpoint)
                row.update(available=True,total=usage.total,used=usage.used,free=usage.free,percent=usage.percent)
            except (OSError,PermissionError):
                pass
        result.append(row)
    return result


class ServerDisks:
    def __init__(self,clock=time.monotonic,interval=900):
        self.clock=clock;self.interval=interval
        self.lock=threading.Lock();self.signature=None;self.deadline=0;self.rows=[]

    def collect(self):
        selected=load_named_config('infolan')['server']['disks']
        signature=tuple((row['mountpoint'],row['name']) for row in selected)
        with self.lock:
            now=self.clock()
            if signature!=self.signature or now>=self.deadline:
                self.rows=_measure(selected)
                self.signature=signature;self.deadline=now+self.interval
            return deepcopy(self.rows)


SERVER_DISKS=ServerDisks()


def collect_server_disks():
    return SERVER_DISKS.collect()
