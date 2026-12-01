"""Private relay identities; SSH passwords are deliberately not part of storage."""
import re
from .fields import obj, text, boolean, integer, array

SERVER = obj({
    'id':text(required=True, predicate=lambda v:bool(re.fullmatch(r'[a-f0-9]{32}',v))),
    'name':text(required=True,nonempty=True,max_items=120),
    'host':text(required=True,nonempty=True,max_items=253),
    'port':integer(default=8443,minimum=1,maximum=65535),
    'enabled':boolean(default=False), 'installed':boolean(default=False),
    'ssh_fingerprint':text(default='',max_items=100),
    **{key:text(default='',max_items=10000) for key in (
        'ca','ca_key','server_cert','server_key','ingest_cert','ingest_key',
        'reader_cert','reader_key','manage_cert','manage_key','encryption_key')},
})
CONFIG = obj({'servers':array(SERVER,default=[],max_items=8,unique=lambda v:v['id'])},default={})
