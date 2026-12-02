"""Преобразуем зависимости Node из образа в обычные файлы без символических ссылок."""
import json
import posixpath


def export_tree(image, source, destination, output, *, skip=()):
    source = image.resolve(source)
    item = image.entries[source]
    if item.kind == 'file':
        if destination in output:
            raise ValueError('Duplicate bundle path: ' + destination)
        output[destination] = item
        return
    if item.kind != 'dir':
        raise ValueError('Unsupported image item')
    pending = [(source, destination, ())]
    while pending:
        path, target, ancestors = pending.pop()
        actual = image.resolve(path)
        item = image.entries[actual]
        if item.kind == 'file':
            if target in output:
                raise ValueError('Duplicate bundle path: ' + target)
            output[target] = item
            continue
        if actual in ancestors or len(ancestors) > 80:
            raise ValueError('Circular source directory')
        for name in image.children(actual):
            if name not in skip:
                pending.append((actual + '/' + name, target + '/' + name, ancestors + (actual,)))
        if len(output) > 50000:
            raise ValueError('Too many bundle files')


def module_locations(directory, name):
    """Ищем node_modules вверх по дереву, включая родительские каталоги пакетов с областью имён."""
    while directory:
        if posixpath.basename(directory) != 'node_modules':
            yield directory + '/node_modules/' + name
        directory = posixpath.dirname(directory)


def export_node_app(image, source, destination, output):
    installed = {}
    queue = [(image.resolve(source), destination)]
    # Каждая пара исходного и выходного пакетов обрабатывается один раз.
    # Зависимости повторно используют ближайшего совпадающего предка, в том числе при цикле.
    while queue:
        actual, target = queue.pop(0)
        export_tree(image, actual, target, output, skip=('node_modules', '.git'))
        metadata = json.loads(image.read(actual + '/package.json'))
        dependencies = dict(metadata.get('dependencies', {}))
        optional = set(metadata.get('optionalDependencies', {})) | set(metadata.get('peerDependencies', {}))
        names = sorted(set(dependencies) | optional)
        for name in names:
            if not isinstance(name, str) or any(p in ('', '.', '..') for p in name.split('/')) or '\\' in name:
                raise ValueError('Invalid Node dependency name')
            found = None
            for candidate in module_locations(actual, name):
                try:
                    resolved = image.resolve(candidate)
                    image.read(resolved + '/package.json')
                    found = resolved
                    break
                except FileNotFoundError:
                    pass
            if found is None:
                if name in optional:
                    continue
                raise ValueError('Missing required dependency: ' + name)
            nearest = next((installed[p] for p in module_locations(target, name) if p in installed), None)
            if nearest == found:
                continue
            location = target + '/node_modules/' + name
            if location in installed:
                raise ValueError('Conflicting dependency destination')
            installed[location] = found
            queue.append((found, location))
        if len(installed) > 2000 or len(output) > 50000:
            raise ValueError('Dependency graph exceeds bundle limits')
    return installed
