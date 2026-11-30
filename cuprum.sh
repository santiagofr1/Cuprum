#!/usr/bin/env bash
set -euo pipefail
REPO="$(dirname "$(readlink -f "$0")")"
cd "$REPO"

if ! command -v kicad-cli >/dev/null 2>&1; then
  echo "Cuprum: no se encontro 'kicad-cli'. Instala KiCad 10 y volve a intentar." >&2
  exit 1
fi
if ! python3 -c 'import pcbnew' >/dev/null 2>&1; then
  echo "Cuprum: python3 del sistema no puede importar 'pcbnew'. Instala KiCad 10 con sus bindings de Python." >&2
  exit 1
fi

if [ ! -d .venv ]; then
  python3 -m venv --system-site-packages .venv
  rm -f .venv/.installed
fi
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  .venv/bin/pip install -q -r requirements.txt
  touch .venv/.installed
fi

exec .venv/bin/python -m cuprum "$@"
