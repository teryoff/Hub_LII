"""Необязательная установка SMART InfoLAN от root для чтения данных. Офлайн на Ubuntu 24.04 x86-64."""
import hashlib
import os
from pathlib import Path
import platform
import pwd
import re
import stat
import subprocess
import sys
import tempfile


def service_unit(uid, gid):
    return f'''[Unit]
Description=HUB_LII read-only SMART helper
After=local-fs.target

[Service]
Type=simple
User=root
Group={gid}
RuntimeDirectory=hub-lii-smart
RuntimeDirectoryMode=0750
UMask=0007
ExecStart=/usr/bin/python3 -I /usr/local/libexec/hub-lii-smart-reader --serve {uid}
Restart=on-failure
RestartSec=5
TimeoutStopSec=5
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=no
ProtectSystem=strict
ProtectHome=yes
CapabilityBoundingSet=CAP_SYS_RAWIO CAP_DAC_OVERRIDE
RestrictAddressFamilies=AF_UNIX

[Install]
WantedBy=multi-user.target
'''


def start_rule(user):
    # Разрешён только запуск указанной службы root с фиксированными параметрами.
    return '''polkit.addRule(function(action, subject) {
    if (action.id === "org.freedesktop.systemd1.manage-units" &&
        action.lookup("unit") === "hub-lii-smart.service" &&
        action.lookup("verb") === "start" && subject.user === "'''+user+'''") {
        return polkit.Result.YES;
    }
});
'''


def safe_directory(path):
    if not path.exists(): path.mkdir(mode=0o755)
    for part in [path, *path.parents]:
        info = part.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise RuntimeError('Небезопасная системная папка: '+str(part))


def install_file(target, data, mode):
    safe_directory(target.parent)
    descriptor, name = tempfile.mkstemp(prefix='.hub-smart-',dir=target.parent)
    try:
        with os.fdopen(descriptor,'wb') as stream:
            stream.write(data); stream.flush(); os.fsync(stream.fileno())
        os.chown(name,0,0); os.chmod(name,mode); os.replace(name,target)
    finally:
        if os.path.exists(name): os.unlink(name)


def install(user):
    if os.geteuid() != 0: raise RuntimeError('Запустите через sudo')
    if platform.system() != 'Linux' or platform.machine() not in ('x86_64','amd64'):
        raise RuntimeError('Офлайн SMART-пакет рассчитан на Ubuntu x86-64')
    if not re.fullmatch(r'[a-z_][a-z0-9_-]{0,31}',user):
        raise RuntimeError('Укажите обычного пользователя hub.service')
    identity = pwd.getpwnam(user)
    if identity.pw_uid == 0: raise RuntimeError('Укажите обычного пользователя hub.service')
    installer_dir = Path(__file__).resolve().parent
    root = installer_dir.parents[1]
    package = installer_dir / 'smartmontools_7.4-2build1_amd64.deb'
    checksum = package.with_name(package.name + '.sha256')
    try:
        expected = checksum.read_text(encoding='ascii').split()
    except (OSError, UnicodeError) as error:
        raise RuntimeError('Не удалось прочитать SHA-256 офлайн SMART-пакета') from error
    if expected != [hashlib.sha256(package.read_bytes()).hexdigest(), package.name]:
        raise RuntimeError('Нарушена целостность офлайн SMART-пакета')
    safe_directory(Path('/usr/local/libexec'))
    destination = Path('/usr/local/libexec/hub-lii-smart')
    safe_directory(destination)
    # Только распаковка. Скрипты установки dpkg и служба smartd не запускаются.
    with tempfile.TemporaryDirectory(prefix='hub-smart-install-') as tmp:
        subprocess.run(['/usr/bin/dpkg-deb','--extract',str(package),tmp],check=True,timeout=30)
        extracted = Path(tmp)
        for source, name in [('usr/sbin/smartctl','smartctl'),('usr/share/smartmontools/drivedb.h','drivedb.h')]:
            file = extracted/source
            if not file.is_file() or file.is_symlink(): raise RuntimeError('Нет файла в SMART-пакете: '+source)
            install_file(destination/name,file.read_bytes(),0o755 if name=='smartctl' else 0o644)
        license_file = extracted/'usr/share/doc/smartmontools/copyright'
        install_file(destination/'copyright',license_file.read_bytes(),0o644)
    subprocess.run([str(destination/'smartctl'),'--version'],check=True,timeout=5,stdout=subprocess.DEVNULL)
    helper = Path('/usr/local/libexec/hub-lii-smart-reader')
    install_file(helper,(root/'Project/Info-lan/smart_reader.py').read_bytes(),0o755)
    sudoers = Path('/etc/sudoers.d/hub-lii-smart')
    old_rule = (f'{user} ALL=(root) NOPASSWD: {helper} ""\n').encode()
    if sudoers.is_file() and not sudoers.is_symlink() and sudoers.read_bytes()==old_rule:
        sudoers.unlink()
    install_file(Path('/etc/systemd/system/hub-lii-smart.service'),
                 service_unit(identity.pw_uid,identity.pw_gid).encode(),0o644)
    safe_directory(Path('/etc/polkit-1'))
    safe_directory(Path('/etc/polkit-1/rules.d'))
    install_file(Path('/etc/polkit-1/rules.d/49-hub-lii-smart.rules'),start_rule(user).encode(),0o644)
    subprocess.run(['/usr/bin/systemctl','daemon-reload'],check=True,timeout=15)
    active=subprocess.run(['/usr/bin/systemctl','is-active','--quiet','hub-lii-smart.service'],check=False,timeout=5)
    if active.returncode==0:
        subprocess.run(['/usr/bin/systemctl','restart','hub-lii-smart.service'],check=True,timeout=15)
    print('InfoLAN: SMART-служба установлена; автозапуск ОС не изменён.')
    print('Запуск: sudo systemctl start hub-lii-smart.service')
    print('Автозапуск ОС: sudo systemctl enable --now hub-lii-smart.service')


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2: raise RuntimeError('Использование: sudo sh Offline/infolan/install_infolan_smart.sh hub')
        install(sys.argv[1])
    except Exception as error:
        print('InfoLAN SMART: '+str(error),file=sys.stderr);sys.exit(1)
