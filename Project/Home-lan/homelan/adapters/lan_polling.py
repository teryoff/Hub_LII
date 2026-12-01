"""Independent bounded polling schedules; a silent device cannot stall buttons."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from time import monotonic

from ..models import HomeError


def is_button_device(device):
    return any(cap.get('readable',True) and not cap.get('writable') and
               (cap.get('type') in {'boolean','event'} or cap.get('event_only'))
               for cap in device['capabilities'])


class LANPolling:
    def __init__(self,adapter,*,timer=monotonic):
        self.adapter,self.timer=adapter,timer
        self.due={};self.pending={};self.failures={}
        self.pools=None
        self.config=None;self.config_at=0

    def start(self):
        self.pools={kind:ThreadPoolExecutor(max_workers=4,thread_name_prefix='homelan-lan-'+kind)
                    for kind in ('buttons','devices')}

    def tick(self):
        adapter=self.adapter
        now=self.timer()
        if self.config is None or now>=self.config_at:
            self.config=adapter.core.store.config('devices','integrations');self.config_at=now+.25
        config=self.config
        settings=config['integrations']['lan']
        devices={d['id']:d for d in config['devices'] if d['adapter']=='lan' and d['enabled'] and 'lan' in d}
        self.due={key:value for key,value in self.due.items() if key in devices}
        self.failures={key:value for key,value in self.failures.items() if key in devices}
        for key,(future,kind,interval,started) in list(self.pending.items()):
            if not future.done():continue
            self.pending.pop(key)
            try:
                future.result()
                self.failures.pop(key,None)
                # Cadence is measured from request start, not after the last
                # device completed. No concurrent requests to the same device.
                self.due[key]=max(now,started+interval)
            except Exception as error:
                count=min(self.failures.get(key,0)+1,6);self.failures[key]=count
                self.due[key]=now+min(30,max(1,interval)*2**(count-1))
                if key not in devices:continue
                adapter.offline.add(key)
                adapter.core.diagnostics.changed('lan-device-'+key,'error',
                    error.code if isinstance(error,HomeError) else type(error).__name__)
                adapter.core.invalidate_adapter('lan',key)
        if adapter.stopped.is_set():return
        for key,device in sorted(devices.items(),key=lambda item:self.due.get(item[0],0)):
            if key in self.pending or now<self.due.get(key,0):continue
            kind='buttons' if is_button_device(device) else 'devices'
            if sum(row[1]==kind for row in self.pending.values())>=4:continue
            interval=settings.get('button_poll_interval',.2) if kind=='buttons' else settings['poll_interval']
            future=self.pools[kind].submit(adapter.read,deepcopy(device))
            self.pending[key]=(future,kind,interval,now)

    def stop(self):
        if self.pools:
            for pool in self.pools.values():pool.shutdown(wait=True,cancel_futures=True)
