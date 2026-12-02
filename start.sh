#!/usr/bin/env sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
venv_dir=${FURRY_FEMBOY_VENV:-"$project_dir/.venv"}
case "$venv_dir" in /*) ;; *) venv_dir="$project_dir/$venv_dir" ;; esac

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'ERROR: Python 3.12+ is required. Install python3 and python3-venv.' >&2
    exit 1
fi
managed_python=
if [ -f "$project_dir/.hub-update/state.sqlite3" ]; then
    managed_python=$(python3 -B "$project_dir/Offline/hub-update/boot.py")
fi
if [ -z "$managed_python" ]; then
    python3 -B "$project_dir/Offline/prepare_environment.py"
    managed_python="$venv_dir/bin/python"
fi

cd "$project_dir/Hub-lan"
exec "$managed_python" -B server.py
