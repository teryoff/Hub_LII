from .fields import Field, obj, text, integer, boolean, array, mapping
from service_permissions import hub, drivelan, infolan, sharelan, homelan, wholan, camlan
from service_addresses import valid_domains
from account_access_rules import BOOLEAN_RULES, LIST_RULES

SETTINGS = obj({
    'domains':mapping(array(text(nonempty=True)), default={}, max_items=20, predicate=valid_domains),
    'backup_limit':integer(minimum=1),
    'hub':obj({'host':text(),'port':integer(minimum=0, maximum=65535)}),
    'network':obj({'server':text(), 'lan_prefix':text()}), 'pass':boolean(),
    'startup_guard':obj({'file':text(),'size':integer(minimum=0)}),
    'ui':obj({'refresh_ms':integer(minimum=1),
              'favicon_interval_ms':integer(minimum=1, maximum=2147483647)}),
})
USER = obj({
    'user_id':text(nonempty=True), 'username':text(nonempty=True),
    'password_hash':text(nonempty=True), 'is_admin':boolean(),
    'logout_disabled':boolean(default=False),
    'session_epoch':text(nonempty=True),
    'ban':obj({
        'started_at_ms':integer(required=True, minimum=0),
        'expires_at_ms':Field((int,type(None)), required=True,
                              predicate=lambda value: value is None or value >= 0),
    }, predicate=lambda value: value.get('expires_at_ms') is None
                     or (type(value['expires_at_ms']) is int and type(value.get('started_at_ms')) is int
                         and value['expires_at_ms'] > value['started_at_ms'])),
    'photo_quota_gb':Field((int,float),default=0,minimum=0),
    'allowed_services':array(text(nonempty=True)),
    'module_permissions':mapping(array(text(nonempty=True)), default={}),
    'access_rules':obj({**{key:boolean() for key in BOOLEAN_RULES},
                        **{key:Field((list,type(None)),item=text(nonempty=True,max_items=256),
                                     predicate=lambda value: value is None or len(value) <= 4096)
                           for key in LIST_RULES}}),
    'hub_permissions':obj({key:boolean() for key in hub.ACTIONS}),
    'drive_permissions':obj({**{key:boolean() for key in drivelan.ACTIONS},'roots':array(text())}),
    'info_permissions':obj({key:boolean() for key in infolan.ACTIONS}),
    'share_permissions':obj({key:boolean() for key in sharelan.ACTIONS}),
    'home_permissions':obj({key:boolean() for key in homelan.ACTIONS}),
    'who_permissions':obj({key:boolean() for key in wholan.ACTIONS}),
    'cam_permissions':obj({key:boolean(default=False) for key in camlan.ACTIONS},default={}),
})
ACCOUNTS = obj({'schema_version':integer(minimum=1),'users':mapping(USER)})
SESSIONS = obj({
    'schema_version':integer(minimum=1), 'generation':Field((int,str)),
    'sessions':mapping(obj({'user_id':text(),'password_stamp':text(),'created_at':text(),'parent':text()})),
    'handoffs':mapping(obj({'parent':text(required=True), 'service_id':text(required=True), 'origin':text(required=True),
        'path':text(required=True), 'state':text(required=True), 'expires_at':Field((int,float), required=True, minimum=0)}), default={}, max_items=256),
})
RUNTIME = obj({'started_projects':array(text(nonempty=True))})
