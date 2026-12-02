"""При восстановлении учитываются только уже сохранённые записи камер. Поиск устройств не запускается."""
from pathlib import Path
import re
from urllib.parse import urlsplit
from config_errors import JsonStructureError
from config_defaults import SERVICE_DEFAULTS
from camera_identity import normalize_mac, bind_archive
from .fields import obj, text, integer, boolean, array, mapping, complete, with_defaults

MODES={'STREAM','DETECT','OFF'}
IP=obj({'id':text(required=True,nonempty=True), 'name':text(default='IP CAMERA'),
        'enabled':boolean(default=False), 'hidden':boolean(default=False),
        'protocol':text(default='rtsp',values={'rtsp','http','https'}),
        'host':text(default=''), 'port':integer(minimum=1,maximum=65535),
        'mac':text(default=''), 'archive_id':text(default=''),
        'motion_detection':boolean(default=False), 'motion_events':boolean(default=False),
        'path':text(default='/stream'), 'username':text(default=''), 'password':text(default=''),
        'stream_url':text(default=''), 'mode':text(default='STREAM',values=MODES),
        'continuous_recording':obj({'enabled':boolean(default=False),
                                    'retention_hours':integer(default=24,minimum=1,maximum=8760)},default={})})
_limits={'camera_width':(160,7680),'camera_height':(120,4320),
         'camera_fps':(1,120),'jpeg_quality':(35,96),
         'save_before_seconds':(0,120),'save_after_seconds':(1,300),'max_records':(1,10000),
         'motion_min_area':(100,1000000)}
DOCUMENT=obj({
    **{key:integer(minimum=low,maximum=high) for key,(low,high) in _limits.items()},
    'camera_mode':text(values=MODES),'detecter_folder':text(), 'continuous_recording_folder':text(),
    'motion_box_color':text(predicate=lambda value:bool(re.fullmatch(r'#[0-9a-fA-F]{6}',value))),
    'ip_cameras':array(IP,unique=lambda item:item['id']),
    'camera_archive_bindings':mapping(obj({'id':text(required=True,nonempty=True),
                                         'name':text(default='КАМЕРА')})),
})
DOCUMENT=with_defaults(DOCUMENT,SERVICE_DEFAULTS['camlan'])

def prepare(value,path=Path('camlan.json')):
    data=complete(value,DOCUMENT,path)
    data['motion_box_color']=data['motion_box_color'].upper()
    for key in ('camera_index','local_scan_limit','local_cameras'):
        data.pop(key,None)
    for camera in data['ip_cameras']:
        if not camera['motion_detection']:
            camera['motion_events']=False
            if camera['mode']=='DETECT':camera['mode']='STREAM'
        if not camera['host'].strip() and not camera['stream_url'].strip():
            raise JsonStructureError(f'Invalid config: {path.name} field camlan.ip_cameras: host or stream_url required')
        camera.setdefault('port',{'rtsp':554,'http':80,'https':443}[camera['protocol']])
        direct=camera['stream_url'].strip()
        host=camera['host'].strip()
        if not direct and any(char.isspace() or char in '/\\@?#' for char in host):
            raise JsonStructureError(f'Invalid config: {path.name} field camlan.ip_cameras: invalid host')
        try:
            endpoint=urlsplit(direct or f"{camera['protocol']}://{host}:{camera['port']}/")
            valid=endpoint.scheme in {'rtsp','http','https'} and bool(endpoint.hostname)
            endpoint.port
        except ValueError:
            valid=False
        if not valid:
            raise JsonStructureError(f'Invalid config: {path.name} field camlan.ip_cameras: network stream URL required')
        try:
            camera['mac'] = normalize_mac(camera['mac'])
        except ValueError as error:
            raise JsonStructureError(str(error)) from error
        bind_archive(camera, data['camera_archive_bindings'])
    return data
