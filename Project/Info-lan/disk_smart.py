"""Разбор SMART только для чтения. Импорт не опрашивает диски. Неизвестное состояние не означает исправность."""
import math


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def text(value):
    return str('' if value is None else value)[:256]


def decode_smart(data, returncode=0):
    if not isinstance(data, dict):
        return {'status': 'unavailable', 'reason': 'invalid_output'}
    messages = ' '.join(text(m.get('string')) for m in data.get('smartctl', {}).get('messages', []) if isinstance(m, dict))
    row = {'status': 'unknown', 'reason': '',
           'model': text(data.get('model_name') or data.get('product')),
           'serial': text(data.get('serial_number')), 'firmware': text(data.get('firmware_version') or data.get('revision')),
           'protocol': text(data.get('device', {}).get('protocol')),
           'capacity': number(data.get('user_capacity', {}).get('bytes')),
           'temperature': number(data.get('temperature', {}).get('current')),
           'power_on_hours': number(data.get('power_on_time', {}).get('hours')),
           'power_cycles': number(data.get('power_cycle_count')),
           'rotation_rate': number(data.get('rotation_rate')), 'attributes': [], 'warnings': []}
    code = int(data.get('smartctl', {}).get('exit_status', returncode) or 0)
    if any(word in messages.lower() for word in ('standby', 'sleep mode', 'sleeping')):
        row.update(status='sleeping', reason='standby')
        return row
    if code < 0 or code & 3:
        row.update(status='unavailable', reason='permission' if 'permission' in messages.lower() else 'read_failed')
        return row
    passed = data.get('smart_status', {}).get('passed')
    if passed is False or code & 8:
        row['status'] = 'failed'
    elif passed is True:
        row['status'] = 'ok'
    for attribute in data.get('ata_smart_attributes', {}).get('table', [])[:256]:
        if not isinstance(attribute, dict):
            continue
        ident = attribute.get('id'); raw = attribute.get('raw', {})
        row['attributes'].append({'id': number(ident), 'name': text(attribute.get('name')),
            'value': number(attribute.get('value')), 'worst': number(attribute.get('worst')),
            'threshold': number(attribute.get('thresh')), 'raw': text(raw.get('string', raw.get('value'))),
            'failed': text(attribute.get('when_failed'))})
        if ident in (5, 197, 198) and (number(raw.get('value')) or 0) > 0:
            row['warnings'].append({5:'reallocated',197:'pending',198:'uncorrectable'}[ident])
        # Смысл показателей ресурса SSD зависит от производителя. Используем только явно заданные названия.
        if attribute.get('name') in ('Percent_Lifetime_Remain', 'SSD_Life_Left', 'Remaining_Lifetime_Perc'):
            value = number(attribute.get('value'))
            if value is not None and 0 <= value <= 100:
                row['remaining_percent'] = value
    nvme = data.get('nvme_smart_health_information_log', {})
    if nvme:
        for source, target in [('percentage_used','used_percent'), ('available_spare','available_spare'),
            ('available_spare_threshold','spare_threshold'), ('media_errors','media_errors'),
            ('unsafe_shutdowns','unsafe_shutdowns'), ('num_err_log_entries','error_log_entries')]:
            row[target] = number(nvme.get(source))
        used = number(nvme.get('percentage_used'))
        if used is not None:
            row['remaining_percent'] = max(0, 100-used)
        if (number(nvme.get('critical_warning')) or 0) != 0:
            row['status'] = 'failed'; row['warnings'].append('nvme_critical')
        if used is not None and used >= 100:
            row['warnings'].append('life_exhausted')
        if (number(nvme.get('media_errors')) or 0) > 0:
            row['warnings'].append('media_errors')
        spare, threshold = number(nvme.get('available_spare')), number(nvme.get('available_spare_threshold'))
        if spare is not None and threshold is not None and spare < threshold:
            row['warnings'].append('spare_low')
        for name in ('read', 'written'):
            units = number(nvme.get('data_units_'+name))
            if units is not None:
                row['bytes_'+name] = units*512000
    if code & 4:
        row['warnings'].append('incomplete_read')
        if row['status'] == 'ok': row['status'] = 'unknown'
    if code & 16: row['warnings'].append('attribute_failed')
    if code & 32: row['warnings'].append('past_attribute_failure')
    if code & 64: row['warnings'].append('error_log')
    if code & 128: row['warnings'].append('self_test_log')
    if row['warnings'] and row['status'] == 'ok': row['status'] = 'warning'
    if not row['model'] and passed is None:
        row.update(status='unavailable', reason='unsupported')
    return row
