"""Схемы хранилища не обращаются к папкам установки, устройствам и сетевым путям."""
from .fields import Field, boolean, complete, obj, text
from . import drive, hub, info, note, who, cam, finance, lydka, tt, music, home, board, photo
from .chat import prepare as prepare_chat
from pathlib import Path
import os

DOCUMENTS = {'settings':hub.SETTINGS,'hub_accounts':hub.ACCOUNTS, 'chatlan':prepare_chat,
             'drivelan':drive.prepare,'infolan':info.DOCUMENT,'camlan':cam.prepare,
             'wholan':who.prepare,'boardlan_drawing':board.prepare,
             'financelan':finance.DOCUMENT,'lydka':lydka.prepare,
             'homelan':home.prepare_settings,
             'homelan_devices':home.prepare_devices,'homelan_rooms':home.prepare_rooms,
             'homelan_scenarios':home.prepare_scenarios,'homelan_secrets':home.prepare_secrets}
HUB_CATALOG = {'hub_sessions.json': hub.SESSIONS, 'hub_runtime.json': hub.RUNTIME}
PERSONAL = {'drivelan':drive.PERSONAL,'notelan':note.DOCUMENT,
            'financelan':finance.DOCUMENT,'lydka':lydka.prepare,'ttlan':tt.PERSONAL,
            'musiclan':music.PERSONAL,'photolan':photo.PERSONAL}
SECTIONS = {'sharelan':obj({'share_folder':text(), 'trash_folder':text(),
                         'max_total_gb':Field((int,float),default=0,minimum=0),
                         'skip_trash':boolean(default=False)}),'zimlan':obj({'zim_folder':text()}),
            'ttlan':tt.CONFIG,'musiclan':music.CONFIG,'photolan':photo.CONFIG}

def apply_document(path, data, config_dir):
    def canonical(value):
        value = os.path.abspath(str(value))
        if value.startswith('\\\\?\\UNC\\'):
            value = '\\\\' + value[8:]
        elif value.startswith('\\\\?\\'):
            value = value[4:]
        return Path(os.path.normcase(value))
    path, config_dir = canonical(path), canonical(config_dir)
    schema = None
    if path.parent == config_dir:
        schema = DOCUMENTS.get(path.stem)
    elif path.parent == config_dir / 'hub_catalog':
        schema = HUB_CATALOG.get(path.name)
    elif path == config_dir / 'homelan_history' / 'homelan_state.json':
        schema = home.prepare_runtime
    elif path == config_dir / 'infolan_catalog' / 'infolan_disk_health.json':
        schema = info.DISK_HEALTH
    elif path.parent.parent.parent == config_dir and path.parent.parent.name == 'users':
        schema = PERSONAL.get(path.stem)
    if callable(schema):return schema(data,path)
    return complete(data, schema, path) if schema is not None else data

def apply_section(path, service_id, value):
    schema = SECTIONS.get(service_id)
    if callable(schema):return schema(value,path)
    return complete(value, schema, path, f'$.{service_id}') if schema is not None else value
