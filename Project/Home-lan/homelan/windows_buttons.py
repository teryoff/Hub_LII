"""Сверять свой список кнопок для чтения могут только панели Windows, прошедшие авторизацию."""
from copy import deepcopy

from common_config import update_named_config
from .models import HomeError

MODELS={'HomeLAN Windows Buttons v1','HomeLAN Windows Buttons v2'}
MODEL='HomeLAN Windows Buttons v2'
MAX_BUTTONS=128


def is_panel(device):
    return device.get('metadata',{}).get('model') in MODELS


def payload(device, *, full=False):
    caps=[cap for cap in device['capabilities'] if cap['type']=='boolean'
          and cap['readable'] and not cap['writable'] and cap['property'].startswith('press_')]
    labels={cap['id']:device.get('capability_labels',{}).get(cap['id']) or cap['name'] for cap in caps}
    result=dict(name=device['name'],button_labels=labels)
    if full or device.get('metadata',{}).get('model')==MODEL:
        buttons=[]
        for cap in caps:
            try:index=int(cap['id'][6:])
            except ValueError:raise HomeError('Неверные ID кнопок панели','LAN_PROTOCOL',502)
            if not 1<=index<2147483647 or cap['id']!='press_'+str(index):
                raise HomeError('Неверные ID кнопок панели','LAN_PROTOCOL',502)
            buttons.append(dict(id=index,name=labels[cap['id']]))
        result['panel_config']=dict(device_id=device['source_id'],name=device['name'],buttons=buttons)
    return result


def active_ids(data):
    ids=data.get('active_buttons')
    if (type(data.get('panel_protocol')) is not int or data['panel_protocol']!=2
            or not isinstance(ids,list) or len(ids)>MAX_BUTTONS
            or any(type(value) is not int or not 1<=value<2147483647 for value in ids)
            or len(set(ids))!=len(ids)):
        raise HomeError('Некорректный список кнопок панели','LAN_PROTOCOL',502)
    expected={'press_'+str(value) for value in ids}
    if (not isinstance(data.get('state'),dict) or set(data['state'])!=expected
            or any(type(value) is not bool for value in data['state'].values())):
        raise HomeError('Состояние не соответствует кнопкам панели','LAN_PROTOCOL',502)
    return ids


def synchronize(core, device, data):
    ids=active_ids(data)
    cap_ids=['press_'+str(value) for value in ids]
    if ([cap['id'] for cap in device['capabilities']]==cap_ids
            and device.get('metadata',{}).get('model')==MODEL
            and all(cap['type']=='boolean' and cap['readable'] and not cap['writable']
                    and not cap['event_only'] and cap['property']==cap['id'] for cap in device['capabilities'])):return
    def change(config):
        current=next((item for item in config['devices'] if item['id']==device['id']),None)
        if (not current or not current['enabled'] or current['source_id']!=device['source_id']
                or current.get('lan')!=device.get('lan') or not is_panel(current)):
            raise HomeError('Подключение панели изменилось','LAN_REVOKED',409)
        current['capabilities']=[dict(id='press_'+str(value),property='press_'+str(value),
            name='Кнопка '+str(value),type='boolean',readable=True,writable=False) for value in ids]
        current['capability_labels']={key:value for key,value in current['capability_labels'].items() if key in cap_ids}
        current['metadata']=dict(deepcopy(current['metadata']),model=MODEL)
    update_named_config('homelan',change)
