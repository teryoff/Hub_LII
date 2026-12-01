"""Local root helper transport. No sudo or hardware access in the Hub process."""
import json
from pathlib import Path
import socket
import struct
import subprocess
import sys

SOCKET_PATH = '/run/hub-lii-smart/reader.sock'
UNIT = 'hub-lii-smart.service'


def ensure_started(enabled, run=None):
    if not enabled or sys.platform != 'linux' or Path(SOCKET_PATH).is_socket():
        return False
    try:
        result = (run or subprocess.run)(['/usr/bin/systemctl','--no-ask-password','start',UNIT],
            capture_output=True, text=True, timeout=15, check=False)
        return result.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def request_smart(device):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(25)
        connection.connect(SOCKET_PATH)
        # The runtime directory is root-owned. Also check the actual peer.
        _, uid, _ = struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
        if uid != 0:
            raise PermissionError('SMART peer is not root')
        connection.sendall(json.dumps({'device':device}).encode()+b'\n')
        connection.shutdown(socket.SHUT_WR)
        output = bytearray()
        while True:
            chunk = connection.recv(65536)
            if not chunk: break
            output.extend(chunk)
            if len(output) > 1048576:
                raise ValueError('SMART response too large')
        return json.loads(output)
