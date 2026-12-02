#!/usr/bin/python3 -I
"""Ставится за пределами проекта и принадлежит root. Выполняет одну фиксированную операцию чтения SMART."""
import json
import os
import re
import stat
import socket
import struct
import subprocess
import sys

DEVICE = re.compile(r'/dev/(?:sd[a-z]+|hd[a-z]+|nvme\d+n\d+|mmcblk\d+)\Z')
BINARY = '/usr/local/libexec/hub-lii-smart/smartctl'
DATABASE = '/usr/local/libexec/hub-lii-smart/drivedb.h'
SOCKET_PATH = '/run/hub-lii-smart/reader.sock'


def trusted_file(path):
    for part in [path, *path.parents]:
        info = part.lstat()
        if info.st_uid != 0 or info.st_mode & 0o022 or stat.S_ISLNK(info.st_mode):
            return False
    return path.is_file()


def read_request(raw, stat_device=os.stat, realpath=os.path.realpath):
    if len(raw) > 4096:
        raise ValueError('input')
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) != {'device'}:
        raise ValueError('input')
    device = data['device']
    if not isinstance(device, str) or not DEVICE.fullmatch(device) or realpath(device) != device:
        raise ValueError('device')
    if not stat.S_ISBLK(stat_device(device).st_mode):
        raise ValueError('device')
    return device


def probe(raw):
    from pathlib import Path
    try:
        device = read_request(raw)
        if not all(trusted_file(Path(p)) for p in (BINARY, DATABASE)):
            raise ValueError('installation')
        # Ключ -a читает сведения. Тесты, включение SMART, изменение настроек и запись не выполняются.
        result = subprocess.run([BINARY, '--json=c', '--all', '--nocheck=standby,3',
                                 '-B', DATABASE, '--', device], capture_output=True,
                                timeout=20, check=False,
                                env={'PATH':'/usr/bin:/bin','LC_ALL':'C'}, cwd='/')
        if len(result.stdout) > 1048576:
            raise ValueError('output')
        payload = {'data':json.loads(result.stdout), 'returncode':result.returncode}
    except subprocess.TimeoutExpired:
        payload = {'error':'timeout'}
    except (OSError, ValueError, TypeError):
        payload = {'error':'read_failed'}
    return payload


def handle_connection(connection, allowed_uid):
    try:
        connection.settimeout(25)
        _, uid, _ = struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid not in (0,allowed_uid):
            raise PermissionError('caller')
        with connection.makefile('rb') as stream:
            raw = stream.readline(4097)
        payload = probe(raw)
    except (OSError, ValueError, TypeError):
        payload = {'error':'read_failed'}
    try: connection.sendall(json.dumps(payload,ensure_ascii=True).encode()+b'\n')
    except OSError: pass


def serve(allowed_uid):
    from pathlib import Path
    parent = Path(SOCKET_PATH).parent
    info = parent.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
        raise RuntimeError('Unsafe SMART runtime directory')
    path = Path(SOCKET_PATH)
    if path.exists() or path.is_symlink():
        old = path.lstat()
        if not stat.S_ISSOCK(old.st_mode) or old.st_uid != 0:
            raise RuntimeError('Unexpected SMART socket path')
        path.unlink()
    with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as listener:
        listener.bind(SOCKET_PATH);os.chmod(SOCKET_PATH,0o660);listener.listen(8)
        try:
            while True:
                connection,_ = listener.accept()
                with connection: handle_connection(connection,allowed_uid)
        finally: path.unlink(missing_ok=True)


def main():
    if os.geteuid() != 0:
        raise PermissionError('SMART helper requires root')
    if len(sys.argv)==3 and sys.argv[1]=='--serve' and sys.argv[2].isdigit() and 0<int(sys.argv[2])<2**31:
        serve(int(sys.argv[2]))
    elif len(sys.argv)==1:
        print(json.dumps(probe(sys.stdin.buffer.read(4097)),ensure_ascii=True))
    else:
        raise ValueError('Usage: reader [--serve UID]')


if __name__ == '__main__':
    main()
