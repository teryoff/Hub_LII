"""Закреплённые версии компонентов включаются явно. Журнал обновления сохраняется на диске, прерванное обновление не возобновляется."""
import re
from config_defaults import HOMELAN_UPDATES_DEFAULT
from .fields import Field, array, boolean, integer, obj, text, with_defaults

SLOT=text(required=True,predicate=lambda v:bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',v)))
RELEASE=obj({'id':SLOT,'source':text(required=True,nonempty=True,max_items=2048),
    'sha256':text(required=True,predicate=lambda v:bool(re.fullmatch(r'[0-9a-f]{64}',v)))})
CONFIG=with_defaults(obj({'enabled':boolean(),'automatic':boolean(),'root':text(max_items=2048),
    'active_slot':text(max_items=64),'target':text(max_items=64),
    'health_seconds':integer(minimum=1,maximum=120),'health_timeout':integer(minimum=10,maximum=600),
    'releases':array(RELEASE,unique=lambda r:r['id'],max_items=32),
    'bundled_release':text(max_items=64,predicate=lambda v:bool(re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}',v)))}),
    HOMELAN_UPDATES_DEFAULT)
PHASES={'preparing','stopping','snapshot','testing','committing','committed','rolling_back','rolled_back','failed','blocked'}
JOURNAL=obj({'id':SLOT,'boot_id':text(required=True),'phase':text(required=True,values=PHASES),
    'root':text(required=True),'old_slot':SLOT,'candidate_slot':SLOT,'target':SLOT,
    'snapshot_ready':boolean(default=False),'rollback_slot':text(default=''),'restore_from':text(default=''),
    'error':text(default='',max_items=256),'retry_after':Field((int,float),default=0,minimum=0),
    'previous':obj(default={})})
