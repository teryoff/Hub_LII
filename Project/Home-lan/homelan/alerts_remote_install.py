"""Фиксированный установщик выполняется на явно выбранном VPS отдельно от HomeLAN."""
import grp
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import shutil
import subprocess
import sys
import tarfile
from uuid import uuid4

FIREWALL_APPLY = '''import pathlib,subprocess
path=pathlib.Path('/etc/homelan-alerts/firewall.nft')
existing=subprocess.run(['nft','list','table','inet','homelan_alerts'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
text=('delete table inet homelan_alerts\\n' if existing else '')+path.read_text()
subprocess.run(['nft','-c','-f','-'],input=text,text=True,check=True)
subprocess.run(['nft','-f','-'],input=text,text=True,check=True)
'''

def run(*args):subprocess.run(args,check=True,timeout=240,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def firewall_text(template,uid,port,resolvers):
    import ipaddress
    addresses=[str(ipaddress.ip_address(v)) for v in resolvers]
    text=template.replace('8443',str(port)).replace('meta skuid "homelan-alerts"','meta skuid '+str(uid))
    for version in (4,6):
        values=[v for v in addresses if ipaddress.ip_address(v).version==version]
        pattern=r'set dns4\s*\{[^}]*\}\s*\}' if version==4 else r'set dns6\s*\{[^}]*\}'
        replacement='set dns'+str(version)+' { type ipv'+str(version)+'_addr; '+('elements = { '+', '.join(values)+' }; ' if values else '')+'}'
        text,count=re.subn(pattern,replacement,text,count=1)
        if count!=1:raise RuntimeError('Unrecognized firewall template')
    return text

def main():
    if os.geteuid()!=0:raise RuntimeError('Root required')
    if sys.version_info<(3,11):raise RuntimeError('Python 3.11 or newer required')
    if Path('/var/lib/homelan-alerts-removal.json').exists():raise RuntimeError('Finish the interrupted HomeLAN Alerts removal first')
    stage=Path(sys.argv[1])
    if not re.fullmatch(r'/tmp/homelan-alerts-[a-f0-9]{32}',str(stage)) or stage.is_symlink():raise RuntimeError('Invalid staging')
    os.umask(0o077)
    settings=json.loads((stage/'identity.json').read_text())
    (stage/'identity.json').unlink()
    port=settings['port']
    if type(port) is not int or not 1<=port<=65535:raise RuntimeError('Invalid port')
    listen=settings['listen']
    if listen not in ('0.0.0.0','::'):raise RuntimeError('Invalid listen address')
    root=Path('/opt/homelan-alerts');next_root=Path('/opt/homelan-alerts.next');previous=Path('/opt/homelan-alerts.backup-'+uuid4().hex)
    for path in (root,next_root,previous,Path('/etc/homelan-alerts')):
        if path.is_symlink():raise RuntimeError('Symlink target refused')
    if next_root.exists() or previous.exists():raise RuntimeError('Previous update needs review')
    if root.exists() and not (root/'alerts_server.py').is_file():raise RuntimeError('Unrecognized installation')
    next_root.mkdir(mode=0o755)
    next_root.chmod(0o755)
    changed=False
    old_unit=Path('/etc/systemd/system/homelan-alerts.service')
    old_unit_bytes=old_unit.read_bytes() if old_unit.exists() else None
    old_env=Path('/etc/homelan-alerts/listen.env')
    old_env_bytes=old_env.read_bytes() if old_env.exists() else None
    try:
        with tarfile.open(stage/'package.tar.gz','r:gz') as archive:
            members=archive.getmembers()
            if len(members)>100 or sum(m.size for m in members)>8*1024*1024:raise RuntimeError('Archive too large')
            manifest=json.load(archive.extractfile('homelan-alerts/MANIFEST.json'))
            seen=set()
            for member in members:
                relative=Path(member.name)
                if not member.isfile() or relative.is_absolute() or '..' in relative.parts or relative.parts[0]!='homelan-alerts':raise RuntimeError('Unsafe archive')
                relative=Path(*relative.parts[1:])
                if not relative.parts or str(relative) in seen:raise RuntimeError('Duplicate path')
                seen.add(relative.as_posix())
                data=archive.extractfile(member).read()
                if relative.as_posix()!='MANIFEST.json' and hashlib.sha256(data).hexdigest()!=manifest[relative.as_posix()]:raise RuntimeError('Hash mismatch')
                target=next_root/relative;target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(data);target.chmod(0o644)
            if seen!=set(manifest)|{'MANIFEST.json'}:raise RuntimeError('Manifest mismatch')
        if not shutil.which('apt-get'):raise RuntimeError('Supported: Debian/Ubuntu with apt')
        run('apt-get','update','-qq')
        run('apt-get','install','-y','-qq','python3-venv','nftables','ca-certificates')
        try:pwd.getpwnam('homelan-alerts')
        except KeyError:run('useradd','--system','--user-group','--no-create-home','--shell','/usr/sbin/nologin','homelan-alerts')
        user=pwd.getpwnam('homelan-alerts');group=grp.getgrnam('homelan-alerts')
        if user.pw_uid==0 or group.gr_gid==0 or user.pw_shell not in ('/usr/sbin/nologin','/sbin/nologin'):raise RuntimeError('Unsafe existing user')
        config=Path('/etc/homelan-alerts');config.mkdir(mode=0o750,exist_ok=True);config.chmod(0o750);os.chown(config,0,group.gr_gid)
        for name,key in (('ca.crt','ca'),('server.crt','server_cert'),('server.key','server_key'),('access.json','access')):
            path=config/name
            if path.is_symlink():raise RuntimeError('Symlink credential refused')
            content=json.dumps(settings[key]) if key=='access' else settings[key]
            if path.exists() and path.read_text()!=content:raise RuntimeError('Existing identity differs; refusing replacement')
            path.write_text(content);path.chmod(0o640);os.chown(path,0,group.gr_gid)
        run('python3','-m','venv',str(next_root/'.venv'))
        run(str(next_root/'.venv/bin/python'),'-m','pip','install','--disable-pip-version-check','--require-hashes','-r',str(next_root/'requirements.lock'))
        run(str(next_root/'.venv/bin/python'),'-B',str(next_root/'alerts_server.py'),'--check',
            '--cert',str(config/'server.crt'),'--key',str(config/'server.key'),'--client-ca',str(config/'ca.crt'),
            '--access',str(config/'access.json'),'--database','/var/lib/homelan-alerts/alerts.sqlite3')
        if root.exists():run('systemctl','stop','homelan-alerts.service');root.rename(previous)
        next_root.rename(root);changed=True
        (config/'listen.env').write_text('ALERTS_LISTEN='+listen+'\n')
        (config/'listen.env').chmod(0o640);os.chown(config/'listen.env',0,group.gr_gid)
        service=(root/'homelan-alerts.service').read_text().replace('--port 8443','--port '+str(port))
        service=service.replace('[Unit]','[Unit]\nRequires=homelan-alerts-firewall.service\nAfter=homelan-alerts-firewall.service',1)
        unit=Path('/etc/systemd/system/homelan-alerts.service');unit.write_text(service);unit.chmod(0o644)
        journal=Path('/etc/systemd/journald@homelan-alerts.conf.d');journal.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(root/'journald-limits.conf',journal/'limits.conf')
        for path in root.rglob('*'):
            if path.is_symlink():continue
            path.chmod(0o755 if path.is_dir() or path.stat().st_mode&0o100 else 0o644)
        # В shebang нового venv прописаны абсолютные пути, поэтому запускаем его через собственный Python.
        # Не используем частные адреса DNS по умолчанию, пока не задан фактический сервер разрешения имён.
        import ipaddress
        resolvers=[]
        for line in Path('/etc/resolv.conf').read_text().splitlines():
            parts=line.split()
            if len(parts)>=2 and parts[0]=='nameserver':resolvers.append(str(ipaddress.ip_address(parts[1].split('%')[0])))
        firewall=firewall_text((root/'vps-firewall.nft').read_text(),user.pw_uid,port,resolvers)
        # Добавляем только таблицу этого сервиса. Действующие правила SSH и VPN сохраняются.
        fwpath=config/'firewall.nft';fwpath.write_text(firewall)
        helper=config/'apply-firewall.py';helper.write_text(FIREWALL_APPLY);helper.chmod(0o644)
        persist=Path('/etc/systemd/system/homelan-alerts-firewall.service')
        persist.write_text('[Unit]\nDescription=HomeLAN Alerts firewall\nBefore=homelan-alerts.service\nAfter=nftables.service\n[Service]\nType=oneshot\nRemainAfterExit=yes\nExecStart=/usr/bin/python3 /etc/homelan-alerts/apply-firewall.py\n[Install]\nWantedBy=multi-user.target\n')
        persist.chmod(0o644)
        if shutil.which('ufw'):
            status=subprocess.run(['ufw','status'],capture_output=True,text=True,timeout=10,env=os.environ|{'LC_ALL':'C'})
            if 'Status: active' in status.stdout:run('ufw','allow',str(port)+'/tcp','comment','HomeLAN Alerts')
        run('systemctl','daemon-reload');run('systemctl','enable','homelan-alerts-firewall.service')
        run('systemctl','restart','homelan-alerts-firewall.service')
        run('systemctl','enable','--now','homelan-alerts.service');run('systemctl','is-active','--quiet','homelan-alerts.service')
    except BaseException:
        if changed:
            subprocess.run(['systemctl','stop','homelan-alerts.service'],check=False,timeout=30,
                           stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            root.rename(Path('/opt/homelan-alerts.failed-'+uuid4().hex))
            if previous.exists():
                previous.rename(root)
                if old_unit_bytes is not None:old_unit.write_bytes(old_unit_bytes)
                if old_env_bytes is not None:old_env.write_bytes(old_env_bytes)
                run('systemctl','daemon-reload');run('systemctl','restart','homelan-alerts.service')
        elif next_root.exists():next_root.rename(Path('/opt/homelan-alerts.failed-'+uuid4().hex))
        raise

if __name__=='__main__':main()
