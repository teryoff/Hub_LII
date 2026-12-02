#!/bin/sh
# Первый запуск выполняет администратор Linux у уже настроенного hub.service.
set -eu

if [ "$(id -u)" -ne 0 ]; then
    printf '%s\n' 'Запустите установщик системного процесса через sudo.' >&2
    exit 1
fi
root=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd -P)
case "$root" in
    *[!A-Za-z0-9_./\ -]*) printf '%s\n' 'Для systemd нужен путь проекта без специальных символов.' >&2; exit 1 ;;
esac
hub_user=$(/usr/bin/systemctl show -p User --value hub.service)
case "$hub_user" in
    ''|*[!A-Za-z0-9_-]*) printf '%s\n' 'Укажите обычного пользователя в User= службы hub.service.' >&2; exit 1 ;;
esac
if [ "$(id -u "$hub_user")" -eq 0 ]; then
    printf '%s\n' 'hub.service должен работать без root.' >&2
    exit 1
fi
if [ "$(/usr/bin/systemctl show -p LoadState --value hub.service)" != loaded ]; then
    printf '%s\n' 'Сначала настройте hub.service.' >&2
    exit 1
fi
test -x /usr/bin/sudo
test -x /usr/sbin/visudo
command -v git >/dev/null
test -f "$root/xyz"
/usr/bin/sudo -u "$hub_user" -- test -w "$root"
umask 077
work=$(mktemp -d)
trap 'rm -f -- "$work/sudoers" "$work/hub-lii-update.service"; rmdir -- "$work"' EXIT
cat > "$work/sudoers" <<EOF
$hub_user ALL=(root) NOPASSWD: /usr/bin/systemctl stop hub.service, /usr/bin/systemctl start hub.service
EOF
/usr/sbin/visudo -cf "$work/sudoers"
cat > "$work/hub-lii-update.service" <<EOF
[Unit]
Description=HUB LII update worker
After=network.target
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=simple
User=$hub_user
WorkingDirectory=$root
ExecStart=/usr/bin/python3 -B "$root/Offline/hub-update/worker.py"
Restart=on-failure
RestartSec=3
UMask=0077
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths="$root" -/run/sudo
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6 AF_NETLINK
MemoryMax=1G
TasksMax=48
LimitFSIZE=1G

[Install]
WantedBy=multi-user.target
EOF
/usr/bin/install -m 0440 "$work/sudoers" /etc/sudoers.d/hub-lii-update
/usr/bin/install -m 0644 "$work/hub-lii-update.service" /etc/systemd/system/hub-lii-update.service
/usr/bin/systemctl daemon-reload
/usr/bin/systemctl enable --now hub-lii-update.service
