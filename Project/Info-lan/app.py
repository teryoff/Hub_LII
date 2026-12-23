import sys
import socket
import time
import threading
import platform
import psutil
import subprocess
from flask import request
from flask import Flask
from flask import render_template
from flask import send_file
from pathlib import Path
from uuid import uuid4
from flask import jsonify
from flask import g

sys.path.append(
    str(
        Path(__file__).resolve().parents[2]
        / "Common"
    )
)

from service_links import install_service_links
from info_access import install_info_access, info_client_allowed
from client_download import install_client_download
from agent_auth import agent_mac, bind_hostname, valid_metrics
from server_storage import collect_server_disks
from disk_health import DiskHealth, install_disk_health
from module_processes import ModuleProcesses, install_module_processes
from metrics_sampler import DiskRates, uptime_seconds, cpu_temperature
from info_telemetry import publish as publish_automation_metrics
from agent_listener import AgentListener, install_agent_gate
from telemetry_history import TelemetryHistory
from client_management import install_client_management
from common_config import get_service_port
from common_config import get_service_title
from common_config import install_flask_error_logging
from common_config import load_named_config
from common_config import update_named_config
from audit_logging import install_flask_action_logging, log_event, log_service_started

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
install_agent_gate(app)

SERVICE_ID = "infolan"
install_service_links(app)
install_info_access(app)
disk_health = DiskHealth()
install_disk_health(app, disk_health)
install_module_processes(app, ModuleProcesses())
install_client_download(app)

install_flask_error_logging(
    app,
    SERVICE_ID
)
install_flask_action_logging(app, SERVICE_ID)

clients = {}

clients_lock = threading.Lock()
client_update_lock = threading.Lock()
telemetry_history = TelemetryHistory()

pending_commands = {}
install_client_management(app, clients, clients_lock, client_update_lock, pending_commands, telemetry_history)

COMMAND_TTL = 60
disk_rates = DiskRates()





def load_config():
    return load_named_config(SERVICE_ID)


def update_config(callback):
    return update_named_config(SERVICE_ID, callback)


def register_client(hostname, mac):
    if hostname.upper() == "SERVER":
        return False

    added = False

    def add_client(config):
        nonlocal added
        if hostname not in config["clients"]:
            config["clients"][hostname] = {"name": hostname}
            added = True
        if mac:
            config["clients"][hostname]["agent_mac"] = mac
        return config

    update_config(add_client)
    return added


def client_payload():
    config = load_config()
    with clients_lock:
        live_clients = dict(clients)

    payload = {}
    server_metrics = live_clients.pop("SERVER", None)
    if server_metrics is not None:
        payload["SERVER"] = dict(server_metrics)
        payload["SERVER"]["disk_usage_graph"] = config["server"]["disk_usage_graph"]

    for hostname, client_config in config["clients"].items():
        metrics = dict(live_clients.pop(hostname, {}))
        metrics["display_name"] = client_config["name"] or hostname
        mac = agent_mac(client_config.get("agent_mac"))
        metrics["wake_available"] = bool(mac)
        if mac:
            metrics["mac"] = mac
        payload[hostname] = metrics

    for hostname, metrics in live_clients.items():
        if hostname.upper() != "SERVER":
            record = dict(metrics)
            record["display_name"] = hostname
            payload[hostname] = record

    for hostname, metrics in payload.items():
        metrics['history'] = telemetry_history.snapshot(hostname)

    return payload


def log_power_command(action, hostname, data, *, ip="server", detail=""):
    log_event(SERVICE_ID, action,
              f"host={hostname} command={data['command']} command_id={data['id']} "
              f"actor={data['actor']}{detail}", ip)


def cleanup_pending_commands():
    now = time.time()

    expired = [

        hostname

        for hostname, data
        in pending_commands.items()

        if now - data.get(
            "created",
            0
        ) > COMMAND_TTL

    ]

    for hostname in expired:
        command = pending_commands.pop(hostname)
        log_power_command("INFO_POWER_COMMAND_EXPIRED", hostname, command)

last_net = {
    "time": time.time(),
    "sent": 0,
    "recv": 0
}

def get_gpu_info():

    gpus = []

    try:

        import pynvml

        pynvml.nvmlInit()

        for i in range(
            pynvml.nvmlDeviceGetCount()
        ):

            handle = pynvml.nvmlDeviceGetHandleByIndex(
                i
            )

            name = pynvml.nvmlDeviceGetName(
                handle
            )

            if isinstance(
                name,
                bytes
            ):

                name = name.decode()

            util = pynvml.nvmlDeviceGetUtilizationRates(
                handle
            )

            mem = pynvml.nvmlDeviceGetMemoryInfo(
                handle
            )

            try:

                temp = pynvml.nvmlDeviceGetTemperature(
                    handle,
                    pynvml.NVML_TEMPERATURE_GPU
                )

            except Exception:

                temp = None

            try:

                driver = pynvml.nvmlSystemGetDriverVersion()

                if isinstance(
                    driver,
                    bytes
                ):

                    driver = driver.decode()

            except Exception:

                driver = "NVML"

            gpus.append({
                "name": name,
                "load": util.gpu,
                "memory_used": round(
                    mem.used / 1024 / 1024
                ),
                "memory_total": round(
                    mem.total / 1024 / 1024
                ),
                "memory_percent": round(
                    mem.used / mem.total * 100,
                    1
                ) if mem.total > 0 else 0,
                "temperature": temp,
                "driver": driver
            })

        pynvml.nvmlShutdown()

    except Exception:

        pass

    return gpus

def get_disks_info():
    return collect_server_disks()

def collect_local_metrics():

    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()
    cpu_freq = psutil.cpu_freq()
    net = psutil.net_io_counters()

    now = time.time()

    dt = max(
        now - last_net["time"],
        1
    )

    sent_speed = max(0, int(
        (
            net.bytes_sent -
            last_net["sent"]
        ) / dt
    )) if last_net['sent'] else None

    recv_speed = max(0, int(
        (
            net.bytes_recv -
            last_net["recv"]
        ) / dt
    )) if last_net['recv'] else None

    last_net["time"] = now
    last_net["sent"] = net.bytes_sent
    last_net["recv"] = net.bytes_recv

    return {
        "hostname": "SERVER",
        "timestamp": time.time(),
        "os": f"{platform.system()} {platform.release()}",
        "uptime_seconds": uptime_seconds(),
        "disk_io": disk_rates.sample(),
        "cpu": {
            "percent": psutil.cpu_percent(interval=0.2),
            "cores_logical": psutil.cpu_count(logical=True),
            "cores_physical": psutil.cpu_count(logical=False),
            "freq_current": round(cpu_freq.current, 0) if cpu_freq else None,
            "freq_max": round(cpu_freq.max, 0) if cpu_freq else None,
            "temperature": cpu_temperature(),
            "per_core": psutil.cpu_percent(interval=None, percpu=True),
        },
        "ram": {
            "total": vm.total,
            "used": vm.used,
            "available": vm.available,
            "percent": vm.percent,
            "swap_total": swap.total,
            "swap_used": swap.used,
            "swap_percent": swap.percent,
        },
        "disks": get_disks_info(),
        "network": {
            "bytes_sent": net.bytes_sent,
            "bytes_recv": net.bytes_recv,
            "sent_speed": sent_speed,
            "recv_speed": recv_speed,
        },
        "gpu": get_gpu_info()
    }


def local_monitor():

    while True:

        with clients_lock:
            cleanup_pending_commands()
        metrics = collect_local_metrics()
        with clients_lock:
            clients["SERVER"] = metrics
            telemetry_history.append('SERVER', metrics)
        publish_automation_metrics('SERVER', metrics)

        time.sleep(5)

@app.route("/favicon.ico")
def favicon():

    return send_file(
        "static/icons/info.ico"
    )

@app.route("/")
def index():

    return render_template(
        "index.html",
        page_title=get_service_title(
            SERVICE_ID,
            "INFOLAN"
        )
    )

@app.errorhandler(404)
def page_not_found(error):

    return render_template(
        "404.html",
        page_title=get_service_title(
            f"{SERVICE_ID}_404",
            "ВЫ НЕ ДОЛЖНЫ ПОКИДАТЬ ПРЕДЕЛЫ ИМПЕРИИ СУДАРЬ"
        ),
    ), 404

@app.route("/api/devices")
def api_devices():

    config = load_config()["wakelan"]

    return jsonify(
        config.get(
            "devices",
            []
        )
    )

def send_wol(mac):

    mac = mac.replace(
        ":",
        ""
    ).replace(
        "-",
        ""
    )

    packet = bytes.fromhex(
        "FF" * 6 +
        mac * 16
    )

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.sendto(packet, ("255.255.255.255", 9))


@app.route(
    "/api/wake/<device_name>",
    methods=["POST"]
)
def api_wake(device_name):

    wake_config = load_config()["wakelan"]

    devices = wake_config.get(
        "devices",
        []
    )

    for device in devices:

        if device.get("name") == device_name:

            print(
                "WAKE:",
                device_name,
                device.get("mac")
            )

            send_wol(
                device.get("mac")
            )

            return jsonify({
                "ok": True,
                "device": device_name
            })

    return jsonify({
        "ok": False,
        "error": "device_not_found"
    }), 404


@app.post("/api/clients/<hostname>/wake")
def api_wake_client(hostname):
    config = load_config()
    if hostname.casefold() == "server" or hostname not in config["clients"]:
        return jsonify(ok=False, error="Клиент не найден"), 404
    mac = agent_mac(config["clients"][hostname].get("agent_mac"))
    if not mac:
        return jsonify(ok=False, error="Агент клиента ещё не передал MAC-адрес"), 409
    send_wol(mac)
    return jsonify(ok=True)


@app.route(
    "/api/metrics",
    methods=["POST"]
)
def api_metrics():

    data = request.get_json(
        force=True,
        silent=True
    )

    if not valid_metrics(data):

        return jsonify({
            "error": "bad_request"
        }), 400

    hostname = data["hostname"]

    with client_update_lock:
        if not bind_hostname(g.info_agent["id"], hostname):
            return jsonify({"error": "bad_request"}), 403
        register_client(hostname, agent_mac(data.get("mac")))
        data["timestamp"] = time.time()
        with clients_lock:
            client_is_new = hostname not in clients
            clients[hostname] = data
            telemetry_history.append(hostname, data)
        publish_automation_metrics(hostname, data)

    if client_is_new:

        safe_hostname = hostname.replace("\r", " ").replace("\n", " ")[:80]
        log_event(
            SERVICE_ID,
            "CLIENT_ONLINE",
            f"hostname={safe_hostname}",
            request.remote_addr
        )

    return jsonify({
        "ok": True
    })


@app.route("/api/clients")
def api_clients():

    return jsonify({host: data for host, data in client_payload().items() if info_client_allowed(g.account, host)})


@app.route(
    "/api/command/<hostname>",
    methods=["POST"]
)
def api_set_command(hostname):

    data = request.get_json(
        force=True,
        silent=True
    ) or {}

    command = data.get(
        "command"
    )

    if command not in {
        "restart",
        "shutdown"
    }:

        return jsonify({
            "ok": False,
            "error": "bad_command"
        }), 400

    is_server = hostname.casefold() == "server"
    if is_server:
        if command != "restart":
            return jsonify(ok=False, error="server_shutdown_disabled"), 400
        hostname = "SERVER"

    configured_hostnames = set(load_config()["clients"])
    entry = {"id": uuid4().hex, "command": command, "created": time.time(),
             "actor": g.account["user_id"]}

    with clients_lock:

        if hostname not in clients and hostname not in configured_hostnames:

            return jsonify({
                "ok": False,
                "error": "host_not_found"
            }), 404

        if not is_server:
            cleanup_pending_commands()
            previous = pending_commands.get(hostname)
            if previous:
                log_power_command("INFO_POWER_COMMAND_SUPERSEDED", hostname, previous)
            pending_commands[hostname] = entry
            log_power_command("INFO_POWER_COMMAND_QUEUED", hostname, entry, ip=request.remote_addr)

    if is_server:
        log_power_command("INFO_POWER_COMMAND_REQUESTED", hostname, entry, ip=request.remote_addr)
        try:
            subprocess.run(["/usr/bin/systemctl", "--no-ask-password", "reboot"],
                           check=True, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError) as error:
            code = getattr(error, "returncode", getattr(error, "errno", None))
            log_power_command("INFO_POWER_COMMAND_FAILED", hostname, entry,
                              ip=request.remote_addr, detail=f" exception={type(error).__name__} code={code} level=ERROR")
            return jsonify(ok=False, error="Не удалось перезагрузить сервер"), 503
        log_power_command("INFO_POWER_COMMAND_LAUNCHED", hostname, entry, ip=request.remote_addr)

    return jsonify({
        "ok": True,
        "hostname": hostname,
        "command": command
    })


@app.route(
    "/api/command/<hostname>",
    methods=["GET"]
)
def api_get_command(hostname):

    with clients_lock:

        cleanup_pending_commands()

        data = pending_commands.pop(
            hostname,
            None
        )

        command = (
            data.get("command")
            if data
            else None
        )
        if data:
            log_power_command("INFO_POWER_COMMAND_ISSUED", hostname, data, ip=request.remote_addr)

    return jsonify({
        "command": command
    })


if __name__ == "__main__":

    agents=AgentListener(app)
    agents.start()
    disk_health.start()
    print(f'InfoLAN: связь с агентами — TCP {agents.port}',flush=True)
    threading.Thread(
        target=local_monitor,
        daemon=True
    ).start()

    port = get_service_port(SERVICE_ID)
    log_service_started(SERVICE_ID, "0.0.0.0", port)
    try:
        app.run(host="0.0.0.0",port=port,threaded=True)
    finally:
        disk_health.close()
        agents.close()
