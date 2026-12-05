"""SQLite NETLAN. Сводки хранят суммы и веса исходных показаний."""
from contextlib import closing, contextmanager
import json
import re
import sqlite3
from time import time


DAY = 86400
STEPS = (('stats_1m', 60), ('stats_5m', 300), ('stats_1h', 3600), ('stats_1d', DAY))
RETENTION = (7 * DAY, 30 * DAY, 90 * DAY, 365 * DAY)
PERIODS = {
    '1h': (3600, 5), '6h': (21600, 30), '24h': (DAY, 60), '7d': (7 * DAY, 300),
    '30d': (30 * DAY, 3600), '90d': (90 * DAY, 10800), '1y': (365 * DAY, DAY),
    'all': (None, DAY),
}
OVERVIEW_BUCKET_SECONDS = 60
OVERVIEW_BUCKETS = 60
PHASES = ('jitter_ms', 'dns_ms', 'tcp_ms', 'tls_ms', 'http_wait_ms')
MEASUREMENT_FIELDS = (
    'ok', 'latency_min_ms', 'latency_avg_ms', 'latency_max_ms', 'latency_count',
    'packets_sent', 'packets_lost', *PHASES, 'http_code', 'received_ip', 'received_ips',
    'certificate_expires_at', 'error_type', 'error',
)
SUMMARY_FIELDS = (
    'passed', 'failed', 'unknown', 'latency_min_ms', 'latency_max_ms',
    'latency_sum', 'latency_count', 'packets_sent', 'packets_lost',
    *(f'{metric}_{suffix}' for metric in PHASES for suffix in ('sum', 'count')),
    'last_success_at',
)
RAW_VALUES = (
    'ok IS 1', 'ok IS 0', 'ok IS NULL', 'latency_min_ms', 'latency_max_ms',
    'latency_avg_ms * latency_count', 'latency_count', 'packets_sent', 'packets_lost',
    *(expression for field in PHASES for expression in (field, f'{field} IS NOT NULL')),
    'CASE WHEN ok IS 1 THEN checked_at END',
)
EXTREMES = {'latency_min_ms': 'MIN', 'latency_max_ms': 'MAX', 'last_success_at': 'MAX'}
AGGREGATES = ', '.join(f'{EXTREMES.get(name, "SUM")}({name}) AS {name}' for name in SUMMARY_FIELDS)
RAW_SUMMARY = ', '.join(f'{value} AS {name}' for value, name in zip(RAW_VALUES, SUMMARY_FIELDS))
SUMMARY_COLUMNS = ', '.join(SUMMARY_FIELDS)
LATEST_SQL = '''
    SELECT checked_at AS stamp, details AS latest FROM measurements
    WHERE resource_id = ? AND check_type = ? AND checked_at >= ?
    ORDER BY checked_at DESC LIMIT 1
'''
RESOURCE_ID = re.compile(r'[a-f0-9]{32}')


def mean(total, count):
    return total / count if count else None


def summarize(row):
    return {
        'passed': row['passed'] or 0, 'failed': row['failed'] or 0, 'unknown': row['unknown'] or 0,
        'availability_percent': mean((row['passed'] or 0) * 100, (row['passed'] or 0) + (row['failed'] or 0)),
        'latency_min_ms': row['latency_min_ms'],
        'latency_max_ms': row['latency_max_ms'],
        'latency_avg_ms': mean(row['latency_sum'], row['latency_count']),
        'packets_sent': row['packets_sent'],
        'packets_lost': row['packets_lost'],
        'loss_percent': mean((row['packets_lost'] or 0) * 100, row['packets_sent']),
        'last_success_at': row['last_success_at'],
        **{field: mean(row[f'{field}_sum'], row[f'{field}_count']) for field in PHASES},
    }


class NetlanCatalog:
    def __init__(self, path):
        self.path = path

    def initialize(self):
        self.path.mkdir(parents=True, exist_ok=True)

    def for_resource(self, resource_id):
        if not RESOURCE_ID.fullmatch(resource_id):
            raise ValueError('Некорректный ID ресурса NETLAN')
        return NetlanStore(self.path / f'{resource_id}.sqlite3')

    def stored_ids(self):
        return (path.stem for path in self.path.glob('*.sqlite3') if RESOURCE_ID.fullmatch(path.stem))


class NetlanStore:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def database(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def initialize(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.database() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS measurements (
                    resource_id TEXT NOT NULL, check_type TEXT NOT NULL, checked_at REAL NOT NULL,
                    ok INTEGER, latency_min_ms REAL, latency_avg_ms REAL, latency_max_ms REAL,
                    latency_count INTEGER, packets_sent INTEGER, packets_lost INTEGER, jitter_ms REAL,
                    dns_ms REAL, tcp_ms REAL, tls_ms REAL, http_wait_ms REAL, http_code INTEGER,
                    received_ip TEXT, received_ips TEXT, certificate_expires_at REAL,
                    error_type TEXT, error TEXT, details TEXT NOT NULL,
                    PRIMARY KEY (resource_id, check_type, checked_at)
                ) WITHOUT ROWID;
                CREATE INDEX IF NOT EXISTS measurements_age ON measurements(checked_at);
                CREATE INDEX IF NOT EXISTS measurements_success ON measurements(resource_id, check_type, checked_at)
                    WHERE ok=1;
                CREATE TABLE IF NOT EXISTS incidents (
                    id INTEGER PRIMARY KEY,
                    resource_id TEXT NOT NULL, check_type TEXT NOT NULL, reason TEXT NOT NULL,
                    description TEXT NOT NULL, started_at REAL NOT NULL, last_seen_at REAL NOT NULL,
                    ended_at REAL, duration_seconds REAL NOT NULL DEFAULT 0,
                    latency_max_ms REAL, packets_sent INTEGER, packets_lost INTEGER,
                    state TEXT NOT NULL, end_reason TEXT
                );
                CREATE INDEX IF NOT EXISTS incidents_history ON incidents(resource_id, started_at DESC, id DESC);
                CREATE UNIQUE INDEX IF NOT EXISTS incidents_active ON incidents(resource_id, check_type, reason)
                    WHERE state = 'active';
            ''')
            for table, _ in STEPS:
                counters = {'passed', 'failed', 'unknown', 'packets_sent', 'packets_lost'}
                fields = ', '.join(
                    f'{name} {"INTEGER" if name.endswith("_count") or name in counters else "REAL"}'
                    for name in SUMMARY_FIELDS
                )
                db.execute(f'''
                    CREATE TABLE IF NOT EXISTS {table} (
                        resource_id TEXT NOT NULL, check_type TEXT NOT NULL, bucket INTEGER NOT NULL,
                        {fields}, last_checked_at REAL NOT NULL, latest TEXT NOT NULL,
                        PRIMARY KEY (resource_id, check_type, bucket)
                    ) WITHOUT ROWID
                ''')
                db.execute(f'CREATE INDEX IF NOT EXISTS {table}_age ON {table}(bucket)')

    def record(self, resource_id, stamp, results, signals, previous, interval, changed_at=0):
        """Замеры и переходы инцидентов фиксируются одной транзакцией."""
        with self.database() as db:
            columns = ', '.join(('resource_id', 'check_type', 'checked_at', *MEASUREMENT_FIELDS, 'details'))
            marks = ', '.join('?' for _ in range(len(MEASUREMENT_FIELDS) + 4))
            for result in results:
                values = [result.get(field) for field in MEASUREMENT_FIELDS]
                index = MEASUREMENT_FIELDS.index('received_ips')
                if values[index] is not None:
                    values[index] = json.dumps(values[index], ensure_ascii=False)
                db.execute(f'INSERT INTO measurements ({columns}) VALUES ({marks})', (
                    resource_id, result['check_type'], result.get('checked_at', stamp),
                    *values, json.dumps(result, ensure_ascii=False),
                ))
            db.execute('''
                UPDATE incidents SET state='closed', ended_at=last_seen_at, end_reason='settings_changed'
                WHERE resource_id=? AND state='active' AND last_seen_at<?
            ''', (resource_id, changed_at))
            self._update_incidents(db, resource_id, stamp, signals, previous, interval)

    def _update_incidents(self, db, resource_id, stamp, signals, previous, interval):
        active = {(row['check_type'], row['reason']): row for row in db.execute(
            "SELECT * FROM incidents WHERE resource_id = ? AND state = 'active'", (resource_id,)
        )}
        recovered = set()
        for kind, (result, reasons) in signals.items():
            if result['ok'] is None:
                continue
            for (check, reason), incident in active.items():
                if check == kind and reason not in reasons:
                    metric = {'latency': 'latency_avg_ms', 'loss': 'packets_sent'}.get(reason)
                    if metric and result.get(metric) is None:
                        continue
                    elapsed = self._elapsed(incident, previous, stamp, interval)
                    db.execute('''
                        UPDATE incidents SET state='closed', ended_at=?, end_reason=?,
                            duration_seconds=duration_seconds+? WHERE id=?
                    ''', (stamp, 'cause_changed' if reasons else 'recovered', elapsed, incident['id']))
                    if not reasons:
                        recovered.add(kind)
            for reason, description in reasons.items():
                incident = active.get((kind, reason))
                maximum = result.get('latency_max_ms')
                sent, lost = (result.get('packets_sent'), result.get('packets_lost'))
                if incident is None:
                    db.execute('''
                        INSERT INTO incidents (resource_id, check_type, reason, description, started_at,
                            last_seen_at, latency_max_ms, packets_sent, packets_lost, state)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'active')
                    ''', (resource_id, kind, reason, description, stamp, stamp, maximum, sent, lost))
                else:
                    elapsed = self._elapsed(incident, previous, stamp, interval)
                    maximum = max((value for value in (maximum, incident['latency_max_ms'])
                                   if value is not None), default=None)
                    if sent is not None:
                        sent += incident['packets_sent'] or 0
                        lost = (lost or 0) + (incident['packets_lost'] or 0)
                    else:
                        sent, lost = incident['packets_sent'], incident['packets_lost']
                    db.execute('''
                        UPDATE incidents SET last_seen_at=?, duration_seconds=duration_seconds+?,
                            latency_max_ms=?, packets_sent=?, packets_lost=? WHERE id=?
                    ''', (stamp, elapsed, maximum, sent, lost, incident['id']))
        db.executemany('''
            INSERT INTO incidents (resource_id, check_type, reason, description, started_at, last_seen_at,
                ended_at, state) VALUES (?, ?, 'recovered', 'Связь восстановлена', ?, ?, ?, 'recovery')
        ''', ((resource_id, kind, stamp, stamp, stamp) for kind in recovered))

    @staticmethod
    def _elapsed(incident, previous, stamp, interval):
        # После остановки процесса, пропуска замера или сбоя утилиты нет подтверждения простоя.
        elapsed = stamp - incident['last_seen_at']
        return elapsed if previous == incident['last_seen_at'] and 0 <= elapsed <= interval * 2 else 0

    def close_incidents(self, resource_id, reason):
        with self.database() as db:
            db.execute('''
                UPDATE incidents SET state='closed', ended_at=last_seen_at, end_reason=?
                WHERE resource_id=? AND state='active'
            ''', (reason, resource_id))

    def reconcile_incidents(self, resource_id, resource):
        if not resource or not resource['enabled']:
            self.close_incidents(resource_id, 'settings_changed')
            return
        with self.database() as db:
            db.execute('''
                UPDATE incidents SET state='closed', ended_at=last_seen_at, end_reason='settings_changed'
                WHERE resource_id=? AND state='active' AND last_seen_at<?
            ''', (resource_id, resource['changed_at']))

    def compact(self, now=None):
        now = time() if now is None else now
        pending = False
        source = 'measurements'
        for (target, width), age in zip(STEPS, RETENTION):
            cutoff = int((now - age) // width) * width
            pending |= self._compact_tier(source, target, width, cutoff)
            source = target
        return pending

    def _compact_tier(self, source, target, width, cutoff):
        raw = source == 'measurements'
        stamp = 'checked_at' if raw else 'bucket'
        checked = 'checked_at' if raw else 'last_checked_at'
        latest = 'details' if raw else 'latest'
        columns = RAW_SUMMARY if raw else SUMMARY_COLUMNS
        with self.database() as db:
            db.execute('BEGIN IMMEDIATE')
            last = db.execute(
                f'SELECT {stamp} FROM {source} WHERE {stamp} < ? ORDER BY {stamp} LIMIT 1 OFFSET 20000',
                (cutoff,),
            ).fetchone()
            if last:
                first = db.execute(f'SELECT MIN({stamp}) FROM {source}').fetchone()[0]
                bound = max(int(last[0] // width), int(first // width) + 1) * width
                cutoff = min(cutoff, bound)
            # При повторной агрегации в существующий бакет складываем веса, в том числе после простоя.
            updates = []
            for field in SUMMARY_FIELDS:
                old, new = f'{target}.{field}', f'excluded.{field}'
                if field in EXTREMES:
                    expression = f'COALESCE({EXTREMES[field]}({old}, {new}), {old}, {new})'
                else:
                    expression = f'CASE WHEN {old} IS NULL AND {new} IS NULL THEN NULL ELSE COALESCE({old},0)+COALESCE({new},0) END'
                updates.append(f'{field} = {expression}')
            db.execute(f'''
                WITH source_rows AS (
                    SELECT resource_id, check_type, CAST({stamp} / ? AS INTEGER) * ? AS bucket,
                        {checked} AS last_checked_at, {latest} AS latest, {columns}
                    FROM {source} WHERE {stamp} < ?
                ), ranked AS (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY resource_id, check_type, bucket ORDER BY last_checked_at DESC
                    ) AS rank FROM source_rows
                )
                INSERT INTO {target} (resource_id, check_type, bucket, {SUMMARY_COLUMNS}, last_checked_at, latest)
                SELECT resource_id, check_type, bucket, {AGGREGATES}, MAX(last_checked_at),
                    MAX(CASE WHEN rank=1 THEN latest END)
                FROM ranked GROUP BY resource_id, check_type, bucket
                ON CONFLICT(resource_id, check_type, bucket) DO UPDATE SET {', '.join(updates)},
                    latest=CASE WHEN excluded.last_checked_at >= {target}.last_checked_at
                                THEN excluded.latest ELSE {target}.latest END,
                    last_checked_at=MAX({target}.last_checked_at, excluded.last_checked_at)
            ''', (width, width, cutoff))
            db.execute(f'DELETE FROM {source} WHERE {stamp} < ?', (cutoff,))
        return last is not None

    def latest(self, resource):
        if not self.path.is_file():
            return {}
        output = {}
        with self.database() as db:
            db.execute('BEGIN')
            for check in resource['checks']:
                previous = (resource['id'], check, resource['changed_at'])
                row = db.execute(LATEST_SQL, previous).fetchone()
                if row is None:
                    for table, step in STEPS:
                        row = db.execute(f'''
                            SELECT last_checked_at AS stamp, latest FROM {table}
                            WHERE resource_id=? AND check_type=? AND bucket>=CAST(? / {step} AS INTEGER)*{step}
                            ORDER BY bucket DESC LIMIT 1
                        ''', previous).fetchone()
                        if row is not None:
                            break
                if row and row['stamp'] >= resource['changed_at']:
                    output[check] = {'checked_at': row['stamp'], **json.loads(row['latest'])}
        return output

    @staticmethod
    def _history_rows(resource_id, check, since):
        pieces, params = [], []
        for table, width in [('measurements', 0), *STEPS]:
            stamp = 'bucket' if width else 'checked_at'
            columns = SUMMARY_COLUMNS if width else RAW_SUMMARY
            condition = 'resource_id = ? AND ' + ('check_type = ? AND ' if check else '')
            # Последний бакет может пересекать левую границу выбранного периода.
            pieces.append(f'SELECT {stamp} AS stamp, {columns} FROM {table} WHERE {condition} {stamp} >= ?')
            params.extend([resource_id, *([check] if check else []), int(since // width) * width if width else since])
        return ' UNION ALL '.join(pieces), params

    def statistics(self, resource_id, check, period, now=None):
        now = time() if now is None else now
        seconds, step = PERIODS[period]
        since = now - seconds if seconds else 0
        history, params = self._history_rows(resource_id, check, since)
        if not self.path.is_file():
            return {'summary': summarize(dict.fromkeys(SUMMARY_FIELDS)), 'points': [], 'step': step,
                    'since': since if seconds else now - DAY, 'until': now}
        with self.database() as db:
            db.execute('BEGIN')
            totals = db.execute(f'SELECT {AGGREGATES} FROM ({history})', params).fetchone()
            if not seconds:
                oldest = db.execute(f'SELECT MIN(stamp) FROM ({history})', params).fetchone()[0]
                since = min(now, oldest) if oldest is not None else now - DAY
                step = max(DAY, (1 + int((now - since) // (400 * DAY))) * DAY)
            points = db.execute(f'''
                SELECT CAST(stamp / ? AS INTEGER) * ? AS bucket, {AGGREGATES} FROM ({history})
                GROUP BY bucket ORDER BY bucket
            ''', [step, step, *params])
            return {'summary': summarize(totals), 'points': [
                {'time': max(row['bucket'], since), **summarize(row)} for row in points
            ], 'step': step, 'since': since, 'until': now}

    def recent_availability(self, resource_id, now=None):
        if not self.path.is_file():
            return None
        now = time() if now is None else now
        since = now - OVERVIEW_BUCKETS * OVERVIEW_BUCKET_SECONDS
        with self.database() as db:
            buckets = db.execute('''
                SELECT CAST((checked_at - ?) / ? AS INTEGER) AS bucket,
                    SUM(ok) AS passed, COUNT(*) AS checked
                FROM measurements INDEXED BY measurements_age
                WHERE checked_at >= ? AND checked_at < ? AND ok IS NOT NULL
                    AND resource_id = ?
                GROUP BY bucket
            ''', (since, OVERVIEW_BUCKET_SECONDS, since, now, resource_id)).fetchall()
        if not buckets:
            return None
        values = [None] * OVERVIEW_BUCKETS
        for bucket in buckets:
            values[bucket['bucket']] = 100 * bucket['passed'] / bucket['checked']
        return {
            'values': values,
            'percent': 100 * sum(bucket['passed'] for bucket in buckets) / sum(bucket['checked'] for bucket in buckets),
        }

    def incident_totals(self, resource_id):
        if not self.path.is_file():
            return {'count': 0, 'downtime_seconds': 0, 'active': 0}
        with self.database() as db:
            # На ресурс одновременно приходится один общий инцидент недоступности.
            # Его длительность уже учитывает только промежутки между подтверждёнными замерами.
            return dict(db.execute('''
                SELECT COUNT(*) AS count,
                    COALESCE(SUM(CASE WHEN check_type='resource' AND reason='unavailable'
                        THEN duration_seconds END), 0) AS downtime_seconds,
                    COALESCE(SUM(state='active'), 0) AS active
                FROM incidents WHERE resource_id=? AND state!='recovery'
            ''', (resource_id,)).fetchone())

    def last_success(self, resource_id, check_types):
        if not self.path.is_file():
            return None
        with self.database() as db:
            db.execute('BEGIN')
            latest = []
            for kind in check_types:
                params = (resource_id, kind)
                stamp = db.execute('''
                    SELECT MAX(checked_at) FROM measurements WHERE resource_id=? AND check_type=? AND ok=1
                ''', params).fetchone()[0]
                if stamp is None:
                    for table, _ in STEPS:
                        stamp = db.execute(f'''
                            SELECT MAX(last_success_at) FROM {table} WHERE resource_id=? AND check_type=?
                        ''', params).fetchone()[0]
                        if stamp is not None:
                            break
                if stamp is not None:
                    latest.append(stamp)
            return max(latest, default=None)

    def incidents(self, resource_id, *, before=None, limit=51):
        if not self.path.is_file():
            return []
        clause = ' AND (started_at, id) < (?, ?)' if before else ''
        with self.database() as db:
            rows = db.execute(f'''
                SELECT * FROM incidents WHERE resource_id=? {clause}
                ORDER BY started_at DESC, id DESC LIMIT ?
            ''', (resource_id, *(before or ()), limit))
            return [dict(row) for row in rows]

    def clear(self, resource_id):
        if not self.path.is_file():
            return
        with self.database() as db:
            for table, _ in [('measurements', 0), *STEPS]:
                db.execute(f'DELETE FROM {table} WHERE resource_id=?', (resource_id,))

    def export(self, resource_id):
        """Построчная выгрузка согласованного снимка всех сохранённых уровней."""
        with self.database() as db:
            db.execute('PRAGMA query_only=ON')
            db.execute('BEGIN')
            for table, stamp in [('measurements', 'checked_at'), *[(table, 'bucket') for table, _ in STEPS],
                                 ('incidents', 'started_at')]:
                for row in db.execute(
                    f'SELECT * FROM {table} WHERE resource_id=? ORDER BY {stamp}', (resource_id,)
                ):
                    value = dict(row)
                    for key in ('details', 'latest', 'received_ips'):
                        if value.get(key):
                            value[key] = json.loads(value[key])
                    yield table, value
