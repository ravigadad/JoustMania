#!/bin/bash
set -euo pipefail

if [[ "$UID" -ne 0 ]]; then
    exec sudo -n /bin/bash "$0" "$@"
fi
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"

exec ./venv/bin/python3 hotspot_fallback.py disable
