#!/usr/bin/env sh
set -eu

script_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)

if ! command -v python3 >/dev/null 2>&1; then
    printf '%s\n' 'ERROR: Python 3.12+ is required. Install python3 and python3-venv.' >&2
    exit 1
fi

exec python3 -B "$script_dir/../prepare_environment.py" --run "$script_dir/reset_password.py"
