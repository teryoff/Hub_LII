"""Проверка манифеста и выгрузка выбранного коммита модуля без запуска его кода."""
import json
from hashlib import file_digest
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from urllib.parse import quote, unquote
from module_permissions import validate_declarations

UPDATER = Path(__file__).resolve().parents[2] / 'Offline' / 'hub-update'
sys.path.insert(0, str(UPDATER))
try:
    from update_files import MAX_TOTAL, Repository, validate_tree_path
    from update_state import REPOSITORY, UpdateError, version, version_number
finally:
    sys.path.pop(0)

MANIFEST = 'reg_prog_mod_and_site_for_Hub_LII.json'
MODULE_ID = re.compile(r'[a-z][a-z0-9-]{0,62}', re.ASCII)
RELEASE_ID = re.compile(r'[a-f0-9]{32}', re.ASCII)
INVALID_PATH_CHARS = frozenset('<>:"\\|?*')
MODULE_ICON_MAX_BYTES = 1024 * 1024
BRANCH_PATH = re.compile(r"(?:[A-Za-z0-9._~!$&'()+,;=@/-]|%[A-Fa-f0-9]{2})+", re.ASCII)
INVALID_BRANCH_CHARS = frozenset(' ~^:?*[\\')


class ModuleError(ValueError):
    pass


def github_url(value):
    address = value.strip() if isinstance(value, str) and len(value) <= 160 else ''
    repository, separator, branch_path = address.partition('/tree/')
    match = REPOSITORY.fullmatch(repository)
    if not match:
        raise ModuleError('Укажите HTTPS-ссылку на репозиторий или ветку GitHub')
    owner, name = (part.lower() for part in match.groups())
    name = name.removesuffix('.git')
    if name in {'', '.', '..', '.git'}:
        raise ModuleError('Некорректное имя репозитория')
    source = f'https://github.com/{owner}/{name}'
    if not separator:
        return source
    branch_path = branch_path.removesuffix('/')
    if not BRANCH_PATH.fullmatch(branch_path):
        raise ModuleError('Некорректная ссылка на ветку GitHub')
    try:
        branch = unquote(branch_path, errors='strict')
    except UnicodeError as error:
        raise ModuleError('Некорректная ссылка на ветку GitHub') from error
    if (branch == '@' or branch.startswith('-') or branch.endswith('.') or '..' in branch or '@{' in branch
            or any(ord(char) < 33 or ord(char) == 127 or char in INVALID_BRANCH_CHARS for char in branch)
            or any(not part or part.startswith('.') or part.endswith('.lock') for part in branch.split('/'))):
        raise ModuleError('Некорректное имя ветки GitHub')
    source += '/tree/' + quote(branch, safe='/')
    if len(source) > 160:
        raise ModuleError('Ссылка на ветку GitHub слишком длинная')
    return source


def checked_id(value):
    if not isinstance(value, str) or not MODULE_ID.fullmatch(value) or PureWindowsPath(value).is_reserved():
        raise ModuleError('ID модуля: до 63 строчных латинских букв, цифр и дефисов, начиная с буквы')
    return value


def local_path(root, *parts):
    """Проверяем каждый существующий компонент прежде, чем работать с деревом."""
    path = root
    for part in parts:
        path = path / part
        if not path.is_relative_to(root) or '..' in path.relative_to(root).parts:
            raise ModuleError('Путь должен находиться внутри каталога модуля')
        if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
            raise ModuleError('Ссылки в путях модуля не поддерживаются')
    return path


def relative_parts(value, *, root_allowed=False):
    if root_allowed and value == '.':
        return ()
    if not isinstance(value, str) or not value or len(value) > 400:
        raise ModuleError('Ожидался относительный путь в манифесте')
    try:
        parts = validate_tree_path(value)
    except UpdateError as error:
        raise ModuleError(str(error)) from error
    if any(PureWindowsPath(part).is_reserved() or INVALID_PATH_CHARS.intersection(part) for part in parts):
        raise ModuleError('Недопустимое имя файла модуля')
    return parts


def read_module_icon(release, site_id, value):
    parts = relative_parts(value.replace('\\', '/') if isinstance(value, str) else value)
    if len(parts) < 3 or parts[:2] != ['Modules', site_id] or PurePosixPath(parts[-1]).suffix.lower() != '.png':
        raise ModuleError('site.icon должен указывать на PNG по пути Modules/<ID модуля>/...')
    icon = local_path(release, *parts[2:])
    if not icon.is_file():
        raise ModuleError('PNG аватарки отсутствует в сборке модуля')
    with icon.open('rb') as stream:
        content = stream.read(MODULE_ICON_MAX_BYTES + 1)
    if len(content) > MODULE_ICON_MAX_BYTES or not content.startswith(b'\x89PNG\r\n\x1a\n'):
        raise ModuleError('Аватарка должна быть PNG размером не более 1 МиБ')
    return content


def read_source(root):
    path = local_path(root, 'xyz')
    if not path.is_file():
        raise ModuleError('В модуле должен быть файл xyz с адресом GitHub')
    try:
        with path.open('rb') as stream:
            raw = stream.read(513)
        if len(raw) > 512:
            raise ModuleError('В xyz должен быть один адрес GitHub')
        return github_url(raw.decode('ascii').strip())
    except (OSError, UnicodeError) as error:
        raise ModuleError('Не удалось прочитать файл xyz') from error


def object_fields(value, allowed, label):
    if not isinstance(value, dict) or set(value) - allowed:
        raise ModuleError(f'Некорректные поля {label}')
    return value


def unique_object(items):
    result = dict(items)
    if len(result) != len(items):
        raise ModuleError('В манифесте есть повторяющиеся поля')
    return result


def invalid_constant(constant):
    raise ModuleError(f'Недопустимое значение в манифесте: {constant}')


def text_field(value, label, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ModuleError(f'Некорректное поле {label}')
    if not empty and not value.strip():
        raise ModuleError(f'Поле {label} обязательно')
    return value.strip()


def check_port(value):
    if type(value) is not int or not 1 <= value <= 65535:
        raise ModuleError('Порт должен быть числом от 1 до 65535')
    return value


def read_manifest(root):
    path = local_path(root, MANIFEST)
    if not path.is_file() or path.stat().st_size > 64 * 1024:
        raise ModuleError('Манифест отсутствует или превышает 64 КиБ')
    try:
        document = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique_object,
                              parse_constant=invalid_constant)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError) as error:
        raise ModuleError('Не удалось прочитать JSON манифеста') from error
    object_fields(document, {'manifest_version', 'site', 'project', 'network', 'config', 'updates', 'permissions'}, 'манифеста')
    if type(document.get('manifest_version')) is not int or document['manifest_version'] != 1:
        raise ModuleError('Поддерживается manifest_version 1')
    try:
        permissions = validate_declarations(document.get('permissions', {}))
    except ValueError as error:
        raise ModuleError(str(error)) from error
    site = object_fields(document.get('site'), {'id', 'name', 'description', 'category', 'port', 'entry',
                                               'enabled', 'autostart', 'hub_auth', 'icon'}, 'site')
    site['id'] = checked_id(site.get('id'))
    if site.get('icon') is not None:
        read_module_icon(root, site['id'], site['icon'])
    for key, limit, default in [('name', 80, ''), ('description', 200, ''), ('category', 80, 'MODULES')]:
        site[key] = text_field(site.get(key, default), 'site.' + key, limit, empty=key == 'description')
    for key, default in [('enabled', True), ('autostart', False)]:
        site.setdefault(key, default)
        if type(site[key]) is not bool:
            raise ModuleError(f'Поле site.{key} должно быть логическим')
    if 'port' not in site:
        raise ModuleError('Укажите site.port: число, "auto" или null')
    if site['port'] is not None and site['port'] != 'auto':
        check_port(site['port'])
    if type(site.get('hub_auth', False)) is not bool or site.get('hub_auth') and site['port'] is None:
        raise ModuleError('site.hub_auth должен быть логическим, авторизация доступна веб-модулям')
    network = object_fields(document.get('network', {}), {'additional_ports'}, 'network')
    extra = network.get('additional_ports', [])
    if not isinstance(extra, list) or len(extra) > 32:
        raise ModuleError('Допустимо не более 32 дополнительных портов')
    ports = []
    for item in extra:
        object_fields(item, {'protocol', 'port'}, 'additional_ports')
        key = (item.get('protocol'), check_port(item.get('port')))
        if key[0] not in ('tcp', 'udp') or key in ports:
            raise ModuleError('Неверный протокол или повтор порта в манифесте')
        ports.append(key)

    project = object_fields(document.get('project'), {'directory', 'runtime', 'arguments'}, 'project')
    folder = local_path(root, *relative_parts(project.get('directory'), root_allowed=True))
    entry = local_path(folder, *relative_parts(site.get('entry')))
    if entry.suffix.lower() != '.py' or not entry.is_file():
        raise ModuleError('Точка входа должна быть существующим файлом Python')
    arguments = project.get('arguments', [])
    if not isinstance(arguments, list) or len(arguments) > 40 or any(
        not isinstance(value, str) or len(value) > 2048 or '\0' in value for value in arguments
    ):
        raise ModuleError('Аргументы запуска должны быть массивом строк')
    runtime = object_fields(project.get('runtime'), {'type', 'minimum_version', 'venv', 'requirements'}, 'runtime')
    if runtime.get('type') != 'python':
        raise ModuleError('Поддерживаются Python-модули')
    requested = runtime.get('minimum_version', '')
    if not isinstance(requested, str) or not re.fullmatch(r'3\.\d{1,2}(?:\.\d{1,2})?', requested):
        raise ModuleError('Укажите минимальную версию Python, например 3.12')
    if sys.version_info[:3] < tuple(map(int, requested.split('.'))):
        raise ModuleError(f'Модулю нужен Python {requested} или новее')
    # Старые манифесты версии 1 могут содержать config, venv и requirements.
    # Файлы данных и окружение подготавливает точка входа модуля.

    updates = object_fields(document.get('updates', {}), {'repository_file'}, 'updates')
    if updates.get('repository_file', 'xyz') != 'xyz':
        raise ModuleError('Источник обновлений должен храниться в файле xyz')
    marker = version(p.name for p in root.iterdir() if p.is_file() and not p.is_symlink())
    return dict(site=site, project=folder.relative_to(root).as_posix(), entry=entry.relative_to(folder).as_posix(),
                arguments=arguments, additional_ports=ports, version=marker, source=read_source(root),
                permissions=permissions)


def package_file(name):
    parts = relative_parts(name)
    if any(part.casefold() in {'.git', '.venv', '__pycache__', 'node_modules'} for part in parts):
        return None
    return 'module'


def prepared_tree(root):
    """Хешируем ровно подготовленный набор файлов, включая манифест и маркер."""
    checked = {}
    root = local_path(root.parent, root.name)
    if not root.is_dir():
        raise ModuleError('Подготовленная сборка отсутствует')
    def walk_error(exc):
        raise exc
    for directory, folders, files in os.walk(root, onerror=walk_error):
        parent = Path(directory)
        for name in folders:
            local_path(parent, name)
        for name in files:
            path = local_path(parent, name)
            mode = path.lstat().st_mode
            if not stat.S_ISREG(mode):
                raise ModuleError('Подготовленная сборка содержит необычный файл')
            with path.open('rb') as stream:
                checked[path.relative_to(root).as_posix()] = (stat.S_IMODE(mode), file_digest(stream, 'sha256').hexdigest())
    return checked


def fetch_package(repository, source, destination):
    repo_url, separator, branch = source.partition('/tree/')
    try:
        if separator:
            sha = repository.fetch(repo_url, depth=1, ref='refs/heads/' + unquote(branch))
        else:
            sha = repository.fetch(repo_url, depth=1)
        entries = repository.tree(sha, select=package_file)
        if sum(item[1] for item in entries.values()) > MAX_TOTAL:
            raise ModuleError('Размер модуля превышает 512 МиБ')
        with repository.blobs() as read:
            for name, item in entries.items():
                target = local_path(destination, *relative_parts(name))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(read(item))
                target.chmod(item[2] & 0o777)
        manifest = read_manifest(destination)
    except (OSError, UnicodeError, UpdateError) as error:
        raise ModuleError(str(error) if isinstance(error, UpdateError) else 'Не удалось подготовить файлы модуля') from error
    if manifest['source'] != source:
        raise ModuleError('Адрес в xyz скачанного модуля должен совпадать с проверяемым источником')
    return sha, manifest
