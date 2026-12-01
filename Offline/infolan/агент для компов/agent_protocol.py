"""Small shared signing protocol; only Python standard library is required."""
import hashlib
import hmac
import secrets
import time


def signature(key, *parts):
    message = "\n".join(str(part) for part in parts).encode("utf-8")
    return hmac.new(bytes.fromhex(key), message, hashlib.sha256).hexdigest()


def body_hash(body):
    return hashlib.sha256(body).hexdigest()


def request_headers(agent_id, key, method, path, body=b""):
    timestamp = str(int(time.time()))
    nonce = secrets.token_hex(16)
    return {
        "X-Info-Agent": agent_id,
        "X-Info-Time": timestamp,
        "X-Info-Nonce": nonce,
        "X-Info-Signature": signature(key, method.upper(), path, timestamp, nonce, body_hash(body)),
    }


def response_signature(key, nonce, status, body):
    return signature(key, "response", nonce, status, body_hash(body))
