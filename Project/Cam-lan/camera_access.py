"""Сначала проверяем сессию сервиса и CSRF, затем права на операции камеры в каждом запросе."""
from flask import abort,g,request
from service_auth import install_service_auth
from service_permissions.camlan import cam_permissions_for
from account_access_rules import action_allowed, allowed_ids, resource_allowed


def require_camera_action(action):
    if not cam_permissions_for(getattr(g,'account',None))[action]:
        g.auth_audit={'action':'ACCESS_DENIED','reason':'camera_permission_required'}
        abort(403)


def install_camera_access(app):
    install_service_auth(app,'camlan',user_endpoints={
        'cameras.index','cameras.cameras','cameras.camera_stream','cameras.camera_frames',
        'cameras.recordings','cameras.recording_file',
        'cameras.archive','cameras.archive_timeline','cameras.archive_file','cameras.camera_config',
    },user_actions={('cameras.camera_mode','POST'),('cameras.camera_restart','POST'),
                    ('cameras.reconnect','POST'),('cameras.save_general','PUT'),
                    ('cameras.add_ip_camera','POST'),('cameras.edit_ip_camera','PUT'),
                    ('cameras.remove_ip_camera','DELETE'),('cameras.restore_ip_camera','POST')})

    @app.context_processor
    def camera_rights():
        account = getattr(g, 'account', None) or {}
        permissions = cam_permissions_for(account)
        return {'cam_permissions': {**permissions, 'live': action_allowed(account, 'cam_live'),
                                    'archive': action_allowed(account, 'cam_archive'),
                                    'all_cameras': allowed_ids(account, 'cam_cameras') is None}}

    @app.before_request
    def camera_actions():
        endpoint=request.endpoint
        account = getattr(g, 'account', None)
        if not account or not endpoint or not endpoint.startswith('cameras.'):
            return
        live = {'cameras.camera_stream', 'cameras.camera_frames'}
        archives = {'cameras.recordings', 'cameras.recording_file', 'cameras.archive',
                    'cameras.archive_timeline', 'cameras.archive_file'}
        if ((endpoint in live and not action_allowed(account, 'cam_live'))
                or (endpoint in archives and not action_allowed(account, 'cam_archive'))):
            abort(403)
        camera_id = (request.view_args or {}).get('camera_id')
        if camera_id is not None and endpoint != 'cameras.archive_timeline' and not resource_allowed(account, 'cam_cameras', camera_id):
            abort(404)
        if endpoint in {'cameras.reconnect', 'cameras.save_general'} and allowed_ids(account, 'cam_cameras') is not None:
            abort(403)
        action={'cameras.camera_mode':'settings','cameras.camera_restart':'restart',
                'cameras.reconnect':'restart','cameras.save_general':'settings',
                'cameras.edit_ip_camera':'settings','cameras.remove_ip_camera':'hide',
                'cameras.restore_ip_camera':'hide'}.get(endpoint)
        if action:
            require_camera_action(action)
        elif endpoint == 'cameras.add_ip_camera':
            require_camera_action('add')
        elif endpoint == 'cameras.camera_config':
            rights=cam_permissions_for(getattr(g,'account',None))
            allowed=rights['add'] or rights['hide'] or rights['settings']
            if not allowed:
                g.auth_audit={'action':'ACCESS_DENIED','reason':'camera_permission_required'}
                abort(403)
