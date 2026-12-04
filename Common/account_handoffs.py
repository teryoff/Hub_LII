"""Краткоживущие одноразовые данные для перехода при входе. Привязка к браузеру и блокировка находятся в Common."""
from datetime import datetime, timezone
import hmac
import secrets
from time import time

from common_config import update_named_config
from account_auth import MAX_SESSIONS, can_access_service, digest, prune_sessions, resolve_session

LIFETIME = 30
LIMIT = 256


def valid_token(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def issue(token, service_id, origin, path, state):
    account = resolve_session(token)
    if not valid_token(state) or not can_access_service(account, service_id):return None
    ticket, issued = secrets.token_hex(32), []
    now = time()
    def change(doc):
        sessions = doc['sessions']
        saved = sessions.get(digest(token), {})
        parent = saved.get('parent') or digest(token)
        root = sessions.get(parent)
        if not root or root.get('user_id') != account['user_id'] or root.get('password_stamp') != saved.get('password_stamp'):
            return
        doc['handoffs'] = {key:row for key,row in doc['handoffs'].items()
                           if row['expires_at'] > now and row['parent'] in sessions}
        if len(doc['handoffs']) >= LIMIT:return
        doc['handoffs'][digest(ticket)] = dict(parent=parent, service_id=service_id,
            origin=origin, path=path, state=digest(state), expires_at=now+LIFETIME)
        issued.append(True)
    update_named_config('hub_sessions', change)
    return ticket if issued else None


def consume(ticket, service_id, origin, state):
    if not valid_token(ticket) or not valid_token(state):return None
    now, result = time(), []
    def change(doc):
        prune_sessions(doc)
        row = doc['handoffs'].get(digest(ticket))
        if not row or row['expires_at'] <= now:return
        if row['service_id'] != service_id or row['origin'] != origin or not hmac.compare_digest(row['state'], digest(state)):
            return
        root = doc['sessions'].get(row['parent'])
        if not root or root.get('parent') or len(doc['sessions']) >= MAX_SESSIONS:return
        token = secrets.token_hex(32)
        doc['sessions'][digest(token)] = dict(user_id=root['user_id'], password_stamp=root['password_stamp'],
            created_at=datetime.now(timezone.utc).isoformat(), parent=row['parent'])
        del doc['handoffs'][digest(ticket)]
        result.append((token, row['path']))
    update_named_config('hub_sessions', change)
    if not result or not can_access_service(resolve_session(result[0][0]), service_id):return None
    return result[0]
