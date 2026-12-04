"""Проверяем права при разрешении корня диска и перед каждым изменяющим запросом."""
import os
from pathlib import Path
from threading import BoundedSemaphore

from flask import g, request
from drive_core import DriveError, DriveStorage
from service_auth import install_service_auth
from account_access_rules import action_allowed
from drive_pins import personal_pins, save_personal_pins

IS_WINDOWS = os.name == "nt"

READ_ENDPOINTS = {"index", "drive_api.status", "drive_api.roots",
                  "drive_api.delete_policy",
                  "drive_api.taskbar_pins", "drive_api.list_folder", "drive_api.search", "drive_api.disk_usage",
                  "drive_api.preview", "drive_api.serve_file", "drive_api.audio_cover",
                  "drive_api.download"}
WRITES = {"drive_api.upload": "upload", "drive_api.delete": "delete",
          "drive_api.mkdir": "modify", "drive_api.create_file": "modify",
          "drive_api.rename": "modify", "drive_api.save_text": "modify"}


def is_admin():
    return getattr(g, "account", {}).get("is_admin") is True


def protected_volume(path):
    target = Path(path)
    if IS_WINDOWS:
        return target.drive.casefold() in {"c:", DriveStorage.system_drive_path().drive.casefold()}
    try:
        return target.stat().st_dev == Path("/").stat().st_dev
    except OSError:
        return True


class AuthorizedDriveStorage(DriveStorage):
    def configured_roots(self):
        if is_admin():
            return super().configured_roots()
        allowed = getattr(g, "account", {}).get("drive_permissions", {}).get("roots", [])
        if not allowed:
            return []
        # Фильтруем до разрешения пути и чтения атрибутов. Недоступные и найденные при обходе диски не проверяем.
        config = dict(self.config, discover_host_drives=False,
                      roots=[root for root in self.config.get("roots", []) if isinstance(root, dict)
                             and str(root.get("id") or "").strip().lower() in allowed])
        return [root for root in DriveStorage(config).configured_roots() if root['id'] in allowed]

    def taskbar_pins(self):
        allowed = {root["id"] for root in self.configured_roots()}
        return [pin for pin in personal_pins() if pin["rootId"] in allowed]

    def set_taskbar_pins(self, value):
        allowed = {root["id"] for root in self.configured_roots()}
        return save_personal_pins(value, allowed)

    def permissions_for(self, root):
        if self.read_only:
            return dict(upload=False, delete=False, modify=False)
        if is_admin():
            return dict(upload=True, delete=True, modify=True)
        # Защищаем C: и фактический системный том, включая настроенные подпапки.
        protected = protected_volume(root["path"])
        rights = getattr(g, "account", {}).get("drive_permissions", {})
        return {key: not protected and rights.get(key) is True for key in ("upload", "delete", "modify")}


def install_drive_access(app, storage):
    upload_slots = BoundedSemaphore(2)

    def prepare_upload():
        if request.endpoint != 'drive_api.upload' or request.method != 'POST':
            return
        if not is_admin() and not g.account.get('drive_permissions', {}).get('upload'):
            raise DriveError('Загрузка запрещена', 403)
        if not upload_slots.acquire(blocking=False):
            raise DriveError('Слишком много одновременных загрузок', 503)
        g.drive_upload_slot = True
        request.max_content_length = storage.config['max_upload_mb'] * 1024 * 1024

    install_service_auth(app, "drivelan", user_endpoints=READ_ENDPOINTS,
                         user_actions={(endpoint, "POST") for endpoint in WRITES}
                         | {("drive_api.update_taskbar_pins", "PUT")}, before_csrf=prepare_upload)

    @app.teardown_request
    def release_upload(_error):
        if g.pop('drive_upload_slot', False):
            upload_slots.release()

    @app.context_processor
    def drive_download_controls():
        return {'can_drive_download': action_allowed(getattr(g, 'account', None) or {}, 'drive_download')}

    @app.before_request
    def check_drive_write():
        if request.endpoint == 'drive_api.download' and not action_allowed(g.account, 'drive_download'):
            g.auth_audit = {'action': 'ACCESS_DENIED', 'reason': 'drive_download_required'}
            raise DriveError('Скачивание запрещено', 403)
        action = WRITES.get(request.endpoint)
        if action and request.method == "POST":
            data = request.form if action == "upload" else request.get_json(silent=True)
            if not hasattr(data, "get"):
                raise DriveError("Некорректный запрос", 400)
            root = storage.get_root(data.get("root"))
            if not storage.permissions_for(root)[action]:
                g.auth_audit = {"action": "ACCESS_DENIED", "reason": "drive_permission_required"}
                raise DriveError("Действие запрещено для этого диска", 403)

    @app.errorhandler(DriveError)
    def drive_access_error(error):
        return {"ok": False, "error": str(error)}, error.status
