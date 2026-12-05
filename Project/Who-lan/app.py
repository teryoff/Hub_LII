import subprocess
import sys
import os
from concurrent.futures import ThreadPoolExecutor
from ipaddress import ip_address, IPv4Network
from pathlib import Path
import re
from threading import BoundedSemaphore, Lock
from time import monotonic
from time import time

from flask import Flask
from flask import abort
from flask import render_template
from flask import request
from flask import send_file

sys.path.append(
    str(Path(__file__).resolve().parents[2] / "Common")
)

from common_config import get_service_port
from common_config import NETLAN_CATALOG_DIR
from service_links import install_service_links
from who_access import install_who_access, require_who_action
from common_config import install_flask_error_logging
from common_config import load_named_config
from common_config import update_named_config
from common_config import get_service_title
from schemas.who import normalize_subnet
from audit_logging import install_flask_action_logging, log_event, log_service_started
from who_records import archive_device, device_key, observed_mac, restore_device, update_observed_macs
from who_scanner import PeriodicScanner
from netlan_api import install_netlan_api
from netlan_monitor import NetlanMonitor
from netlan_store import NetlanCatalog


SERVICE_ID = "wholan"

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
install_who_access(app)
SCAN_LOCK = Lock()
SCAN_RUN_LOCK = Lock()
PING_SLOTS = BoundedSemaphore(8)
MAC_PATTERN = re.compile(r"^(?:[0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}$")
AFK_SECONDS = 7 * 60
DEVICE_ICON_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".svg"}
DEVICE_ICON_EXCLUDED_STEMS = {"face404", "fon404", "mob404"}
DEFAULT_DEVICE_ICON = "УСТРОЙСТВА.png"
PING_TIMEOUT_MS = 1000
PING_PROCESS_TIMEOUT_SECONDS = 3
LOCAL_NETWORKS = tuple(map(IPv4Network, (
    "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "169.254.0.0/16"
)))
IS_WINDOWS = os.name == "nt"
PING_LATENCY_PATTERN = re.compile(
    r"(?:время|time)\s*([=<])\s*(\d+)\s*(?:мс|ms)",
    re.IGNORECASE
)
PING_TTL_PATTERN = re.compile(r"ttl\s*[=:]\s*(\d+)", re.IGNORECASE)

install_flask_error_logging(app, SERVICE_ID)
install_flask_action_logging(app, SERVICE_ID)


def is_registered_device(device):
    ip = str(device.get("ip") or "").strip()
    name = str(device.get("name") or "").strip()
    return bool(name) and name != ip


def split_devices(devices):
    registered = []
    unregistered = []
    seen_ips = set()

    for device in devices:
        if not isinstance(device, dict):
            continue

        record = dict(device)
        ip = str(record.get("ip") or "").strip()
        if ip and ip in seen_ips:
            continue
        if ip:
            seen_ips.add(ip)

        target = registered if is_registered_device(record) else unregistered
        target.append(record)

    return registered, unregistered


def config_devices(config):
    return sorted(
        config["registered_devices"] + config["unregistered_devices"],
        key=device_sort_key
    )


def load_config():
    return load_named_config(SERVICE_ID)


def update_config(callback):
    return update_named_config(SERVICE_ID, callback)


netlan = NetlanMonitor(NetlanCatalog(NETLAN_CATALOG_DIR),
                       lambda: load_config()['netlan']['resources'], app.logger)
install_netlan_api(app, load_config, update_config, netlan)


def load_devices():
    return config_devices(load_config())


def device_state(device, now=None):
    if bool(device.get("online")):
        return "online"

    try:
        offline_since = float(device.get("offline_since") or 0)
    except (TypeError, ValueError):
        offline_since = 0

    current_time = time() if now is None else now
    if offline_since > 0 and current_time - offline_since < AFK_SECONDS:
        return "afk"
    return "offline"


def serialize_devices(devices, registered=None):
    now = time()
    return [
        {
            **device,
            "state": device_state(device, now),
            "registered": (
                is_registered_device(device)
                if registered is None
                else bool(registered)
            )
        }
        for device in devices
    ]


def device_api_payload(config):
    registered = serialize_devices(config["registered_devices"], True)
    unregistered = serialize_devices(config["unregistered_devices"], False)
    return {
        "devices": sorted(registered + unregistered, key=device_sort_key),
        "registered_devices": registered,
        "unregistered_devices": unregistered,
        "deleted_devices": [{**item,"deleted":True}
                            for item in serialize_devices(config.get('deleted_devices',[]))],
        "subnets": config["subnets"]
    }


def load_arp_table():
    command = ["arp", "-a"] if IS_WINDOWS else ["ip", "neighbour", "show"]
    try:
        output = subprocess.check_output(
            command,
            text=True,
            encoding="cp866" if IS_WINDOWS else "utf-8",
            errors="replace", timeout=3
        )
    except (OSError, subprocess.SubprocessError):
        return {}

    table = {}
    for line in output.splitlines():
        if not IS_WINDOWS and any(state in line.split() for state in ('FAILED','INCOMPLETE')):
            continue
        parts = line.split()
        if not parts or parts[0].count(".") != 3:
            continue
        if IS_WINDOWS and len(parts) >= 2:
            table[parts[0]] = parts[1]
        elif "lladdr" in parts:
            index = parts.index("lladdr")
            if index + 1 < len(parts):
                table[parts[0]] = parts[index + 1]

    return {ip:mac for ip,value in table.items() if (mac:=observed_mac(value))}


def ping_ip(ip):
    command = (["ping", "-n", "1", "-w", "300", ip] if IS_WINDOWS
               else ["ping", "-c", "1", "-W", "1", ip])
    try:
        result = subprocess.run(command, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, check=False,
                                timeout=PING_PROCESS_TIMEOUT_SECONDS)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.returncode == 0


def ping_is_usable():
    """Проверяем один раз перед сканированием, чтобы запрет ping не завершил все 254 задания."""
    return ping_ip("127.0.0.1") is not None


def device_sort_key(device):
    try:
        return tuple(int(part) for part in device["ip"].split("."))
    except (KeyError, TypeError, ValueError):
        return (999, 999, 999, 999)


def normalize_ip(value):
    try:
        parsed = ip_address(str(value or "").strip())
    except ValueError:
        return ""

    return str(parsed) if parsed.version == 4 else ""


def normalize_mac(value):
    mac = str(value or "").strip()
    if not MAC_PATTERN.fullmatch(mac):
        return ""
    return mac.replace(":", "-").lower()


def parse_ping_output(ip, returncode, output, duration_ms, forced_status=None):
    clean_output = str(output or "").strip()
    normalized_output = clean_output.casefold()
    reachable = returncode == 0 and forced_status is None

    if forced_status:
        status = forced_status
    elif reachable:
        status = "online"
    elif "недоступ" in normalized_output or "unreachable" in normalized_output:
        status = "unreachable"
    else:
        status = "timeout"

    latency_match = PING_LATENCY_PATTERN.search(clean_output)
    ttl_match = PING_TTL_PATTERN.search(clean_output)
    latency_ms = int(latency_match.group(2)) if latency_match else None
    latency_label = None
    if latency_match:
        prefix = "<" if latency_match.group(1) == "<" else ""
        latency_label = f"{prefix}{latency_ms} MS"

    ttl = int(ttl_match.group(1)) if ttl_match else None
    status_labels = {
        "online": "ONLINE",
        "timeout": "TIMEOUT",
        "unreachable": "UNREACHABLE",
        "error": "ERROR"
    }
    summary_parts = [status_labels.get(status, status.upper())]
    if latency_label:
        summary_parts.append(latency_label)
    if ttl is not None:
        summary_parts.append(f"TTL {ttl}")

    return {
        "ip": ip,
        "reachable": reachable,
        "status": status,
        "latency_ms": latency_ms,
        "latency_label": latency_label,
        "ttl": ttl,
        "output": " · ".join(summary_parts),
        "duration_ms": duration_ms
    }


def ping_device(ip):
    options = {
        "capture_output": True,
        "text": True,
        "encoding": "cp866" if IS_WINDOWS else "utf-8",
        "errors": "replace",
        "check": False,
        "timeout": PING_PROCESS_TIMEOUT_SECONDS
    }
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        options["creationflags"] = subprocess.CREATE_NO_WINDOW

    started_at = monotonic()
    try:
        command = (["ping", "-n", "1", "-w", str(PING_TIMEOUT_MS), ip]
                   if IS_WINDOWS else ["ping", "-c", "1", "-W", "1", ip])
        result = subprocess.run(command, **options)
        output = (result.stdout or result.stderr or "").strip()
        return parse_ping_output(
            ip,
            result.returncode,
            output[-6000:],
            int((monotonic() - started_at) * 1000)
        )
    except subprocess.TimeoutExpired as error:
        output = str(error.stdout or error.stderr or "").strip()
        return parse_ping_output(
            ip,
            1,
            output[-6000:],
            int((monotonic() - started_at) * 1000),
            forced_status="timeout"
        )
    except OSError as error:
        return parse_ping_output(
            ip,
            1,
            str(error),
            int((monotonic() - started_at) * 1000),
            forced_status="error"
        )


def available_device_icons():
    icons_folder = Path(app.static_folder) / "icons" / "icon"
    if not icons_folder.is_dir():
        return []

    return sorted(
        (
            path.name
            for path in icons_folder.iterdir()
            if path.is_file()
            and path.suffix.lower() in DEVICE_ICON_EXTENSIONS
            and path.stem.lower() not in DEVICE_ICON_EXCLUDED_STEMS
        ),
        key=str.casefold
    )


def normalize_device_icon(value):
    requested = Path(str(value or "").strip()).name
    available = available_device_icons()
    if requested in available:
        return requested
    if DEFAULT_DEVICE_ICON in available:
        return DEFAULT_DEVICE_ICON
    return available[0] if available else ""


class ScanInProgress(Exception):
    pass


def scan_network(*, wait=True):
    if not SCAN_RUN_LOCK.acquire(blocking=wait):
        raise ScanInProgress()
    try:
        config = load_config()
        subnets = config["subnets"]
        if not subnets:
            if not config['registered_devices']:
                return config_devices(config)
            arp_table = load_arp_table()
            with SCAN_LOCK:
                def refresh_macs(current):
                    update_observed_macs(current['registered_devices'], arp_table)
                return config_devices(update_config(refresh_macs))
        scanned_at = time()

        ips = [
            f"{subnet}.{suffix}"
            for subnet in subnets
            for suffix in range(1, 255)
        ]
        active_ping = ping_is_usable()
        if active_ping:
            worker_count = min(32, len(ips))
            with ThreadPoolExecutor(max_workers=worker_count) as executor:
                results = list(executor.map(ping_ip, ips))
        else:
            results = []
        arp_table = load_arp_table()
        scan_state = {"devices": []}

        def apply_scan(config):
            deleted={device_key(device) for device in config.get('deleted_devices',[])}
            known = {
                device.get("ip"): dict(device)
                for device in config_devices(config)
                if device.get("ip")
            }
            if active_ping:
                for device in known.values():
                    if device.get('last_checked', 0) > scanned_at:
                        continue
                    device["was_online"] = bool(device.get("online"))
                    device["online"] = False

            for index, ip in enumerate(ips):
                current = known.get(ip)
                if current is not None and current.get('last_checked', 0) > scanned_at:
                    continue
                fresh_mac = observed_mac(arp_table.get(ip, ""))
                if current is None and (ip,fresh_mac) in deleted:
                    continue
                if current is not None and fresh_mac:
                    current["mac"] = fresh_mac
                online = results[index] if active_ping else bool(fresh_mac)
                if not online:
                    continue
                mac = fresh_mac or known.get(ip, {}).get("mac", "")
                if not mac:
                    continue
                device = known.setdefault(ip, {"name": ip, "ip": ip})
                device["mac"] = mac
                device["online"] = True
                device["last_seen"] = scanned_at
                device.pop("offline_since", None)

            if active_ping:
                for device in known.values():
                    was_online = device.pop("was_online", False)
                    if device.get("online"):
                        continue
                    if was_online:
                        device["offline_since"] = scanned_at

            devices = sorted(
                (device for device in known.values() if device.get("mac")),
                key=device_sort_key
            )
            registered, unregistered = split_devices(devices)
            update_observed_macs(registered, arp_table)
            config["registered_devices"] = registered
            config["unregistered_devices"] = unregistered
            scan_state["devices"] = devices

        with SCAN_LOCK:
            update_config(apply_scan)
        return serialize_devices(scan_state["devices"])
    finally:
        SCAN_RUN_LOCK.release()


@app.route("/favicon.ico")
def favicon():
    return send_file("static/icons/who.ico")


@app.get("/")
def index():
    view = request.args.get("view")
    if view is not None and view not in {"registered", "unregistered", "deleted", "network", "netlan"}:
        abort(404)
    if view == "network":
        subnet = request.args.get("subnet", "")
        if not subnet or normalize_subnet(subnet) != subnet:
            abort(404)
    if view == "netlan":
        require_who_action("netlan_view")
        resource_id = request.args.get("resource")
        if resource_id is not None and not any(row["id"] == resource_id for row in netlan.resources()):
            abort(404)
    return render_template(
        "index.html",
        page_title=get_service_title(SERVICE_ID, "WHOLAN")
    )


@app.route("/api/devices")
def api_devices():
    return device_api_payload(load_config())


@app.post("/api/subnets")
def api_add_subnet():
    payload = request.get_json(silent=True)
    raw = payload.get("subnet") if isinstance(payload, dict) else None
    subnet = normalize_subnet(raw.strip().removesuffix(".0/24")) if isinstance(raw, str) and len(raw) <= 32 else ""
    if not subnet:
        return {"error": "Укажите подсеть /24, например 192.168.69 или 192.168.69.0/24"}, 400
    base = ip_address(subnet + ".0")
    if not any(base in network for network in LOCAL_NETWORKS):
        return {"error": "Укажите локальную IPv4-подсеть"}, 400

    added = False

    def add_subnet(config):
        nonlocal added
        if subnet in config["subnets"]:
            return
        config["subnets"].append(subnet)
        added = True

    config = update_config(add_subnet)
    if not added:
        return {"error": "Эта сеть уже добавлена"}, 409
    log_event(SERVICE_ID, "SUBNET_ADDED", f"subnet={subnet}.0/24", request.remote_addr)
    return {**device_api_payload(config), "subnet": subnet}, 201


def run_scan(*, wait=True):
    before = {
        device.get("ip"): bool(device.get("online"))
        for device in load_devices()
    }
    devices = scan_network(wait=wait)
    after = {device.get("ip"): bool(device.get("online")) for device in devices}
    for ip, state in after.items():
        if ip in before and state != before[ip]:
            log_event(
                SERVICE_ID,
                "DEVICE_ONLINE" if state else "DEVICE_OFFLINE",
                f"ip={ip}",
            )
    return device_api_payload(load_config())


@app.post('/api/scan')
def api_scan():
    try:
        return run_scan(wait=False)
    except ScanInProgress:
        return {'error': 'Сканирование сети уже выполняется'}, 409
    except Exception:
        return {'error': 'Не удалось просканировать сеть'}, 500


@app.post("/api/ping")
def api_ping():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return {'error': 'Некорректный запрос'}, 400
    target_ip = normalize_ip(payload.get("ip"))
    if not target_ip:
        return {"error": "INVALID IP"}, 400

    before = load_config()
    targets = {device_key(device) for device in config_devices(before) + before['deleted_devices']
               if device.get('ip') == target_ip}
    if not targets:
        return {"error": "DEVICE NOT FOUND"}, 404
    if target_ip.rpartition('.')[0] not in before['subnets']:
        return {'error': 'Адрес вне настроенных подсетей WhoLAN'}, 403

    if not PING_SLOTS.acquire(blocking=False):
        return {'error': 'Слишком много одновременных проверок'}, 503
    try:
        log_event(SERVICE_ID, "PING_STARTED", f"ip={target_ip}", request.remote_addr)
        result = ping_device(target_ip)
    finally:
        PING_SLOTS.release()
    checked_at = time()
    table = load_arp_table() if result['reachable'] else {}
    with SCAN_LOCK:
        def apply_ping(config):
            if result['status'] != 'error':
                now = int(checked_at)
                for section in ('registered_devices', 'unregistered_devices', 'deleted_devices'):
                    for device in config[section]:
                        if device_key(device) not in targets:
                            continue
                        was_online = bool(device.get('online'))
                        device['last_checked'] = checked_at
                        device['online'] = bool(result['reachable'])
                        if result['reachable']:
                            device['last_seen'] = now
                            device.pop('offline_since', None)
                        elif was_online:
                            device['offline_since'] = now
            update_observed_macs(config['registered_devices'], table)
        config = update_config(apply_ping)
    result['devices_snapshot'] = device_api_payload(config)
    return result


@app.route("/api/device-icons")
def api_device_icons():
    return {"icons": available_device_icons()}


@app.post("/api/device")
def api_update_device():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return {'error': 'Некорректный запрос'}, 400
    original_ip = normalize_ip(payload.get("original_ip"))
    updated_ip = normalize_ip(payload.get("ip"))
    updated_mac = normalize_mac(payload.get("mac"))
    updated_name = str(payload.get("name") or "").strip()
    updated_icon = normalize_device_icon(payload.get("icon"))

    if not original_ip or not updated_ip:
        return {"error": "INVALID IP"}, 400
    if not updated_mac:
        return {"error": "INVALID MAC"}, 400
    if not updated_name or updated_name == updated_ip:
        return {"error": "ENTER DEVICE NAME"}, 400

    with SCAN_LOCK:
        state = {"error": None}

        def update_device(config):
            devices = config_devices(config)
            device = next(
                (item for item in devices if item.get("ip") == original_ip),
                None
            )
            if device is None:
                state["error"] = ({"error": "DEVICE NOT FOUND"}, 404)
                return
            require_who_action("modify" if is_registered_device(device) else "register")
            duplicate = next(
                (
                    item for item in devices
                    if item is not device and item.get("ip") == updated_ip
                ),
                None
            )
            if duplicate is not None:
                state["error"] = ({"error": "IP ALREADY EXISTS"}, 409)
                return
            device.update({
                "name": updated_name,
                "ip": updated_ip,
                "mac": updated_mac,
                "icon": updated_icon
            })
            registered, unregistered = split_devices(devices)
            config["registered_devices"] = registered
            config["unregistered_devices"] = unregistered

        config = update_config(update_device)
        if state["error"] is not None:
            return state["error"]
        return device_api_payload(config)


@app.delete("/api/device")
def api_delete_device():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return {'error': 'Некорректный запрос'}, 400
    target_ip = normalize_ip(payload.get("ip"))
    target_mac = normalize_mac(payload.get("mac"))

    if not target_ip:
        return {"error": "INVALID IP"}, 400
    if not target_mac:
        return {"error": "INVALID MAC"}, 400

    with SCAN_LOCK:
        state = {"error": None}

        def delete_device(config):
            device = next(
                (
                    item for item in config_devices(config)
                    if normalize_ip(item.get("ip")) == target_ip
                ),
                None,
            )
            if device is None:
                state["error"] = ({"error": "DEVICE NOT FOUND"}, 404)
                return
            if normalize_mac(device.get("mac")) != target_mac:
                state["error"] = ({"error": "DEVICE CHANGED"}, 409)
                return

            archive_device(config,device,int(time()))

        config = update_config(delete_device)
        if state["error"] is not None:
            return state["error"]
        return device_api_payload(config)


@app.post('/api/device/restore')
def api_restore_device():
    payload=request.get_json(silent=True) or {}
    if not isinstance(payload,dict):return {'error':'Некорректный запрос'},400
    ip=normalize_ip(payload.get('ip'));mac=normalize_mac(payload.get('mac'))
    if not ip or not mac:return {'error':'Укажите допустимые IP и MAC'},400
    with SCAN_LOCK:
        state={'error':None}
        def restore(config):state['error']=restore_device(config,ip,mac)
        config=update_config(restore)
        if state['error']:
            message,status=state['error'];return {'error':message},status
    log_event(SERVICE_ID,'DEVICE_RESTORED',f'ip={ip}',request.remote_addr)
    return device_api_payload(config)


@app.delete('/api/device/deleted')
def api_purge_device():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        return {'error': 'Некорректный запрос'}, 400
    ip = normalize_ip(payload.get('ip'))
    mac = normalize_mac(payload.get('mac'))
    if not ip or not mac:
        return {'error': 'Укажите допустимые IP и MAC'}, 400
    key = device_key({'ip': ip, 'mac': mac})
    with SCAN_LOCK:
        state = {'removed': False}
        def purge(config):
            old = config['deleted_devices']
            config['deleted_devices'] = [device for device in old if device_key(device) != key]
            state['removed'] = len(old) != len(config['deleted_devices'])
        config = update_config(purge)
    if not state['removed']:
        return {'error': 'Удалённое устройство не найдено'}, 404
    log_event(SERVICE_ID, 'DEVICE_PURGED', f'ip={ip}', request.remote_addr)
    return device_api_payload(config)


@app.errorhandler(404)
def page_not_found(error):
    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404


if __name__ == "__main__":
    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    scanner = PeriodicScanner(
        scan=run_scan,
        interval=lambda: load_config()['scan_interval_seconds'],
    )
    scanner.start()
    netlan.start()
    try:
        app.run(host="0.0.0.0", port=port, threaded=True)
    finally:
        netlan.stop()
        scanner.stop()
