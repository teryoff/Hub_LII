#!/usr/bin/env sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
venv_dir=${FURRY_FEMBOY_VENV:-"$project_dir/.venv"}

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' "ERROR: python3 is not installed" >&2
    exit 1
fi

python3 -B "$project_dir/Offline/prepare_environment.py"

printf '%s\n' "Installed into $venv_dir"
