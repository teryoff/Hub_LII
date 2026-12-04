from .fields import obj, text, boolean, integer, array, mapping
import ntpath
import posixpath
from pathlib import PureWindowsPath


def mount_key(value):
    return ntpath.normcase(ntpath.normpath(value)) if PureWindowsPath(value).is_absolute() else posixpath.normpath(value)


def mount_valid(value):
    return (not any(ord(c)<32 for c in value) and value==value.strip()
            and (value.startswith('/') or PureWindowsPath(value).is_absolute()))


SERVER = obj({'agent_port':integer(default=669,minimum=1,maximum=65535),
    'disk_health_interval_seconds':integer(default=36000,minimum=60,maximum=2592000),
    'disk_health_autostart':boolean(default=False),
    'disk_usage_graph':boolean(default=False),'disks':array(obj({
    'mountpoint':text(required=True,nonempty=True,max_items=2048,predicate=mount_valid),
    'name':text(default='',max_items=120,predicate=lambda v:not any(ord(c)<32 for c in v)),
}),default=[],max_items=64,unique=lambda row:mount_key(row['mountpoint']))},default={'disks':[],'agent_port':669,'disk_usage_graph':False,'disk_health_interval_seconds':36000,'disk_health_autostart':False})

# Снимки сохраняются через тот же атомарный механизм Common с восстановлением, что и настройки.
DISK_HEALTH = obj({'signature':text(default=''), 'checked_at':integer(default=0,minimum=0),
                   'disks':array(obj(),default=[],max_items=64)})

DOCUMENT = obj({
    'server':SERVER,
    'wakelan':obj({'devices':array(obj({
        'name':text(required=True, nonempty=True),
        'ip':text(default=''), 'mac':text(default=''),
    }))}),
    'clients':mapping(obj({'name':text(default=''), 'agent_mac':text(max_items=17)})),
    'agents':mapping(obj({
        'key':text(), 'owner_id':text(), 'hostname':text(),
        'enabled':boolean(), 'created_at':integer(minimum=0),
    })),
})
