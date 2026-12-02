"""Обновление замеченных MAC и удаление с восстановлением. Этот код не опрашивает сеть."""
import re


def observed_mac(value):
    value=str(value or '').strip().lower().replace(':','-')
    if not re.fullmatch(r'(?:[0-9a-f]{2}-){5}[0-9a-f]{2}',value):return ''
    if value=='00-00-00-00-00-00' or int(value[:2],16)&1:return ''
    return value


def device_key(device):
    return (str(device.get('ip','')).strip(),str(device.get('mac','')).strip().lower().replace(':','-'))


def update_observed_macs(devices, table):
    changed=False
    for device in devices:
        fresh=observed_mac(table.get(device.get('ip')))
        if fresh and fresh!=device_key(device)[1]:
            device['mac']=fresh;changed=True
    return changed


def archive_device(config, device, now):
    record={**device,'online':False,'deleted_at':now}
    record.pop('was_online',None);record.pop('offline_since',None)
    key=device_key(record)
    config['deleted_devices']=[item for item in config.get('deleted_devices',[]) if device_key(item)!=key]+[record]
    for section in ('registered_devices','unregistered_devices'):
        config[section]=[item for item in config[section] if item is not device]


def restore_device(config, ip, mac):
    key=device_key({'ip':ip,'mac':mac})
    archived=next((item for item in config.get('deleted_devices',[]) if device_key(item)==key),None)
    if archived is None:return 'Удалённое устройство не найдено',404
    live=config['registered_devices']+config['unregistered_devices']
    existing=next((item for item in live if item.get('ip')==ip),None)
    if existing and (device_key(existing)!=key or (existing.get('name') and existing['name']!=ip)):
        return 'Этот IP уже занят другим зарегистрированным устройством',409
    restored=dict(archived);restored.pop('deleted_at',None)
    if existing:
        for field in ('online','last_seen','offline_since'):
            if field in existing:restored[field]=existing[field]
    for section in ('registered_devices','unregistered_devices'):
        config[section]=[item for item in config[section] if item is not existing]
    section='registered_devices' if restored.get('name') and restored['name']!=ip else 'unregistered_devices'
    config[section].append(restored)
    config['deleted_devices']=[item for item in config['deleted_devices'] if item is not archived]
    return None
