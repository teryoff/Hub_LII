import sys
from pathlib import Path

from flask import Flask, jsonify, render_template, request, send_file


ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "Common"))

from common_config import get_service_port, get_service_title, install_flask_error_logging
from service_links import install_service_links
from camera_access import install_camera_access
from audit_logging import install_flask_action_logging, log_service_started

from camera_manager import CameraManager
from routes import create_camera_blueprint


SERVICE_ID = "camlan"
APP_DIR = Path(__file__).resolve().parent

app = Flask(__name__)
# Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
try:
    from pathlib import Path as _ThemePath
    _theme_file = _ThemePath(__file__).resolve().parents[1] / '!theme' / 'site.py'
    if _theme_file.is_file():
        from runpy import run_path as _theme_run
        _theme_run(str(_theme_file))['install'](app)
except Exception as _theme_error:
    app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
# Конец подключения необязательной темы.
install_service_links(app)
install_camera_access(app)
install_flask_error_logging(app, SERVICE_ID)

camera_manager = CameraManager(APP_DIR / "static" / "icons" / "icon" / "OFFLINE.jpg")
app.register_blueprint(create_camera_blueprint(camera_manager))
install_flask_action_logging(app, SERVICE_ID)


@app.get("/favicon.ico")
def favicon():
    return send_file(APP_DIR / "static" / "icons" / "cam.ico")


@app.errorhandler(404)
def page_not_found(error):
    if request.path.startswith('/api/'):
        return jsonify(error="Not found"), 404
    return render_template(
        "404.html",
        page_title=get_service_title("camlan_404", "PAGE NOT FOUND"),
    ), 404


if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(host="0.0.0.0", port=port, threaded=True)
