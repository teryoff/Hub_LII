"""Build a verified linux/x86_64 ZIP from official image artifacts.

Images are read as archives, never started. End users need neither Docker nor npm.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
import stat
import zipfile

from bundle_oci import Entry, load_image
from bundle_layout import export_tree, export_node_app
from bundle_elf import verify as verify_elf

IDENTITY = 'linux-x64-z2m-2_14_1-mosquitto-2_0_22'
IMAGES = {
    'zigbee': ('ghcr.io', 'koenkk/zigbee2mqtt', 'sha256:5be1023be48fbe3385812dbe31658fa34866d15706d7befac2390fe66f7f6814'),
    'broker': ('registry-1.docker.io', 'library/eclipse-mosquitto', 'sha256:cba7cd79d4e48b2e668b599c100bc5bb612a2c85aada76ab5a27987ecc81e3d7'),
}


def build(cache, output, *, current_release=None, zigbee_version='2.14.1', broker_version='2.0.22'):
    versions = {'zigbee': zigbee_version, 'broker': broker_version}
    if any(not re.fullmatch(r'[0-9]{1,5}\.[0-9]{1,5}\.[0-9]{1,5}', version) for version in versions.values()):
        raise ValueError('Expected exact stable component versions')
    identity = 'linux-x64-z2m-' + zigbee_version.replace('.', '_') + '-mosquitto-' + broker_version.replace('.', '_')
    output = Path(output).resolve()
    if output.exists() or output.with_suffix('.json').exists():
        raise ValueError('Bundle output already exists')
    content = {}
    sources = {}
    for component, (registry, repository, pinned) in IMAGES.items():
        version = versions[component]
        tags = () if not current_release else ((version,) if component == 'zigbee' else (version + '-alpine', version))
        image, digest = load_image(registry, repository, pinned, cache, tags=tags)
        sources[component] = dict(registry=registry, repository=repository, digest=digest)
        for path in ('lib', 'usr/lib'):
            export_tree(image, path, component + '/' + path, content, skip=('apk',))
        content[component + '/installed-packages.txt'] = Entry('file', image.read('lib/apk/db/installed'))
        try:
            export_tree(image, 'usr/share/licenses', component + '/licenses', content)
        except FileNotFoundError:
            pass
        if component == 'zigbee':
            if json.loads(image.read('app/package.json')).get('version') != zigbee_version:
                raise ValueError('Zigbee2MQTT image version does not match the release')
            export_tree(image, 'usr/share/icu', 'zigbee/usr/share/icu', content)
            export_tree(image, 'usr/bin/node', 'zigbee/usr/bin/node', content)
            export_node_app(image, 'app', 'zigbee/app', content)
            # Keep upstream files intact. Prevent index.js from seeing a surrounding
            # Hub git repository and attempting an unnecessary pnpm rebuild.
            content['zigbee/home-entry.cjs'] = Entry('file', (
                "'use strict';\n"
                "process.env.PATH = require('node:path').join(__dirname, 'usr/bin');\n"
                "delete process.env.Z2M_WATCHDOG;\n"
                "require('./app/index.js').start().catch(() => {\n"
                "  console.error('HomeLAN: Zigbee2MQTT startup failed; check data/zigbee/log');\n"
                "  process.exit(1);\n"
                "});\n").encode())
        else:
            export_tree(image, 'usr/sbin/mosquitto', 'broker/usr/sbin/mosquitto', content)
            export_tree(image, 'usr/bin/mosquitto_passwd', 'broker/usr/bin/mosquitto_passwd', content)
    provenance = {'format': 1, 'architecture': 'x86_64', 'zigbee2mqtt': zigbee_version,
                  'mosquitto': broker_version, 'images': sources}
    content['provenance.json'] = Entry('file', (json.dumps(provenance, indent=2) + '\n').encode())
    content['LICENSES.txt'] = Entry('file', (
        'Third-party runtime files are unmodified copies from pinned official images.\n'
        'Node modules are relocated to equivalent ordinary node_modules directories.\n'
        'Individual LICENSE/COPYING/NOTICE files remain with their packages.\n'
        'Exact Alpine package versions: broker/installed-packages.txt, zigbee/installed-packages.txt.\n'
        'Image identities: provenance.json. Sources and licenses:\n'
        f'https://github.com/Koenkk/zigbee2mqtt/tree/{zigbee_version} (GPL-3.0)\n'
        f'https://github.com/eclipse-mosquitto/mosquitto/tree/v{broker_version} (EPL-2.0 OR BSD-3-Clause)\n'
        'https://github.com/nodejs/node (Node.js licenses)\n'
        'https://gitlab.alpinelinux.org/alpine/aports (Alpine package sources/patches/licenses)\n'
        'https://musl.libc.org (MIT)\n').encode())
    components = {}
    for name, program, arguments in (
        ('broker', 'usr/sbin/mosquitto', ['-c', '{data}/broker/mosquitto.conf']),
        ('zigbee', 'usr/bin/node', ['{package}/zigbee/home-entry.cjs']),
    ):
        components[name] = dict(executable=name + '/lib/ld-musl-x86_64.so.1', arguments=[
            '--library-path', '{package}/' + name + '/lib:{package}/' + name + '/usr/lib',
            '{package}/' + name + '/' + program, *arguments])
    if len(content) > 50000 or sum(len(e.data) for e in content.values()) > 2 * 1024**3:
        raise ValueError('Bundle exceeds updater limits')
    print(f'Native dependencies verified: {verify_elf(content)} ELF files', flush=True)
    manifest = dict(schema=1, id=identity, platform='linux', architecture='x86_64', stable=True,
                    compatible_from=[current_release or IDENTITY], components=components,
                    files={name: hashlib.sha256(e.data).hexdigest() for name, e in content.items()})
    content['manifest.json'] = Entry('file', (json.dumps(manifest, indent=2) + '\n').encode())
    output.parent.mkdir(parents=True, exist_ok=True)
    names = set()
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for name in sorted(content):
            # Validate archive names without thousands of Windows disk probes.
            if name.startswith('/') or '\\' in name or ':' in name or any(
                part in {'', '.', '..'} or part.endswith(('.', ' ')) or
                re.fullmatch(r'(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', part, re.I)
                for part in name.split('/')
            ):
                raise ValueError('Unsafe archive path')
            if name.casefold() in names:
                raise ValueError('Case-colliding bundle paths')
            names.add(name.casefold())
            entry = content[name]
            info = zipfile.ZipInfo(name, date_time=(2026, 9, 27, 0, 0, 0))
            info.create_system = 3
            data_file = name.startswith('zigbee/usr/share/icu/') and name.endswith('.dat')
            info.external_attr = (stat.S_IFREG | (0o755 if entry.mode & 0o111 and not data_file else 0o644)) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, entry.data)
    if output.stat().st_size > 512 * 1024**2:
        raise ValueError('Bundle ZIP exceeds updater limit')
    with output.open('rb') as stream:
        sha = hashlib.file_digest(stream, 'sha256').hexdigest()
    for name, entry in content.items():
        prefix = 'zigbee/usr/share/icu/'
        if name.startswith(prefix) and name.endswith('.dat'):
            target = output.parent / Path(name).name
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and target.read_bytes() != entry.data:
                raise ValueError('Existing ICU fallback differs from the pinned image')
            target.write_bytes(entry.data)
    with output.with_suffix('.json').open('x', encoding='utf-8') as descriptor:
        json.dump(dict(id=identity, file=output.name, sha256=sha, platform='linux',
                       architecture='x86_64', files=len(content), sources=provenance), descriptor)
    print(f'Prepared {len(content)} files; {output.stat().st_size // 1024**2} MiB; SHA-256 {sha}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--current-release')
    parser.add_argument('--zigbee-version', default='2.14.1')
    parser.add_argument('--broker-version', default='2.0.22')
    args = parser.parse_args()
    build(args.cache, args.output, current_release=args.current_release,
          zigbee_version=args.zigbee_version, broker_version=args.broker_version)
