"""Объединённое представление отдельных документов HomeLAN с общими блокировками и записью Common.

Адаптеры работают с одним проверенным представлением. Старые бэкапы не преобразуются.
Журнал предварительной записи позволяет завершить прерванную транзакцию с несколькими документами.
"""
from copy import deepcopy
from pathlib import Path
from threading import RLock, local
from home_read_cache import detached

_active = local()
_MISSING = object()
_cache_lock = RLock()
_cache = {}

PARTS = {
    'homelan_devices': ('devices', 'profiles', 'zigbee_removed'),
    'homelan_rooms': ('rooms',),
    'homelan_scenarios': ('scenarios', 'graphs', 'api_sources'),
}
NAMES = ('homelan', *PARTS, 'homelan_secrets', 'homelan_state')
CONFIG_NAMES = tuple(name for name in NAMES if name != 'homelan_state')


def _fingerprint(path):
    try:
        stat = path.stat()
        return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
    except FileNotFoundError:
        return None


def handles(path):
    import common_config as c
    path = Path(path).absolute()
    return path == c.HOMELAN_RUNTIME_FILE or (
        path.parent == c.CONFIG_DIR and path.stem in CONFIG_NAMES and path.suffix == '.json')


def _path(name):
    import common_config as c
    return c.get_named_config_file(name)


def _prepare(name, value):
    import common_config as c
    path = _path(name)
    if name == 'homelan' and isinstance(value, dict) and set(value) & {'rooms', 'devices', 'scenarios', 'graphs', 'firebase', 'api_sources'}:
        raise c.ConfigReadError('Старая структура HomeLAN')
    return c._prepare_document(path, value, c.JSON_FILE_DEFAULTS[path])


def _recover():
    import common_config as c
    journal = c.CONFIG_DIR / '.homelan-transaction.json'
    if not journal.exists():
        return
    try:
        value = c.read_json_resource(journal)
        if not isinstance(value, dict) or value.get('version') != 1 or not isinstance(value.get('documents'), dict) or set(value['documents']) != set(NAMES):
            raise c.ConfigReadError('Повреждён журнал сохранения HomeLAN')
        documents = {name: _prepare(name, doc) for name, doc in value['documents'].items()}
        _view(documents)  # Проверяем ссылки между документами перед записью.
    except (c.ConfigReadError, c.JsonStructureError):
        from config_recovery import archive_broken
        archive_broken(journal)
        return
    for name, document in documents.items():
        path = _path(name)
        c._read_json_unlocked(path, c.JSON_FILE_DEFAULTS[path],
            prepare=lambda value, name=name: _prepare(name, value))
        c._save_json_unlocked(path, document)
    journal.unlink()


def _view(documents):
    from schemas.home import prepare
    # prepare() возвращает собственную структуру. Эти реестры не нужно копировать второй раз.
    result = dict(documents['homelan'])
    result.pop('storage_version', None)
    for name, keys in PARTS.items():
        for key in keys:
            result[key] = documents[name][key]
    return prepare(result, _path('homelan'))


def _publish(documents, before):
    import common_config as c
    changes = {name: value for name, value in documents.items()
               if value != before.get(name) or not _path(name).exists()}
    if not changes:
        return {}
    if set(changes) == {'homelan_state'}:
        # В файле состояния нет ссылок на другие документы. Атомарная замена уже позволяет прочитать
        # целую старую или новую версию. Журнал для шести документов здесь не нужен.
        path = _path('homelan_state')
        c._save_json_unlocked(path, changes['homelan_state'])
        return {'homelan_state': _fingerprint(path)}
    journal = c.CONFIG_DIR / '.homelan-transaction.json'
    # Все шесть документов в журнале позволяют проверить и повторить запись после отключения питания.
    c._save_json_unlocked(journal, {'version': 1, 'documents': documents})
    written = {}
    for name, document in changes.items():
        c._save_json_unlocked(_path(name), document)
        written[name] = _fingerprint(_path(name))
    journal.unlink()
    return written


def _operate_documents(documents, name, callback, *, view=None, sections=(), encoded=None):
    from schemas.home import prepare
    if callback is None:
        value = ((view if view is not None else _view(documents))
                 if name == 'homelan' else documents[name])
        return detached(value, sections, {} if encoded is None else encoded, name)
    current = _view(documents) if name == 'homelan' else deepcopy(documents[name])
    result = callback(current)
    updated = current if result is None else result
    # Вложенные транзакции Common могли изменить другие документы во время работы обработчика.
    # Копирование при записи изолирует эти изменения и структуры в кеше.
    prepared = dict(documents)
    if name == 'homelan':
        settings = prepare(updated, _path(name))
        for part, keys in PARTS.items():
            prepared[part] = dict(documents[part])
            for key in keys:
                prepared[part][key] = settings.pop(key)
        prepared['homelan_secrets'] = deepcopy(documents['homelan_secrets'])
        settings['storage_version'] = 2
        prepared['homelan'] = settings
        # Проверяем файлы, изменившиеся при разделении общего представления на документы.
        for item in CONFIG_NAMES:
            prepared[item] = _prepare(item, prepared[item])
    else:
        prepared[name] = _prepare(name, updated)
    view = _view(prepared) if name != 'homelan_state' else None
    documents.clear()
    documents.update(prepared)
    return deepcopy(view if name == 'homelan' else documents[name])


def read(name, *sections):
    """Читаем все данные или выбранные разделы верхнего уровня под штатной блокировкой HomeLAN."""
    if name not in (*NAMES, 'homelan_runtime'):
        raise ValueError('Unknown HomeLAN document')
    if any(not isinstance(key, str) for key in sections):
        raise TypeError('HomeLAN section names must be strings')
    return operate(_path(name), sections=sections)


def operate(path, callback=None, *, replacement=_MISSING, sections=()):
    import common_config as c
    name = Path(path).stem
    replaced = set()
    if sections and (callback is not None or replacement is not _MISSING):
        raise ValueError('HomeLAN section selection is read-only')
    if replacement is not _MISSING:
        callback = lambda current: deepcopy(replacement)
        replaced = {'homelan', *PARTS} if name == 'homelan' else {name}
    nested = getattr(_active, 'documents', None)
    if nested is not None:
        return _operate_documents(nested, name, callback, sections=sections)
    # Файловая блокировка синхронизирует процессы. RLock защищает кеш внутри процесса.
    with _cache_lock, c.json_file_lock(c.CONFIG_DIR / 'homelan-documents'):
        root = str(c.CONFIG_DIR)
        try:
            return _operate_locked(root, name, callback, replaced, sections=sections)
        except BaseException:
            _cache.pop(root, None)
            raise


def _operate_locked(root, name, callback, replaced, *, sections=()):
    import common_config as c
    if (c.CONFIG_DIR / '.homelan-transaction.json').exists():
        _cache.pop(root, None)
        _recover()
    cached = _cache.get(root, {})
    encoded = cached.get('encoded', {})
    documents = {}
    before = {}
    stamps = {}
    for item in NAMES:
        file = _path(item)
        stamp = _fingerprint(file)
        entry = cached.get('entries', {}).get(item)
        if stamp is not None and entry is not None and entry[0] == stamp:
            prepared, recovered = entry[1], False
        else:
            prepared, recovered = c._read_json_unlocked(file, c.JSON_FILE_DEFAULTS[file],
                prepare=lambda value, item=item: _prepare(item, value))
        stamps[item] = stamp
        if item in replaced:
            before[item] = None
            prepared = _prepare(item, {})
        else:
            before[item] = None if recovered else prepared
        documents[item] = prepared
    try:
        same_config = all(cached.get('entries', {}).get(item, (None, None))[1] is documents[item]
                          for item in CONFIG_NAMES)
        view = cached['view'] if same_config else _view(documents)
    except c.JsonStructureError:
        # При потере реестра комнат ссылки на комнаты в устройствах могут стать недействительными.
        # Сохраняем копию только затронутого документа. Остальные файлы HomeLAN не трогаем.
        candidate = dict(documents)
        candidate['homelan_devices'] = _prepare('homelan_devices', {})
        view = _view(candidate)
        from config_recovery import archive_broken
        archive_broken(_path('homelan_devices'))
        before['homelan_devices'] = None
        documents = candidate
    if not replaced:
        # Восстанавливаем сохранённые документы отдельно от данных запроса API, которые ещё могут быть отклонены.
        stamps.update(_publish(documents, before))
        before = dict(documents)
    initial = dict(documents)
    _active.documents = documents
    try:
        result = _operate_documents(documents, name, callback, view=view, sections=sections, encoded=encoded)
    finally:
        del _active.documents
    stamps.update(_publish(documents, before))
    if any(documents[item] is not initial[item] for item in CONFIG_NAMES):
        view = _view(documents)
    # При ручных правках блокировку Common могут не брать. Не связываем старые разобранные данные
    # с файлом, который изменился во время этой операции.
    if all(stamps[item] is not None and stamps[item] == _fingerprint(_path(item)) for item in NAMES):
        if root not in _cache and len(_cache) >= 8:
            _cache.pop(next(iter(_cache)))
        # Сразу сбрасываем сериализованные копии изменённых документов, даже если
        # при записи не читалась версия из кеша.
        sources = {**documents, 'homelan': view}
        encoded = {key: entry for key, entry in encoded.items() if entry[0] is sources[key]}
        _cache[root] = {'entries': {item: (stamps[item], documents[item]) for item in NAMES},
                       'view': view, 'encoded': encoded}
    else:
        _cache.pop(root, None)
    return result
