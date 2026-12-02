import sys
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[2] / "Common"))

from flask import Flask
from flask import g, has_request_context
from flask import render_template
from flask import request
from flask import send_from_directory
from werkzeug.exceptions import HTTPException

from drive_api import api_error
from drive_api import create_drive_api


BASE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = BASE_DIR.parents[1]

from common_config import install_flask_error_logging
from common_config import get_service_title
from common_config import get_service_port
from drive_access import AuthorizedDriveStorage, install_drive_access
from service_links import install_service_links
from common_config import load_named_config
from audit_logging import install_flask_action_logging, log_service_started


SERVICE_ID = "drivelan"
def current_drive_config():
    if not has_request_context():
        return load_named_config(SERVICE_ID)
    if not hasattr(g, 'drive_config'):
        g.drive_config = load_named_config(SERVICE_ID)
    return g.drive_config


storage = AuthorizedDriveStorage(
    {},
    load_config=current_drive_config,
)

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
install_drive_access(app, storage)
install_service_links(app)
@app.before_request
def configure_upload_limit():
    request.max_content_length = current_drive_config()['max_upload_mb'] * 1024 * 1024
install_flask_error_logging(app, SERVICE_ID)
app.register_blueprint(create_drive_api(storage))
install_flask_action_logging(app, SERVICE_ID)


@app.route("/")
def index():
    return render_template("index.html", title=get_service_title(SERVICE_ID, "DRIVELAN"))


@app.route("/favicon.ico")
def favicon():
    return send_from_directory(BASE_DIR / "static" / "icons", "drive.ico")


@app.errorhandler(413)
def too_large(error):
    return api_error("Upload is larger than the configured limit", 413)


@app.errorhandler(404)
def not_found(error):
    if request.path.startswith("/api/"):
        return api_error("Not found", 404)
    return render_template("404.html", title=get_service_title("drivelan_404", "DRIVELAN - 404")), 404


@app.errorhandler(HTTPException)
def http_error(error):
    if request.path.startswith("/api/"):
        return api_error(error.description, error.code)
    return error


if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    app.run(host="0.0.0.0", port=port, threaded=True)
