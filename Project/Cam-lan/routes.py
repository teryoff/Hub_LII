from __future__ import annotations

import math
from threading import BoundedSemaphore
import time

from flask import Blueprint, Response, abort, g, jsonify, render_template, request, send_file
from service_permissions.camlan import cam_permissions_for
from account_access_rules import action_allowed, allowed_ids, resource_allowed
from account_auth import can_access_service, resolve_session
from service_auth import SESSION_COOKIE
from camera_access import require_camera_action

from common_config import get_service_title

from camera_config import (
    CameraInputError,
    delete_ip_camera,
    load_camera_config,
    public_config,
    update_general_settings,
    upsert_ip_camera,
    restore_ip_camera as restore_camera,
)
from recording_library import list_recordings, resolve_recording
from continuous_recording import archive_cameras, archive_clips, resolve_archive_file
from camera_frames import frame_events


def create_camera_blueprint(manager) -> Blueprint:
    blueprint = Blueprint("cameras", __name__)
    stream_slots = BoundedSemaphore(16)

    def live_response(cameras, stream, mimetype):
        if not stream_slots.acquire(blocking=False):
            return jsonify(error='Слишком много открытых трансляций'), 503
        token = request.cookies.get(SESSION_COOKIE, '')

        def guarded():
            next_check = 0
            try:
                for part in stream:
                    now = time.monotonic()
                    if now >= next_check:
                        account = resolve_session(token)
                        if (not can_access_service(account, 'camlan') or not action_allowed(account, 'cam_live')
                                or any(not resource_allowed(account, 'cam_cameras', item) for item in cameras)):
                            return
                        next_check = now + 5
                    yield part
            finally:
                stream.close()

        response = Response(guarded(), mimetype=mimetype,
                            headers={'Cache-Control': 'private, no-store, no-transform', 'X-Accel-Buffering': 'no'})
        response.call_on_close(stream_slots.release)
        return response

    @blueprint.errorhandler(CameraInputError)
    def invalid_input(error):
        return jsonify(error=str(error)), 400

    def payload_object():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            raise CameraInputError('Expected a JSON object')
        return payload

    def archive_ids():
        ids = allowed_ids(g.account, 'cam_cameras')
        if ids is None:
            return None
        config = load_camera_config()
        owners = {}
        for camera in config['ip_cameras']:
            owners.setdefault(camera.get('archive_id') or camera['id'], set()).add(camera['id'])
        return {identity for identity, cameras in owners.items() if cameras.issubset(ids)}

    @blueprint.get("/settings")
    @blueprint.get("/")
    def index():
        if request.path == '/settings':
            rights = cam_permissions_for(g.account)
            if not any(rights[key] for key in ('restart', 'settings', 'add', 'hide')):
                abort(404)
        return render_template("index.html", page_title=get_service_title("camlan", "CAMLAN"))

    @blueprint.get("/api/cameras")
    def cameras():
        return jsonify(cameras=[camera for camera in manager.list()
                                if action_allowed(g.account, 'cam_live')
                                and resource_allowed(g.account, 'cam_cameras', camera['id'])])

    @blueprint.get('/api/cameras/frames')
    def camera_frames():
        identities = tuple(dict.fromkeys(request.args.getlist('camera')))
        if not identities:
            return jsonify(error='Не выбраны камеры'), 400
        if any(not resource_allowed(g.account, 'cam_cameras', identity) or manager.get(identity) is None for identity in identities):
            return jsonify(error='Камера не найдена'), 404
        audio_ids = tuple(dict.fromkeys(request.args.getlist('audio')))
        if any(identity not in identities for identity in audio_ids):
            return jsonify(error='Звук запрошен для другой камеры'), 400
        if any(manager.get(identity).mode == 'OFF' for identity in audio_ids):
            return jsonify(error='Камера выключена'), 409
        return live_response(identities, frame_events(manager, identities, audio_ids), 'text/event-stream')

    @blueprint.get("/api/cameras/<camera_id>/stream")
    def camera_stream(camera_id: str):
        worker = manager.get(camera_id)
        if worker is None:
            return jsonify({"error": "Camera not found"}), 404
        return live_response((camera_id,), worker.stream(manager.fallback),
                             "multipart/x-mixed-replace; boundary=frame")

    @blueprint.post("/api/cameras/<camera_id>/mode")
    def camera_mode(camera_id: str):
        try:
            mode = manager.set_mode(camera_id, payload_object().get("mode"))
        except KeyError:
            return jsonify({"error": "Camera not found"}), 404
        except CameraInputError as error:
            return jsonify({"error": str(error)}), 400
        return jsonify({"ok": True, "mode": mode})

    @blueprint.post("/api/cameras/<camera_id>/restart")
    def camera_restart(camera_id: str):
        try:
            manager.restart(camera_id)
        except KeyError:
            return jsonify({"error": "Camera not found"}), 404
        return jsonify({"ok": True})

    @blueprint.post("/api/cameras/reconnect")
    def reconnect():
        manager.reconnect_all()
        return jsonify({"ok": True})

    @blueprint.get("/api/camera-config")
    def camera_config():
        config=load_camera_config()
        rights=cam_permissions_for(g.account)
        result=public_config(config) if rights['settings'] else {'ip_cameras':[
            {key:camera[key] for key in ('id','name','enabled')} for camera in config['ip_cameras'] if not camera['hidden']]}
        if rights['hide']:
            result['hidden_cameras']=[{key:camera[key] for key in ('id','name')}
                                      for camera in config['ip_cameras'] if camera['hidden']]
        if allowed_ids(g.account, 'cam_cameras') is not None:
            for key in ('ip_cameras', 'hidden_cameras'):
                if key in result:
                    result[key] = [camera for camera in result[key] if resource_allowed(g.account, 'cam_cameras', camera['id'])]
        return jsonify(result)

    @blueprint.put("/api/camera-config")
    def save_general():
        config = update_general_settings(payload_object())
        manager.reload()
        return jsonify({"ok": True, "config": public_config(config)})

    @blueprint.post("/api/ip-cameras")
    def add_ip_camera():
        try:
            camera = upsert_ip_camera(payload_object(), authorize=require_camera_action,
                                      allow_restore=lambda identity: resource_allowed(g.account, 'cam_cameras', identity))
        except CameraInputError as error:
            return jsonify({"error": str(error)}), 400
        manager.reload()
        return jsonify({"ok": True, "camera": {"id": camera["id"]}}), 201

    @blueprint.put("/api/ip-cameras/<camera_id>")
    def edit_ip_camera(camera_id: str):
        try:
            camera = upsert_ip_camera(payload_object(), camera_id)
        except KeyError:
            return jsonify({"error": "Camera not found"}), 404
        except CameraInputError as error:
            return jsonify({"error": str(error)}), 400
        manager.reload()
        return jsonify({"ok": True, "camera": {"id": camera["id"]}})

    @blueprint.delete("/api/ip-cameras/<camera_id>")
    def remove_ip_camera(camera_id: str):
        if not delete_ip_camera(camera_id):
            return jsonify({"error": "Camera not found"}), 404
        manager.reload()
        return jsonify({"ok": True})

    @blueprint.post('/api/ip-cameras/<camera_id>/restore')
    def restore_ip_camera(camera_id):
        try:
            camera=restore_camera(camera_id)
        except KeyError:
            return jsonify(error='Камера не найдена'),404
        except CameraInputError as error:
            return jsonify(error=str(error)),400
        manager.reload()
        return jsonify(ok=True,camera={'id':camera['id']})

    @blueprint.get("/api/recordings")
    def recordings():
        ids = allowed_ids(g.account, 'cam_cameras')
        return jsonify(recordings=list_recordings(camera_ids=set(ids) if ids is not None else None))

    @blueprint.get("/api/recordings/<path:filename>")
    def recording_file(filename: str):
        ids = allowed_ids(g.account, 'cam_cameras')
        target = resolve_recording(filename, camera_ids=set(ids) if ids is not None else None)
        if target is None:
            return jsonify({"error": "Recording not found"}), 404
        return send_file(target, mimetype="video/mp4", conditional=True)

    @blueprint.get("/api/archive")
    def archive():
        try:
            ids = archive_ids()
            return jsonify(cameras=[camera for camera in archive_cameras() if ids is None or camera['camera'] in ids])
        except OSError as error:
            return jsonify(error=str(error)), 503

    @blueprint.get("/api/archive/<camera_id>")
    def archive_timeline(camera_id):
        ids = archive_ids()
        if ids is not None and camera_id not in ids:
            return jsonify(error='Камера не найдена'), 404
        try:
            start = float(request.args.get('start', time.time() - 86400))
            end = float(request.args.get('end', time.time()))
        except (ValueError, TypeError):
            return jsonify(error='Некорректный период'), 400
        if not all(map(math.isfinite, (start, end))) or end <= start or end - start > 90000:
            return jsonify(error='Выберите период не больше суток'), 400
        try:
            return jsonify(clips=archive_clips(camera_id, start, end))
        except OSError as error:
            return jsonify(error=str(error)), 503

    @blueprint.get("/api/archive-files/<path:filename>")
    def archive_file(filename):
        try:
            target = resolve_archive_file(filename, camera_ids=archive_ids())
        except OSError:
            target = None
        if target is None:
            return jsonify(error='Запись не найдена'), 404
        return send_file(target, mimetype='video/mp4', conditional=True)

    return blueprint
