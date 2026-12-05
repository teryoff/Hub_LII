"""Ограниченные по времени проверки одного явно заданного адреса."""
from ipaddress import ip_address
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
from time import monotonic

from schemas.netlan import target_address, valid_target_ip


WINDOWS = os.name == 'nt'
HTTP_STATUS = re.compile(rb'HTTP/1\.[01] ([1-5][0-9]{2})(?: |\r\n)')
PING_TIME = re.compile(r'(?:time|время)\s*([=<])\s*(\d+(?:[.,]\d+)?)\s*(?:ms|мс)', re.I)
PING_TOTAL = re.compile(r'(\d+) packets transmitted, (\d+)(?: packets)? received')
WINDOWS_TOTAL = re.compile(r'(?:Sent|отправлено)\s*=\s*(\d+).*?(?:Received|получено)\s*=\s*(\d+)', re.I)
WINDOWS_RESOLVE = 'import socket, sys; print("\\n".join(x[4][0] for x in socket.getaddrinfo(sys.argv[1], None, type=socket.SOCK_STREAM)))'


class ProbeError(Exception):
    def __init__(self, kind, message, *, measured=True):
        super().__init__(message)
        self.kind = kind
        self.measured = measured


def remaining(deadline):
    seconds = deadline - monotonic()
    if seconds <= 0:
        raise TimeoutError('Истекло время проверки')
    return seconds


def command(args, deadline):
    options = {'capture_output': True, 'timeout': remaining(deadline), 'check': False}
    if WINDOWS:
        options['creationflags'] = subprocess.CREATE_NO_WINDOW
    else:
        options['env'] = {**os.environ, 'LC_ALL': 'C'}
    try:
        result = subprocess.run(args, **options)
    except PermissionError as error:
        raise ProbeError('tool_unavailable', 'Нет доступа к системной утилите', measured=False) from error
    except FileNotFoundError as error:
        raise ProbeError('tool_unavailable', f'Системная утилита {args[0]} недоступна', measured=False) from error
    return result.returncode, (result.stdout + result.stderr).decode('cp866' if WINDOWS else 'utf-8', 'replace')


def resolve(host, deadline):
    try:
        literal = ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        return [str(literal)]
    args = [sys.executable, '-I', '-c', WINDOWS_RESOLVE, host] if WINDOWS else ['getent', 'ahosts', '--', host]
    code, output = command(args, deadline)
    addresses = []
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            address = ip_address(line.split()[0])
        except ValueError:
            continue
        address = getattr(address, 'ipv4_mapped', None) or address
        if valid_target_ip(address) and str(address) not in addresses:
            addresses.append(str(address))
    if code or not addresses:
        raise ProbeError('dns_error', 'Системный резолвер не вернул допустимый IP')
    return addresses


def duration(start):
    return (monotonic() - start) * 1000


def latency(metrics, minimum, average=None, maximum=None, count=1):
    metrics.update(latency_min_ms=minimum, latency_avg_ms=minimum if average is None else average,
                   latency_max_ms=minimum if maximum is None else maximum, latency_count=count)


def icmp(address, deadline, metrics):
    if WINDOWS:
        # У Windows отдельный тайм-аут на каждый пакет.
        timeout = max(50, int(1000 * (remaining(deadline) - 0.3) / 3))
        args = ['ping', '-n', '3', '-w', str(timeout), address]
    else:
        timeout = max(0.05, remaining(deadline) - 0.55)
        args = ['ping', '-n', '-c', '3', '-i', '0.2', '-W', f'{timeout:.3f}', address]
    code, output = command(args, deadline)
    if code == 2 or 'permission denied' in output.lower() or 'operation not permitted' in output.lower():
        raise ProbeError('tool_unavailable', 'ICMP недоступен для процесса WhoLAN', measured=False)
    metrics['received_ip'] = address
    samples = [float(value.replace(',', '.')) / (2 if op == '<' else 1)
               for op, value in PING_TIME.findall(output)]
    summary = (WINDOWS_TOTAL if WINDOWS else PING_TOTAL).search(output)
    if summary:
        packets, received = map(int, summary.groups())
        metrics.update(packets_sent=packets, packets_lost=max(0, packets - received))
    if samples:
        latency(metrics, min(samples), sum(samples) / len(samples), max(samples), len(samples))
    if len(samples) > 1:
        metrics['jitter_ms'] = sum(abs(a - b) for a, b in zip(samples, samples[1:])) / (len(samples) - 1)
    if not samples and not (summary and int(summary[2]) > 0 and code == 0):
        raise ProbeError('icmp_error', 'Нет ответа ICMP')


def connect(addresses, port, deadline):
    started = monotonic()
    last_error = None
    for index, address in enumerate(addresses):
        family = socket.AF_INET6 if ':' in address else socket.AF_INET
        sock = socket.socket(family, socket.SOCK_STREAM)
        try:
            sock.settimeout(remaining(deadline) / (len(addresses) - index))
            sock.connect((address, port))
            return sock, address, duration(started)
        except OSError as error:
            last_error = error
            sock.close()
    if isinstance(last_error, TimeoutError):
        raise last_error
    raise ProbeError('tcp_error', 'Не удалось подключиться к порту TCP') from last_error


def read_http_status(sock, deadline):
    # Не скачиваем тело и учитываем общий тайм-аут даже при медленном потоке заголовков.
    buffer = bytearray()
    while len(buffer) < 65536:
        sock.settimeout(remaining(deadline))
        block = sock.recv(min(4096, 65536 - len(buffer)))
        if not block:
            break
        buffer.extend(block)
        while (end := buffer.find(b'\r\n\r\n')) != -1:
            status = HTTP_STATUS.match(buffer)
            if status is None:
                raise ProbeError('http_error', 'Некорректный ответ HTTP')
            code = int(status[1])
            if code >= 200 or code == 101:
                return code
            del buffer[:end + 4]
    raise ProbeError('http_error', 'Сервер не передал заголовки HTTP')


def http(sock, host, port, scheme, path, deadline, metrics):
    if scheme == 'https':
        started = monotonic()
        sock.settimeout(remaining(deadline))
        context = ssl.create_default_context()
        tls = context.wrap_socket(sock, server_hostname=host.rstrip('.'))
        try:
            metrics['tls_ms'] = duration(started)
            expiry = tls.getpeercert().get('notAfter')
            if expiry:
                metrics['certificate_expires_at'] = ssl.cert_time_to_seconds(expiry)
            http_headers(tls, host, port, scheme, path, deadline, metrics)
        finally:
            tls.close()
    else:
        http_headers(sock, host, port, scheme, path, deadline, metrics)


def http_headers(sock, host, port, scheme, path, deadline, metrics):
    authority = f'[{host}]' if ':' in host else host
    if port != (443 if scheme == 'https' else 80):
        authority += f':{port}'
    query = f'GET {path} HTTP/1.1\r\nHost: {authority}\r\nUser-Agent: NETLAN\r\nConnection: close\r\n\r\n'
    sock.settimeout(remaining(deadline))
    started = monotonic()
    sock.sendall(query.encode('ascii'))
    status = read_http_status(sock, deadline)
    metrics.update(http_code=status, http_wait_ms=duration(started))
    latency(metrics, metrics.get('dns_ms', 0) + metrics['tcp_ms'] + metrics.get('tls_ms', 0) + metrics['http_wait_ms'])
    if not 200 <= status < 400:
        raise ProbeError('http_status', f'Сервер ответил HTTP {status}')


def probe(resource, kind):
    started = monotonic()
    deadline = started + resource['timeout_seconds']
    host, scheme, embedded_port, path = target_address(resource['address'])
    metrics = {'check_type': kind, 'ok': True}
    phase = 'dns'
    try:
        addresses = resolve(host, deadline - 0.65 if kind == 'icmp' else deadline)
        dns_time = duration(started)
        if kind == 'dns':
            metrics.update(received_ip=addresses[0], received_ips=addresses, dns_ms=duration(started))
            latency(metrics, metrics['dns_ms'])
        elif kind == 'icmp':
            phase = 'icmp'
            icmp(addresses[0], deadline, metrics)
        else:
            if host not in addresses:
                metrics['dns_ms'] = dns_time
            scheme = scheme or 'http'
            port = resource['port'] or embedded_port or (443 if scheme == 'https' else 80)
            phase = 'tcp'
            sock, address, elapsed = connect(addresses, port, deadline)
            with sock:
                metrics.update(tcp_ms=elapsed, received_ip=address)
                if kind == 'tcp':
                    latency(metrics, elapsed)
                else:
                    phase = 'http'
                    http(sock, host, port, scheme, path, deadline, metrics)
    except ProbeError as error:
        metrics.update(ok=False if error.measured else None, error_type=error.kind, error=str(error))
    except ssl.SSLCertVerificationError as error:
        metrics.update(ok=False, error_type='tls_certificate', error=error.verify_message)
    except ssl.SSLError:
        metrics.update(ok=False, error_type='tls_error', error='Не удалось установить соединение TLS')
    except (TimeoutError, subprocess.TimeoutExpired):
        metrics.update(ok=False, error_type=f'{phase}_timeout', error='Истекло время проверки')
    except OSError:
        metrics.update(ok=False, error_type=f'{phase}_error', error='Ошибка сетевого соединения')
    return metrics


def traceroute(resource):
    host, _, _, _ = target_address(resource['address'])
    deadline = monotonic() + 35
    address = resolve(host, min(deadline, monotonic() + resource['timeout_seconds']))[0]
    if WINDOWS:
        args = ['tracert', '-d', '-h', '30', '-w', '650', address]
    elif shutil.which('traceroute'):
        args = ['traceroute', '-n', '-q', '1', '-w', '1', '-m', '30', address]
    elif shutil.which('tracepath'):
        args = ['tracepath', '-n', '-m', '30', address]
    else:
        hops = []
        for hop in range(1, 31):
            code, output = command(['ping', '-n', '-c', '1', '-W', '0.65', '-t', str(hop), address], deadline)
            if code == 2:
                raise ProbeError('tool_unavailable', 'Диагностика ICMP недоступна', measured=False)
            origin = re.search(r'(?im)^(?:From|\d+ bytes from)\s+(\S+?)(?:\s|:\s)', output)
            hops.append(f'{hop:>2}  {origin[1] if origin else address if code == 0 else "*"}')
            if code == 0:
                break
        return {'ip': address, 'output': '\n'.join(hops), 'ok': code == 0}
    code, output = command(args, deadline)
    return {'ip': address, 'output': output.strip()[:12000], 'ok': code == 0}
