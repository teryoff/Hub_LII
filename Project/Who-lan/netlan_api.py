"""Маршруты NETLAN в том же приложении и сессии, что WhoLAN."""
import json
import math
from pathlib import Path
import sqlite3
import subprocess
from threading import BoundedSemaphore
from time import time
from uuid import uuid4

from flask import Blueprint, Response, abort, request

from audit_logging import log_event
from config_errors import JsonStructureError
from netlan_monitor import resource_status
from netlan_probes import ProbeError, traceroute
from netlan_store import PERIODS
from schemas.fields import complete
from schemas.netlan import CHECK_TYPES, MAX_RESOURCES, RESOURCE, RESOURCE_DEFAULTS, check_port


TRACE_SLOTS = BoundedSemaphore(2)
RESOURCE_FIELDS = {*RESOURCE_DEFAULTS, 'name', 'address', 'checks'}


def install_netlan_api(app, load_config, update_config, monitor):
    api = Blueprint('netlan', __name__, url_prefix='/api/netlan')
    catalog = monitor.catalog

    def find(resource_id):
        resource = next((row for row in monitor.resources() if row['id'] == resource_id), None)
        if resource is None:
            abort(404)
        return resource

    def audit(action, resource_id):
        log_event('wholan', f'NETLAN_{action}', f'id={resource_id}', request.remote_addr)

    def incident_page(store, resource_id, before=None):
        rows = store.incidents(resource_id, before=before)
        last = rows[49] if len(rows) > 50 else None
        return {'rows': rows[:50], 'next': [last['started_at'], last['id']] if last else None}

    def describe(resource, latest):
        return {**resource, 'status': resource_status(resource, latest), 'latest': latest}

    def payload():
        value = request.get_json(silent=True)
        if not isinstance(value, dict) or not value.keys() <= RESOURCE_FIELDS:
            raise ValueError('Некорректные поля ресурса')
        return {key: item.strip() if key in {'name', 'address'} and isinstance(item, str) else item
                for key, item in value.items()}

    def validate(value):
        try:
            resource = complete(value, RESOURCE, Path('wholan.json'), 'netlan.resources')
        except JsonStructureError as error:
            field = str(error).partition('netlan.resources.')[2].split(':', 1)[0].split('[', 1)[0]
            label = {
                'name': 'название', 'address': 'адрес', 'checks': 'типы проверок', 'port': 'порт',
                'interval_seconds': 'интервал', 'timeout_seconds': 'тайм-аут',
                'latency_threshold_ms': 'порог задержки', 'loss_threshold_percent': 'порог потерь',
            }.get(field)
            raise ValueError(f'Проверьте поле «{label}»' if label else 'Проверьте параметры ресурса') from None
        check_port(resource)
        return resource

    def close(resource_id, reason):
        store = catalog.for_resource(resource_id)
        if not store.path.is_file():
            return
        try:
            store.close_incidents(resource_id, reason)
        except sqlite3.Error:
            # JSON уже сохранён. Монитор сверит открытые инциденты при обслуживании базы.
            app.logger.warning('NETLAN: не удалось закрыть инциденты ресурса %s', resource_id)

    @api.get('/resources')
    def list_resources():
        resources = load_config()['netlan']['resources']
        include_availability = request.args.get('availability') == '1'
        now = time()
        rows, availability = [], {}
        counts = dict.fromkeys(('up', 'unstable', 'down', 'pending', 'disabled'), 0)
        for resource in resources:
            resource_id = resource['id']
            store = catalog.for_resource(resource_id)
            row = describe(resource, store.latest(resource))
            rows.append(row)
            counts[row['status']] += 1
            if include_availability:
                history = store.recent_availability(resource_id, now)
                if history is not None:
                    availability[resource_id] = history
        overview = {'resources': rows, 'counts': counts}
        if include_availability:
            overview['availability'] = availability
        return overview

    @api.post('/resources')
    def create():
        try:
            now = time()
            resource = validate({**payload(), 'id': uuid4().hex, 'created_at': now, 'changed_at': now})
            def insert(config):
                resources = config['netlan']['resources']
                if len(resources) >= MAX_RESOURCES:
                    raise ValueError(f'Максимум ресурсов: {MAX_RESOURCES}')
                resources.append(resource)
            with monitor.guard:
                update_config(insert)
                monitor.changed(resource['id'])
        except ValueError as error:
            return {'error': str(error)}, 400
        audit('RESOURCE_ADDED', resource['id'])
        return resource, 201

    @api.put('/resources/<resource_id>')
    def edit(resource_id):
        try:
            changes = payload()
            with monitor.guard:
                old = find(resource_id)
                resource = validate({**old, **changes})
                changed = any(resource.get(key) != old.get(key) for key in RESOURCE_FIELDS - {'name'})
                if changed:
                    resource['changed_at'] = max(time(), math.nextafter(old['changed_at'], math.inf))
                def replace(config):
                    rows = config['netlan']['resources']
                    index = next((index for index, row in enumerate(rows) if row['id'] == resource_id), None)
                    if index is None:
                        abort(404)
                    rows[index] = resource
                update_config(replace)
                if changed:
                    monitor.changed(resource_id)
                    close(resource_id, 'settings_changed')
        except ValueError as error:
            return {'error': str(error)}, 400
        audit('RESOURCE_UPDATED', resource_id)
        return resource

    @api.delete('/resources/<resource_id>')
    def remove(resource_id):
        def delete(config):
            resources = config['netlan']['resources']
            remaining = [row for row in resources if row['id'] != resource_id]
            if len(remaining) == len(resources):
                abort(404)
            config['netlan']['resources'] = remaining
        with monitor.guard:
            update_config(delete)
            monitor.changed(resource_id)
            close(resource_id, 'removed')
        audit('RESOURCE_REMOVED', resource_id)
        return {'ok': True}

    @api.get('/resources/<resource_id>')
    def details(resource_id):
        resource = find(resource_id)
        check = request.args.get('check', 'all')
        period = request.args.get('period', '24h')
        if period not in PERIODS or check not in ('all', *CHECK_TYPES):
            return {'error': 'Недопустимый период или тип проверки'}, 400
        store = catalog.for_resource(resource_id)
        latest = store.latest(resource)
        stats = store.statistics(resource_id, None if check == 'all' else check, period)
        return {
            'resource': describe(resource, latest), **stats,
            'last_success_at': store.last_success(resource_id, resource['checks'] if check == 'all' else [check]),
            'incident_totals': store.incident_totals(resource_id), 'incidents': incident_page(store, resource_id),
        }

    @api.get('/resources/<resource_id>/incidents')
    def incidents(resource_id):
        find(resource_id)
        try:
            stamp = float(request.args['before_time'])
            identifier = int(request.args['before_id'])
            if not math.isfinite(stamp) or stamp < 0 or not 1 <= identifier < 2**63:
                raise ValueError()
        except (KeyError, ValueError):
            return {'error': 'Недопустимая граница истории'}, 400
        return incident_page(catalog.for_resource(resource_id), resource_id, (stamp, identifier))

    @api.post('/resources/<resource_id>/traceroute')
    def trace(resource_id):
        resource = find(resource_id)
        if not TRACE_SLOTS.acquire(blocking=False):
            return {'error': 'Уже выполняется диагностика маршрута'}, 429
        try:
            audit('TRACEROUTE', resource_id)
            return traceroute(resource)
        except ProbeError as error:
            return {'error': str(error)}, 503 if not error.measured else 502
        except (TimeoutError, subprocess.TimeoutExpired):
            return {'error': 'Истекло время диагностики'}, 504
        except OSError:
            return {'error': 'Не удалось выполнить диагностику маршрута'}, 502
        finally:
            TRACE_SLOTS.release()

    @api.delete('/resources/<resource_id>/statistics')
    def clear(resource_id):
        with monitor.guard:
            find(resource_id)
            catalog.for_resource(resource_id).clear(resource_id)
            monitor.changed(resource_id)
        audit('STATISTICS_CLEARED', resource_id)
        return {'ok': True}

    @api.get('/resources/<resource_id>/export')
    def export(resource_id):
        resource = find(resource_id)
        store = catalog.for_resource(resource_id)
        audit('STATISTICS_EXPORTED', resource_id)

        def generate():
            yield json.dumps({'table': 'resource', **resource}, ensure_ascii=False) + '\n'
            if store.path.is_file():
                for table, entry in store.export(resource_id):
                    yield json.dumps({'table': table, **entry}, ensure_ascii=False) + '\n'

        return Response(generate(), mimetype='application/x-ndjson', headers={
            'Content-Disposition': f'attachment; filename="netlan-{resource_id}.jsonl"',
            'X-Content-Type-Options': 'nosniff',
        })

    app.register_blueprint(api)
