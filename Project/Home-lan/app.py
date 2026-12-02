import sys
from pathlib import Path

from flask import Flask, abort, g, jsonify, render_template, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
sys.path.append(str(BASE_DIR.parents[1] / "Common"))

from common_config import get_service_port, get_service_title, install_flask_error_logging
from audit_logging import install_flask_action_logging
from service_auth import install_service_auth
from service_permissions.homelan import home_can_open_settings, home_settings_allowed
from account_access_rules import action_allowed
from homelan.access import endpoint_allowed
from service_links import install_service_links
from homelan.core import HomeCore
from homelan.api import routes
from homelan.scenario_api import routes as scenario_routes
from homelan.automation.api import routes as automation_routes
from homelan.api_sources_api import routes as api_source_routes
from homelan.monitoring_api import routes as monitoring_routes
from homelan.update_api import routes as update_routes
from homelan.alerts_api import routes as alerts_routes
from homelan.connection_api import routes as connection_routes
from homelan.history_api import routes as history_routes
from homelan.models import HomeError
from homelan.device_icons import available_device_icons, default_device_icon
from homelan.lifecycle import serve

SERVICE_ID = "homelan"


def create_app(core=None):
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
    app.json.ensure_ascii = False
    core = core or HomeCore()
    app.extensions['homelan_core'] = core
    app.config['MAX_CONTENT_LENGTH'] = 256 * 1024
    install_service_links(app)
    install_service_auth(app, SERVICE_ID, user_endpoints={"index", "settings", "favicon", "home.status", "home.devices", "home.rooms", "home.get_command", "scenarios.listing", "scenarios.get_run", "automation.listing", "automation.state", "monitoring.supervisor_status", "history.listing"},
                         user_actions={("home.command", "POST"),("home.cancel_command", "POST"),("scenarios.run", "POST"),("scenarios.cancel", "POST"),("automation.launch", "POST"),("automation.dashboard_launch", "POST"),("automation.dashboard_switch", "POST"),("automation.control", "POST")},
                         admin_permission=home_settings_allowed, endpoint_permission=endpoint_allowed)
    app.register_blueprint(routes(core))
    app.register_blueprint(scenario_routes(core))
    app.register_blueprint(automation_routes(core))
    app.register_blueprint(api_source_routes(core))
    app.register_blueprint(monitoring_routes(core))
    app.register_blueprint(update_routes(core))
    app.register_blueprint(alerts_routes(core))
    app.register_blueprint(connection_routes(core))
    app.register_blueprint(history_routes(core))
    install_flask_error_logging(app, SERVICE_ID)
    install_flask_action_logging(app, SERVICE_ID)

    @app.get("/")
    def index():
        return render_template("index.html", page_title=get_service_title(SERVICE_ID, "HOMELAN"))

    @app.get("/settings")
    def settings():
        if not home_can_open_settings(g.account):
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "admin_required"}
            abort(404)
        return render_template("settings.html", page_title=get_service_title(SERVICE_ID, "HOMELAN"),
            settings_rights=dict(general=home_settings_allowed(g.account),
                                 scenarios=action_allowed(g.account, 'home_edit_scenarios'),
                                 components=action_allowed(g.account, 'home_components'),
                                 alerts=action_allowed(g.account, 'home_relays')),
            default_device_icon=default_device_icon(available_device_icons()))

    @app.get("/favicon.ico")
    def favicon():
        return send_from_directory(BASE_DIR / "static/icons", "home.ico")

    @app.errorhandler(HomeError)
    def home_error(error):
        if error.code == 'FORBIDDEN':
            g.auth_audit = {"action": "ACCESS_DENIED", "reason": "home_permission_required"}
        return jsonify(error=str(error), code=error.code), error.status

    @app.errorhandler(404)
    def page_not_found(error):
        if request.path.startswith("/api/"):
            return jsonify(ok=False, error="Not found"), 404
        return render_template(
            "404.html",
            page_title=get_service_title("homelan_404", "PAGE NOT FOUND"),
        ), 404

    return app


app = create_app()

if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    serve(app, "0.0.0.0", port)
