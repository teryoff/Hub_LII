"""Статическая проверка архива, ELF и зависимостей Node в Windows или Linux без исполнения."""
import hashlib
import json
from pathlib import Path
import posixpath
import stat
import sys
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'Common'))
from common_config import load_json
from bundle_oci import Entry
from bundle_elf import verify as verify_elf
from bundle_layout import module_locations
from bundle_identity import matches


def verify(directory):
    descriptor = load_json(directory / 'linux-x64.json')
    archive = directory / 'linux-x64.zip'
    if not matches(archive, descriptor):
        raise ValueError('Archive SHA-256 mismatch')
    content = {}
    seen = set()
    with zipfile.ZipFile(archive) as zipped:
        if len(zipped.infolist()) > 50000 or sum(i.file_size for i in zipped.infolist()) > 2 * 1024**3:
            raise ValueError('Archive exceeds updater limits')
        for info in zipped.infolist():
            name = info.filename
            if name.startswith('/') or '\\' in name or ':' in name or any(p in {'', '.', '..'} for p in name.split('/')):
                raise ValueError('Unsafe archive entry')
            mode = info.external_attr >> 16
            if not stat.S_ISREG(mode) or name.casefold() in seen:
                raise ValueError('Not an ordinary unique file')
            seen.add(name.casefold())
            content[name] = Entry('file', zipped.read(info), mode=mode)
    manifest = json.loads(content['manifest.json'].data)
    actual = {p: hashlib.sha256(e.data).hexdigest() for p, e in content.items() if p != 'manifest.json'}
    if actual != manifest['files'] or manifest['id'] != descriptor['id'] or manifest.get('architecture') != 'x86_64':
        raise ValueError('Manifest/files mismatch')
    native_count = verify_elf(content)
    icu = [name for name, entry in content.items()
           if name.startswith('zigbee/usr/share/icu/') and name.endswith('.dat') and entry.data]
    if len(icu) != 1:
        raise ValueError('Missing or ambiguous portable ICU data')
    fallback = directory / Path(icu[0]).name
    if fallback.read_bytes() != content[icu[0]].data:
        raise ValueError('Portable ICU fallback does not match the bundle')
    for name, command in manifest['components'].items():
        if not content[command['executable']].mode & 0o111:
            raise ValueError('Loader lacks execute bit')
    count = 0
    for path, entry in content.items():
        if not path.endswith('/package.json'):
            continue
        # Файлы package.json из тестов и примеров не считаются установленными модулями Node.
        folder = posixpath.dirname(path)
        suffix = folder.split('/node_modules/')[-1]
        module = folder == 'zigbee/app' or '/node_modules/' in folder and (
            '/' not in suffix or suffix.startswith('@') and suffix.count('/') == 1)
        if not module:
            continue
        metadata = json.loads(entry.data)
        optional = metadata.get('optionalDependencies', {})
        for dep in metadata.get('dependencies', {}):
            if dep not in optional and not any(location + '/package.json' in content for location in module_locations(folder, dep)):
                raise ValueError('Missing Node module: ' + folder + ' -> ' + dep)
        count += 1
    for path in ('zigbee/app/dist/.hash', 'zigbee/app/dist/controller.js', 'zigbee/home-entry.cjs'):
        if not content[path].data:
            raise ValueError('Missing built Zigbee2MQTT entry')
    print(f'BUNDLE OK: {len(content)} files, {native_count} ELF objects, {count} Node packages; no binaries executed')


if __name__ == '__main__':
    verify(Path(__file__).resolve().parents[1] / 'components')
