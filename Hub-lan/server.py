import os
import sys
import threading
from ipaddress import ip_address
from time import sleep, time
from pathlib import Path
from urllib.parse import urlsplit
from flask import (
    Flask,
    g,
    has_request_context,
    jsonify,
    render_template,
    request,
    url_for
)

from modules.config_loader import (
    load_settings,
    save_settings
)

from modules.site_loader import (
    load_sites
)

from modules.status_checker import (
    is_online
)

from modules.project_launcher import (
    is_project_running,
    has_startup_process,
    launch_project,
    reap_exited_projects,
    startup_process_times,
    stop_project
)

import socket


BASE_DIR = Path(__file__).resolve().parent.parent

sys.path.append(
    str(BASE_DIR / "Common")
)

from common_config import CONFIG_DIR, JsonStructureError, sync_module_accounts
BACKUP_DIR = CONFIG_DIR / "backups"
from common_config import get_site_project_path
from common_config import get_site_startup_files
from common_config import load_sites_data
from common_config import edit_site_category, update_site_card, update_site_category, update_sites_data
from common_config import get_service_title
from service_addresses import service_url
from common_config import install_flask_error_logging
from audit_logging import log_event, log_service_started
from modules.auth import COOKIE_NAME, install_auth
from modules.login_status import install_login_status
from modules.catalog_info import DIRECTORY_CATALOGS, install_directory_catalog_routes
from modules.music_catalog import install_music_catalog_routes
from modules.video_catalog import install_video_catalog_routes
from modules.board import install_board_routes
from modules.share import install_share_routes
from modules.journals import install_journal_routes
from modules.updates import install_update_routes, update_in_progress
from modules.start_guard import serialize_starts, serialize_lifecycle
from modules.autostart import AutostartSupervisor
from modules.config_backup import BACKUP_CATALOGS, create_backup, install_backup_archive_routes
from modules.module_manager import ModuleManager, install_module_routes, module_icon_url
from modules.module_gateway import ENDPOINT as MODULE_GATEWAY, gateway_restart_environment, install_module_gateway


SERVICE_ID = "hub"


def get_site_port(site):

    port = site.get("port")

    if port in (None, ""):
        return None

    return int(port)


def is_site_running(site):
    port = site.get('hub_module', {}).get('backend_port') or get_site_port(site)

    if site.get('hub_module') and not module_has_process(site):
        return False
    if site.get('hub_module') and port is None:
        return True
    if port is None:
        path = get_site_project_path(site)
        return bool(path and is_project_running(path, discover=True, remembered=False))

    # Встроенные сервисы Flask слушают 0.0.0.0, поэтому одной проверки через loopback
    # достаточно и она работает быстрее, чем обход всех локальных адресов.
    # Не переходим здесь к поиску процессов. /api/status опрашивает каждую карточку.
    return is_online(
        "127.0.0.1",
        port
    )


def module_has_process(site):
    path = get_site_project_path(site)
    return bool(path and has_startup_process(path, get_site_startup_files(site)))


def stop_site(site, path=None):
    path = path or get_site_project_path(site)
    if site.get('hub_module', {}).get('backend_port'):
        from modules.module_web import stop_gateway
        stop_gateway(site['id'])
    return stop_project(path, None if site.get('hub_module') else get_site_port(site))


def start_module(site):
    return launch_project(get_site_project_path(site), get_site_startup_files(site), service_id=site['id'])


def prepare_site_for_api(site, local_ip):

    site = dict(site)
    site["name"] = (
        site.get("name") or
        site.get("title") or
        site.get("id") or
        "SERVICE"
    )
    site["description"] = site.get("description") or ""
    site["icon_url"] = module_icon_url(site)

    if get_site_port(site) is None:
        for key in ('port', 'host', 'url'):
            site.pop(key, None)
    else:
        if site.get('hub_module', {}).get('hub_auth') and not site['hub_module'].get('backend_port'):
            site['url'] = url_for(MODULE_GATEWAY, site_id=site['id'])
            site['host'] = urlsplit(request.host_url).hostname or local_ip
        else:
            path = '/' if site.get('hub_module', {}).get('backend_port') else ''
            address = local_ip
            if path and has_request_context():
                try:
                    address = str(ip_address(urlsplit(request.host_url).hostname))
                except ValueError:
                    pass
            site["url"] = service_url(site['id'], path, fallback_host=address,
                                      fallback_port=site['port'], same_zone_only=True)
            site["host"] = urlsplit(site["url"]).hostname or local_ip

    return public_site_fields(site)


def public_site_fields(site):
    if g.account["is_admin"]:
        return site
    keys = {"id", "name", "title", "description", "category", "category_id", "icon", "icon_url", "host", "port", "url"}
    return {key: value for key, value in site.items() if key in keys}


def visible_sites(*, include_category_ids=False):
    sites = load_sites(include_category_ids=include_category_ids)
    if g.account["is_admin"]:
        return sites
    allowed = g.account["allowed_services"]
    from account_auth import ADMIN_ONLY_SERVICES
    return [site for site in sites if site.get("id") in allowed and site.get("id") not in ADMIN_ONLY_SERVICES]


def get_local_ip():

    try:

        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        sock.connect(
            ("8.8.8.8", 80)
        )

        ip = sock.getsockname()[0]

        sock.close()

        return ip

    except:

        return "127.0.0.1"

settings = load_settings()


def get_server_ip():

    network = load_settings().get(
        "network",
        {}
    )

    server_ip = (
        network.get(
            "server",
            ""
        )
    ).strip()

    if server_ip:
        return server_ip

    lan_prefix = (
        network.get(
            "lan_prefix",
            ""
        )
    )

    if not lan_prefix:
        # Если подсеть не указана, используем маршрутизацию хоста. Адреса сети разработки сюда не подставляем.
        return get_local_ip()

    try:

        host_ips = socket.gethostbyname_ex(
            socket.gethostname()
        )[2]

        for ip in host_ips:

            if ip.startswith(
                lan_prefix
            ):

                return ip

    except:

        pass

    try:

        gateway_ip = (
            lan_prefix +
            "1"
        )

        sock = socket.socket(
            socket.AF_INET,
            socket.SOCK_DGRAM
        )

        sock.connect(
            (gateway_ip, 80)
        )

        ip = sock.getsockname()[0]

        sock.close()

        if ip.startswith(
            lan_prefix
        ):

            return ip

    except:

        pass

    return get_local_ip()


def stop_hub_with_guard_error():

    full_message = "[BOOT] START FAILED"

    print("=" * 70)
    print(full_message)
    print("=" * 70)

    try:
        write_common_log(
            "hublan",
            "LOCAL",
            "BOOT",
            "START FAILED"
        )

    except Exception:

        pass

    raise SystemExit(1)


def validate_hub_start_guard():

    if settings.get(
        "pass",
        False
    ):

        return

    guard = settings["startup_guard"]
    file_name = Path(guard["file"]).name
    expected_size = guard["size"]

    target_file = (
        CONFIG_DIR /
        file_name
    )

    if not target_file.is_file():

        stop_hub_with_guard_error()

    if not isinstance(
        expected_size,
        int
    ):

        stop_hub_with_guard_error()

    actual_size = target_file.stat().st_size

    if actual_size != expected_size:

        stop_hub_with_guard_error()


validate_hub_start_guard()

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 1024 * 1024


@app.template_global()
def hub_favicon_interval_ms():
    return load_settings()['ui']['favicon_interval_ms']


# Необязательная тема из Project/!theme. Для её оформления сайт не зависит от Common.
try:
    from pathlib import Path as _ThemePath
    _theme_file = _ThemePath(__file__).resolve().parents[1] / 'Project' / '!theme' / 'site.py'
    if _theme_file.is_file():
        from runpy import run_path as _theme_run
        _theme_run(str(_theme_file))['install'](app)
except Exception as _theme_error:
    app.logger.warning('Optional theme unavailable (%s)', type(_theme_error).__name__)
# Конец подключения необязательной темы.
install_auth(app)
install_login_status(app, load_sites, is_site_running)
install_directory_catalog_routes(app)
install_backup_archive_routes(app, BACKUP_DIR)
install_music_catalog_routes(app)
install_video_catalog_routes(app)
install_board_routes(app)
install_share_routes(app)
install_journal_routes(app)
install_update_routes(app)

install_flask_error_logging(
    app,
    "hublan"
)

def write_log(action, text=""):
    client_ip = request.remote_addr if has_request_context() else "server"
    log_event(SERVICE_ID, action, text, client_ip)


autostart_supervisor = AutostartSupervisor(
    sites=load_sites, online=is_site_running, project_path=get_site_project_path,
    startup_files=get_site_startup_files, has_process=has_startup_process,
    launch=launch_project, log=write_log, reap=reap_exited_projects,
)
module_manager = ModuleManager(BASE_DIR, running=is_site_running, has_process=module_has_process,
                               stop=stop_site, start=start_module,
                               update_busy=lambda: update_in_progress(consider_queue=True))
app.extensions['hub_modules_busy'] = lambda: module_manager.job is not None
install_module_routes(app, module_manager)
install_module_gateway(app, is_site_running, COOKIE_NAME)


def create_config_backup(*, catalogs=None, include_modules=True):
    modules_config = BASE_DIR / 'Modules_config' if include_modules else None
    target = create_backup(CONFIG_DIR, BACKUP_DIR, catalogs=catalogs, modules_config=modules_config,
                           backup_limit=load_settings()['backup_limit'])

    write_log(
        "CONFIG_BACKUP_CREATED",
        f"name={target.name}"
    )

    return target


@app.route("/")
def index():

    return render_template(

        "index.html",

        settings=load_settings(),

        page_title=get_service_title(
            SERVICE_ID,
            "HUB"
        )

    )


@app.route("/api/sites")
def api_sites():

    sites = visible_sites(include_category_ids=True)

    local_ip = get_server_ip()

    return jsonify(
        [
            prepare_site_for_api(
                site,
                local_ip
            )
            for site in sites
        ]
    )


@app.get("/api/sites/config")
def api_sites_config():
    return jsonify(load_sites_data())


@app.patch("/api/sites/<site_id>/card")
def api_update_site_card(site_id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"name", "description"}:
        return jsonify(error="Укажите название и подпись сервиса"), 400
    try:
        card = update_site_card(site_id, payload["name"], payload["description"])
    except JsonStructureError:
        raise
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except KeyError:
        return jsonify(error="Сервис не найден"), 404
    write_log("SERVICE_CARD_UPDATED", f"service_id={site_id}")
    return jsonify(card)


@app.post("/api/sites/categories")
@app.patch("/api/sites/<site_id>/category")
def api_update_site_category(site_id=None):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or set(payload) != {"category"}:
        return jsonify(error="Укажите категорию"), 400
    try:
        data = update_site_category(payload["category"], site_id=site_id)
    except JsonStructureError:
        raise
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except KeyError:
        return jsonify(error="Сервис не найден"), 404
    if site_id is None:
        write_log("SERVICE_CATEGORY_CREATED", payload["category"].strip())
    else:
        write_log("SERVICE_CATEGORY_UPDATED", f"service_id={site_id} category={payload['category'].strip()}")
    return jsonify(data)


@app.route("/api/sites/categories", methods=["PATCH", "DELETE"])
def api_edit_site_category():
    payload = request.get_json(silent=True)
    renaming = request.method == "PATCH"
    keys = {"category", "name"} if renaming else {"category"}
    if not isinstance(payload, dict) or set(payload) != keys or not all(isinstance(value, str) for value in payload.values()):
        return jsonify(error="Укажите категорию и новое название" if renaming else "Укажите категорию"), 400
    previous = payload["category"].strip()
    name = payload["name"].strip() if renaming else None
    try:
        data = edit_site_category(previous, name)
    except JsonStructureError:
        raise
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except KeyError:
        return jsonify(error="Категория не найдена"), 404
    if renaming:
        write_log("SERVICE_CATEGORY_RENAMED", f"{previous} -> {name}")
    else:
        write_log("SERVICE_CATEGORY_DELETED", previous)
    return jsonify(data)


@app.route(
    "/api/autostart",
    methods=["POST"]
)
@serialize_lifecycle
def api_set_autostart():

    payload = request.get_json(
        silent=True
    ) or {}
    if not isinstance(payload, dict):
        return jsonify(error="Некорректный запрос"), 400
    raw_ids = payload.get("ids")
    enabled = payload.get("enabled")

    if (
        not isinstance(raw_ids, list) or
        not raw_ids or
        not isinstance(enabled, bool)
    ):

        write_log(
            "ACTION_FAILED",
            "operation=AUTOSTART_CHANGED status=400 reason=invalid_request"
        )

        return jsonify({
            "success": False,
            "message": "ids list and enabled boolean are required",
        }), 400

    requested_ids = {
        str(site_id).strip().lower()
        for site_id in raw_ids
        if str(site_id).strip()
    }
    updated = []
    missing = []

    def update_autostart(data):

        known_ids = set()

        for site in data.get("sites", []):

            site_id = str(
                site.get("id") or ""
            ).strip()
            known_ids.add(site_id.lower())

            if site_id.lower() not in requested_ids:

                continue

            site["autostart"] = enabled
            updated.append(site_id)

        missing.extend(
            sorted(requested_ids - known_ids)
        )

    update_sites_data(update_autostart)

    for site_id in updated:
        autostart_supervisor.resume(site_id)

    if updated:

        write_log(
            "AUTOSTART_CHANGED",
            f"enabled={enabled} service_ids={','.join(updated)}"
        )

    return jsonify({
        "success": not missing,
        "updated": updated,
        "missing": missing,
        "enabled": enabled,
    })

@app.route(
    "/api/autostart/<site_id>",
    methods=["POST"]
)
@serialize_lifecycle
def api_toggle_autostart(site_id):

    state = {
        "found": False,
        "autostart": False,
    }

    def toggle_autostart(data):

        for site in data.get(
            "sites",
            []
        ):

            if site.get("id") != site_id:

                continue

            site["autostart"] = not site.get(
                "autostart",
                False
            )
            state["found"] = True
            state["autostart"] = site["autostart"]
            break

    update_sites_data(toggle_autostart)

    if state["found"]:

        autostart_supervisor.resume(site_id)

        write_log(
            "AUTOSTART_CHANGED",
            f"service_id={site_id} enabled={state['autostart']}"
        )

        return jsonify({
            "success": True,
            "id": site_id,
            "autostart": state["autostart"]
        })

    return jsonify({
        "success": False,
        "message": "SITE NOT FOUND"
    }), 404

@app.route("/api/settings")
def api_settings():

    return jsonify(
        load_settings()
    )


@app.route(
    "/api/backups/create",
    methods=["POST"]
)
def api_backup_create():

    selection = {}
    if request.is_json or request.get_data():
        data = request.get_json(silent=True)
        if (not isinstance(data, dict) or set(data) != {'catalogs', 'modules_config'}
                or type(data['modules_config']) is not bool or not isinstance(data['catalogs'], list)
                or len(data['catalogs']) > len(BACKUP_CATALOGS)
                or not all(isinstance(name, str) and name in BACKUP_CATALOGS for name in data['catalogs'])):
            return jsonify(success=False, message='Некорректный состав резервной копии'), 400
        selection = {'catalogs': data['catalogs'], 'include_modules': data['modules_config']}
    path = create_config_backup(**selection)

    return jsonify({

        "success": True,

        "path": str(path),

        "name": path.name

    })


@app.route("/api/status")
def api_status():

    result = {}

    for site in visible_sites():

        result[
            site["id"]
        ] = is_site_running(site)

    return jsonify(
        result
    )


@app.get("/api/service-uptimes")
def api_service_uptimes():
    sites = load_sites()
    targets = {}
    for site in sites:
        path = get_site_project_path(site)
        if path is not None:
            targets[site["id"]] = (path, get_site_startup_files(site))
    started = startup_process_times(targets)
    now = time()
    result = []
    for site in sites:
        identity = site["id"]
        created = started.get(identity)
        port = get_site_port(site)
        running = created is not None if port is None else is_site_running(site)
        state = "running" if running else "starting" if created is not None else "stopped"
        result.append({
            "id": identity,
            "name": site.get("name") or site.get("title") or identity,
            "description": site.get("description") or "",
            "icon_url": module_icon_url(site),
            "state": state,
            "uptime_seconds": max(0, int(now - created)) if running and created is not None else None,
            "manageable": identity in targets,
        })
    return jsonify(result)


@app.route(
    "/api/settings",
    methods=["POST"]
)
def api_save_settings():

    candidate = request.get_json(silent=True)

    if not isinstance(candidate, dict):

        write_log(
            "ACTION_FAILED",
            "operation=SETTINGS_SAVED status=400 reason=invalid_json_object"
        )

        return jsonify({

            "success": False,

            "message": "SETTINGS MUST BE A JSON OBJECT"

        }), 400

    try:

        save_settings(candidate)

    except JsonStructureError as error:

        write_log(
            "ACTION_FAILED",
            f"operation=SETTINGS_SAVED status=400 error={type(error).__name__}"
        )

        return jsonify({

            "success": False,

            "message": str(error)

        }), 400

    write_log(
        "SETTINGS_SAVED",
        "fields=" + ",".join(sorted(candidate))
    )

    return jsonify({

        "success": True

    })

@app.route(
    "/api/start/<site_id>",
    methods=["POST"]
)
@serialize_starts
def api_start(site_id):

    sites = load_sites()

    for site in sites:

        if site["id"] != site_id:

            continue

        project_path = get_site_project_path(
            site
        )

        if project_path is None:

            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_START service_id={site_id} reason=path_not_set"
            )

            return jsonify({

                "success": False,

                "message": "SITE PATH NOT SET"

            })

        if is_site_running(site):

            autostart_supervisor.resume(site_id)
            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_START service_id={site_id} reason=already_running"
            )

            return jsonify({

                "success": True,

                "message": "ALREADY RUNNING"

            })

        if has_startup_process(project_path, get_site_startup_files(site)):
            autostart_supervisor.resume(site_id)
            return jsonify(success=True, message="ALREADY STARTING")

        autostart_supervisor.resume(site_id)
        success, message = launch_project(

            str(project_path),

            get_site_startup_files(site),
            service_id=site["id"]

        )

        if success:
            write_log("SERVICE_START", f"service_id={site['id']}")
        else:
            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_START service_id={site['id']} reason={str(message)[:120]}"
            )

        return jsonify({

            "success": success,

            "message": message if g.account["is_admin"] else ("STARTED" if success else "START FAILED")

        })

    write_log(
        "ACTION_FAILED",
        f"operation=SERVICE_START service_id={site_id} reason=site_not_found"
    )
    return jsonify({

        "success": False,

        "message": "SITE NOT FOUND"

    })

@app.route(
    "/api/restart/<site_id>",
    methods=["POST"]
)

@serialize_lifecycle
def api_restart(site_id):

    sites = load_sites()

    for site in sites:

        if site["id"] != site_id:

            continue

        project_path = get_site_project_path(
            site
        )

        if project_path is None:

            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_RESTART service_id={site_id} reason=path_not_set"
            )

            return jsonify({

                "success": False,

                "message": "SITE PATH NOT SET"

            })

        autostart_supervisor.resume(site_id)
        stop_site(site, project_path)

        success, message = launch_project(

            str(project_path),

            get_site_startup_files(site),
            service_id=site["id"]

        )

        if success:
            write_log("SERVICE_RESTART", f"service_id={site['id']}")
        else:
            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_RESTART service_id={site['id']} reason={str(message)[:120]}"
            )

        return jsonify({

            "success": success,

            "message": message

        })

    write_log(
        "ACTION_FAILED",
        f"operation=SERVICE_RESTART service_id={site_id} reason=site_not_found"
    )
    return jsonify({

        "success": False,

        "message": "SITE NOT FOUND"

    })

@app.route(
    "/api/stop/<site_id>",
    methods=["POST"]
)
@serialize_lifecycle
def api_stop(site_id):

    sites = load_sites()

    for site in sites:

        if site["id"] != site_id:

            continue

        project_path = get_site_project_path(
            site
        )

        if project_path is None:

            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_STOP service_id={site_id} reason=path_not_set"
            )

            return jsonify({

                "success": False,

                "message": "SITE PATH NOT SET"

            })

        autostart_supervisor.pause(site_id)
        success = stop_site(site, project_path)

        if success:
            write_log("SERVICE_STOP", f"service_id={site['id']}")
        else:
            write_log(
                "ACTION_FAILED",
                f"operation=SERVICE_STOP service_id={site['id']} reason=not_running_or_stop_failed"
            )

        return jsonify({
            "success": success
        })

    write_log(
        "ACTION_FAILED",
        f"operation=SERVICE_STOP service_id={site_id} reason=site_not_found"
    )
    return jsonify({

        "success": False

    })


@app.route(
    "/api/stop-all",
    methods=["POST"]
)
@serialize_lifecycle
def api_stop_all():

    stopped = []
    skipped = []

    for site in load_sites():

        autostart_supervisor.pause(site['id'])
        project_path = get_site_project_path(
            site
        )

        if project_path is None:

            skipped.append(
                site["id"]
            )

            continue

        if stop_site(site, project_path):

            stopped.append(
                site["id"]
            )

    write_log(
        "STOP_ALL",
        "stopped=" + (",".join(stopped) if stopped else "none") +
        " skipped=" + (",".join(skipped) if skipped else "none")
    )

    return jsonify({

        "success": True,

        "stopped": stopped,

        "skipped": skipped

    })


@app.route(
    "/api/restart-all",
    methods=["POST"]
)
@serialize_lifecycle
def api_restart_all():
    running_sites = []

    # Делаем снимок перед остановкой. Выключенные сервисы должны остаться выключенными.
    # Этот маршрут перезапускает только сервисы, которые уже работали.
    for site in load_sites():

        if not is_site_running(site):

            continue

        project_path = get_site_project_path(
            site
        )

        if project_path is not None:

            running_sites.append(
                (site, project_path)
            )

    for site, project_path in running_sites:

        autostart_supervisor.resume(site['id'])
        stop_site(site, project_path)

    if running_sites:

        sleep(0.25)

    restarted = []
    failed = {}

    for site, project_path in running_sites:

        success, message = launch_project(
            str(project_path),
            get_site_startup_files(site),
            service_id=site["id"]
        )

        if success:

            restarted.append(
                site["id"]
            )

        else:

            failed[site["id"]] = message

    write_log(
        "RESTART_ALL",
        "restarted=" + (",".join(restarted) if restarted else "none") +
        " failed=" + (",".join(sorted(failed)) if failed else "none")
    )

    return jsonify({

        "success": not failed,

        "restarted": restarted,

        "failed": failed

    })

@app.route(
    "/restart-hub",
    methods=["POST"]
)
def restart_hub():
    if module_manager.job is not None:
        return jsonify(error='Дождитесь завершения операции с модулем'), 409

    write_log(
        "HUB_RESTART"
    )

    def replace_process():
        sleep(0.75)
        server_file = str(Path(__file__).resolve())
        os.chdir(str(Path(server_file).parent))
        os.execve(sys.executable, [sys.executable, "-B", server_file], gateway_restart_environment())

    threading.Thread(target=replace_process, name="hub-restart", daemon=True).start()

    return jsonify({
        "success": True
    })

@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404

@app.route("/settings")
def settings_page():
    return render_template(
        "settings.html",
        page_title=get_service_title(f"{SERVICE_ID}_settings", "HUB SETTINGS"),
        directory_catalogs=[(key, title, icon, False) for key, (title, icon, _) in DIRECTORY_CATALOGS.items()],
        backup_catalogs=BACKUP_CATALOGS,
    )

def delayed_autostart_sites():
    while update_in_progress():
        sleep(1)
    autostart_supervisor.run(initial_delay=5)

if __name__ == "__main__":
    try:
        module_manager.reconcile()
    except Exception as error:
        module_manager.log('Восстановление модулей не завершилось: ' + type(error).__name__)
    sync_module_accounts()
    try:
        module_manager.restore_gateways()
    except Exception as error:
        module_manager.log('Восстановление шлюзов не завершилось: ' + type(error).__name__)
    host = settings["hub"]["host"]

    port = settings["hub"]["port"]

    print("=" * 50)
    print("Hub_LII")
    print("=" * 50)
    print(f"HOST: {host}")
    print(f"PORT: {port}")
    print("=" * 50)
    log_service_started(SERVICE_ID, host, port)
    threading.Thread(
        target=delayed_autostart_sites,
        name="hub-autostart",
        daemon=True
    ).start()
    app.run(
        host=host,
        port=port,
        debug=False
    )
