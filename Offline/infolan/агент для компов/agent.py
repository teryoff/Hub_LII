#!/usr/bin/env python3
"""
Агент InfoLAN
"""
import argparse
import hmac
import json
import re
import platform
import socket
import time
import sys
import subprocess
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit
from agent_protocol import request_headers, response_signature

CONFIG_PATH = Path(__file__).resolve().parent / "config.txt"

def load_config():

    config = {
        "SEND_TO": "",
        "SERVER_PORT": "",
        "SERVER_SCHEME": "http",
        "AGENT_ID": "",
        "AGENT_KEY": ""
    }

    try:

        for line in CONFIG_PATH.read_text(
            encoding="utf-8"
        ).splitlines():

            line = line.strip()

            if "=" not in line:
                continue

            key, value = line.split("=", 1)

            config[key.strip()] = value.strip()

    except:
        pass

    return config


CONFIG = load_config()

SEND_TO = CONFIG["SEND_TO"]

SERVER_PORT = CONFIG["SERVER_PORT"]

try:
    import psutil
except ImportError:
    print("pip install psutil")
    sys.exit(1)

try:
    import requests
except ImportError:
    print("pip install requests")
    sys.exit(1)

from metrics_sampler import DiskRates, uptime_seconds, cpu_temperature
DISK_RATES = DiskRates()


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

    if not gpus:

        gpus.append({
            "name": "GPU не обнаружен",
            "load": None,
            "memory_used": None,
            "memory_total": None,
            "memory_percent": None,
            "temperature": None,
            "driver": None
        })

    return gpus

def get_all_disks():
    disks = []
    for part in psutil.disk_partitions(all=False):
        try:
            usage = psutil.disk_usage(part.mountpoint)
            disks.append({
                "device": part.device,
                "mountpoint": part.mountpoint,
                "fstype": part.fstype,
                "total": usage.total,
                "used": usage.used,
                "free": usage.free,
                "percent": usage.percent,
            })
        except (PermissionError, OSError):
            pass
    return disks


def get_net_speed(prev_net, prev_time):
    net = psutil.net_io_counters()
    now = time.time()
    dt = now - prev_time if prev_time else 1
    sent_speed = (net.bytes_sent - (prev_net.bytes_sent if prev_net else net.bytes_sent)) / dt
    recv_speed = (net.bytes_recv - (prev_net.bytes_recv if prev_net else net.bytes_recv)) / dt
    return net, now, max(0, sent_speed), max(0, recv_speed)


def collect_metrics(hostname, prev_net, prev_time):
    cpu_freq = psutil.cpu_freq()
    vm = psutil.virtual_memory()
    swap = psutil.swap_memory()

    cpu_temp = cpu_temperature()

    net, now, sent_speed, recv_speed = get_net_speed(prev_net, prev_time)

    metrics = {
        "hostname": hostname,
        "timestamp": time.time(),
        "os": f"{platform.system()} {platform.release()}",
        "uptime_seconds": uptime_seconds(),
        "disk_io": DISK_RATES.sample(),
        "cpu": {
            "percent": psutil.cpu_percent(interval=0.5),
            "cores_logical": psutil.cpu_count(logical=True),
            "cores_physical": psutil.cpu_count(logical=False),
            "freq_current": round(cpu_freq.current, 0) if cpu_freq else None,
            "freq_max": round(cpu_freq.max, 0) if cpu_freq else None,
            "temperature": cpu_temp,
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
        "disks": get_all_disks(),
        "network": {
            "bytes_sent": net.bytes_sent,
            "bytes_recv": net.bytes_recv,
            "sent_speed": round(sent_speed),
            "recv_speed": round(recv_speed),
        },
        "gpu": get_gpu_info(),
    }
    return metrics, net, now



def signed_request(method, url, payload=None):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8") if payload is not None else b""
    headers = request_headers(CONFIG["AGENT_ID"], CONFIG["AGENT_KEY"], method,
                              unquote(urlsplit(url).path), body)
    if payload is not None:
        headers["Content-Type"] = "application/json"
    response = requests.request(method, url, data=body, headers=headers, timeout=5, allow_redirects=False)
    expected = response_signature(CONFIG["AGENT_KEY"], headers["X-Info-Nonce"], response.status_code, response.content)
    if not hmac.compare_digest(expected, response.headers.get("X-Info-Response", "")):
        raise ValueError("Ответ сервера не подтверждён: проверьте ключ, адрес сервера и время на ПК")
    return response


def execute_command(command: str) -> None:
    """Выполняет команду, полученную от сервера."""
    system = platform.system().lower()

    if command == "restart":
        print("[InfoLAN Agent] Получена команда: restart")
        if "windows" in system:
            subprocess.Popen(["shutdown", "/r", "/t", "0"])
        else:
            subprocess.Popen(["shutdown", "-r", "now"])

    elif command == "shutdown":
        print("[InfoLAN Agent] Получена команда: shutdown")
        if "windows" in system:
            subprocess.Popen(["shutdown", "/s", "/t", "0"])
        else:
            subprocess.Popen(["shutdown", "-h", "now"])


def check_command(server_url: str, hostname: str) -> None:
    """Проверяет, есть ли команда для этого ПК."""
    try:
        endpoint = f"{server_url.rstrip('/')}/api/command/{quote(hostname, safe='')}"
        resp = signed_request("GET", endpoint)
        if resp.status_code != 200:
            return

        command = (resp.json() or {}).get("command")
        if command in {"restart", "shutdown"}:
            execute_command(command)

    except Exception as error:
        print(f"[{time.strftime('%H:%M:%S')}] Ошибка команды: {error}")

def adapter_mac(host: str, port: int) -> str:
    """Определяет MAC адаптера по локальному IPv4 выбранного маршрута."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as route:
            route.connect((host, port))
            local_ip = route.getsockname()[0]
        for addresses in psutil.net_if_addrs().values():
            if not any(row.family == socket.AF_INET and row.address == local_ip for row in addresses):
                continue
            for row in addresses:
                if row.family != psutil.AF_LINK:
                    continue
                compact = row.address.replace(":", "").replace("-", "")
                if (re.fullmatch(r"[0-9A-Fa-f]{12}", compact)
                        and compact != "000000000000" and (int(compact[:2], 16) & 1) == 0):
                    return bytes.fromhex(compact).hex(":").upper()
    except (OSError, psutil.Error):
        pass
    return ""


def run_agent(server_url: str, hostname: str, interval: int):
    endpoint = f"{server_url.rstrip('/')}/api/metrics"
    server = urlsplit(server_url)
    port = server.port or (443 if server.scheme == "https" else 80)
    print("[InfoLAN Agent]")
    print(f"[InfoLAN Agent] Хост: {hostname} → {endpoint}")
    print(f"[InfoLAN Agent] Интервал: {interval}с")
    print("-" * 50)

    psutil.cpu_percent(interval=None)
    prev_net = None
    prev_time = None

    while True:
        try:
            metrics, prev_net, prev_time = collect_metrics(hostname, prev_net, prev_time)
            mac = adapter_mac(server.hostname, port)
            if mac:
                metrics["mac"] = mac
            resp = signed_request("POST", endpoint, metrics)
            if resp.status_code == 200:
                n = metrics['network']
                print(f"[{time.strftime('%H:%M:%S')}] CPU {metrics['cpu']['percent']}% | "
                      f"RAM {metrics['ram']['percent']}% | "
                      f"↑{fmt_speed(n['sent_speed'])} ↓{fmt_speed(n['recv_speed'])}")
            else:
                print(f"[{time.strftime('%H:%M:%S')}] Ошибка сервера: {resp.status_code}")

            check_command(server_url, hostname)
        except requests.exceptions.ConnectionError:
            print(f"[{time.strftime('%H:%M:%S')}] Сервер недоступен")
        except Exception as e:
            print(f"[{time.strftime('%H:%M:%S')}] Ошибка: {e}")
        time.sleep(interval)


def fmt_speed(bps):
    if bps >= 1e6:
        return f"{bps/1e6:.1f}MB/s"
    if bps >= 1e3:
        return f"{bps/1e3:.0f}KB/s"
    return f"{bps:.0f}B/s"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="InfoLAN Agent")
    parser.add_argument("--server", default=None)
    parser.add_argument("--name", default=socket.gethostname())
    parser.add_argument("--interval", type=int, default=5)
    args = parser.parse_args()

    if (not re.fullmatch(r"[0-9a-f]{32}", CONFIG["AGENT_ID"])
            or not re.fullmatch(r"[0-9a-f]{64}", CONFIG["AGENT_KEY"])):
        parser.error("Скачайте персональный клиент через InfoLAN: в config.txt отсутствует ключ")
    host = f"[{SEND_TO}]" if ":" in SEND_TO else SEND_TO
    default_server = f"{CONFIG['SERVER_SCHEME']}://{host}:{SERVER_PORT}"
    server_url = args.server or default_server

    run_agent(server_url, args.name, max(3, args.interval))
