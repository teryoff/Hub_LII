"""Изменения камер через API идут в общее хранилище. Восстановление не добавляет устройства."""
from copy import deepcopy
from urllib.parse import quote, urlsplit
from uuid import uuid4
from common_config import load_named_config, update_named_config
from common_config import CAMLAN_CONFIG_DEFAULT as DEFAULT_CONFIG
from config_errors import JsonStructureError
from schemas.cam import prepare as normalize_config
from camera_identity import camera_fingerprint

SERVICE_ID='camlan'

class CameraInputError(ValueError):
    pass

def _payload(value):
    if not isinstance(value,dict):raise CameraInputError('Expected a JSON object')
    return value

def _candidate(value):
    try:return normalize_config(value)
    except JsonStructureError as error:raise CameraInputError(str(error)) from error

def _change(callback):
    def apply(config):
        callback(config)
        return _candidate(config)
    return update_named_config(SERVICE_ID,apply)

def load_camera_config():
    return load_named_config(SERVICE_ID)

def normalize_ip_camera(value, previous=None):
    source={**(previous or {}),**{key:item for key,item in _payload(value).items()
                               if key not in {'archive_id','hidden'}}}
    if isinstance(value.get('continuous_recording'), dict):
        source['continuous_recording']={**(previous or {}).get('continuous_recording',{}),
                                        **value['continuous_recording']}
    source.setdefault('id',f'ip-{uuid4().hex[:10]}')
    source.setdefault('enabled',True)
    if previous and value.get('password') in (None,''):
        source['password']=previous.get('password','')
    if previous and source.get('stream_url') == public_stream_url(previous.get('stream_url', '')):
        source['stream_url'] = previous.get('stream_url', '')
    return _candidate({'ip_cameras':[source]})['ip_cameras'][0]

def update_general_settings(payload):
    source=_payload(payload)
    def change(config):
        for key in ('camera_width','camera_height','camera_fps','jpeg_quality',
                    'save_before_seconds','save_after_seconds','max_records','motion_min_area','motion_box_color'):
            if key in source:config[key]=source[key]
    return _change(change)

def update_camera_mode(camera_id,mode):
    if not isinstance(mode,str) or mode not in {'STREAM','DETECT','OFF'}:raise CameraInputError('Unknown camera mode')
    def change(config):
        camera=next((item for item in config['ip_cameras']
                     if item['id']==camera_id and not item['hidden']),None)
        if camera is None:raise KeyError(camera_id)
        if mode=='DETECT' and not camera['motion_detection']:
            raise CameraInputError('Сначала включите обнаружение движения у камеры')
        camera['mode']=mode
    _change(change)
    return mode

def upsert_ip_camera(payload,camera_id=None,*,authorize=None,allow_restore=None):
    source=_payload(payload)
    saved_id=None
    def change(config):
        nonlocal saved_id
        cameras=config['ip_cameras']
        previous=next((item for item in cameras if item['id']==camera_id and not item['hidden']),None) if camera_id else None
        if camera_id is not None and previous is None:raise KeyError(camera_id)
        item={**source,'id':camera_id or f'ip-{uuid4().hex[:10]}'}
        normalized=normalize_ip_camera(item,previous)
        identity=camera_fingerprint(normalized)
        matching=next((camera for camera in cameras if camera['id']!=camera_id
                       and camera_fingerprint(camera)==identity),None)
        if matching is not None:
            if previous is not None or not matching['hidden']:
                raise CameraInputError('Эта камера уже добавлена. Откройте её настройки.')
            if allow_restore is not None and not allow_restore(matching['id']):
                raise CameraInputError('Эта камера недоступна')
            if authorize is not None:authorize('hide')
            # При повторном добавлении восстанавливаем всю сохранённую запись вместо дефолтов формы.
            connection=normalized
            normalized=deepcopy(matching)
            normalized['hidden']=False
            for key in ('host','protocol','port','path','username','password','stream_url','mac'):
                normalized[key]=connection[key]
            previous=matching
        elif previous is None and authorize is not None:
            authorize('add')
        saved_id=normalized['id']
        if previous is not None:cameras[cameras.index(previous)]=normalized
        else:cameras.append(normalized)
    saved=_change(change)
    return next(item for item in saved['ip_cameras'] if item['id']==saved_id)

def delete_ip_camera(camera_id):
    removed=False
    def change(config):
        nonlocal removed
        camera=next((item for item in config['ip_cameras'] if item['id']==camera_id),None)
        if camera is not None and not camera['hidden']:
            camera['hidden']=True
            removed=True
    _change(change)
    return removed

def restore_ip_camera(camera_id):
    restored={}
    def change(config):
        camera=next((item for item in config['ip_cameras'] if item['id']==camera_id and item['hidden']),None)
        if camera is None:raise KeyError(camera_id)
        identity=camera_fingerprint(camera)
        if any(not item['hidden'] and camera_fingerprint(item)==identity for item in config['ip_cameras']):
            raise CameraInputError('Эта камера уже добавлена.')
        camera['hidden']=False
        restored.update(camera)
    _change(change)
    return restored

def build_stream_url(camera):
    direct=camera.get('stream_url','').strip()
    if direct:return direct
    protocol=camera['protocol'];host=camera['host'];port=camera['port']
    path='/'+(camera.get('path','stream').strip() or 'stream').lstrip('/')
    username=camera.get('username','').strip();password=camera.get('password','')
    credentials=''
    if username:
        credentials=quote(username,safe='')
        if password:credentials+=':'+quote(password,safe='')
        credentials+='@'
    return f'{protocol}://{credentials}{host}:{port}{path}'

def public_config(config):
    result=deepcopy(config)
    result.pop('camera_archive_bindings',None)
    result['ip_cameras']=[camera for camera in result['ip_cameras'] if not camera['hidden']]
    for camera in result['ip_cameras']:
        camera['password_set']=bool(camera.pop('password',''))
        camera['stream_url'] = public_stream_url(camera.get('stream_url', ''))
    return result


def public_stream_url(value):
    url = urlsplit(value)
    return url._replace(netloc=url.netloc.rsplit('@', 1)[-1], query='', fragment='').geturl()
