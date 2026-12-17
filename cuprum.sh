#!/usr/bin/env bash
set -euo pipefail
REPO="$(dirname "$(readlink -f "$0")")"
CALLER="$PWD"            # relative project paths are relative to where the person is
cd "$REPO"

version="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' cuprum/__init__.py)"

# the image of this checkout: built when missing, or when its commit label differs, or always with a dirty tree (the layer cache makes it quick)
ensure_image() {
  local commit dirty have
  ensure_image
  recents="$HOME/.config/cuprum-docker"
  mkdir -p "$recents"
  tty=()
  [ -t 0 ] && [ -t 1 ] && tty=(-it)
  publish=()
  if [ "$run" = 0 ]; then
    for _ in $(seq 20); do
      if ! (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then break; fi
      port=$((port + 1))
    done
    publish=(-p "127.0.0.1:$port:$port")
    set -- "$@" --no-browser --port "$port"
    url="http://127.0.0.1:$port"
    if [ "$browser" = 1 ]; then
      (
        for _ in $(seq 100); do
          if curl -fs -o /dev/null "$url/api/state" 2>/dev/null; then
            if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url" >/dev/null 2>&1
            elif command -v open >/dev/null 2>&1; then open "$url" >/dev/null 2>&1; fi
            break
          fi
          sleep 0.3
        done
      ) &
    fi
  fi
  exec docker run --rm --init "${tty[@]+"${tty[@]}"}" --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --memory "${CUPRUM_MEMORY:-6g}" "${publish[@]+"${publish[@]}"}" -e CUPRUM_ROOTS="$mount" \
    -v "$mount:$mount" -v "$recents:/home/cuprum/.config/cuprum" cuprum:local "$@"
fi

if ! command -v kicad-cli >/dev/null 2>&1; then
  echo "Cuprum: 'kicad-cli' not found. Install KiCad 10 and try again." >&2
  exit 1
fi
if ! python3 -c 'import pcbnew' >/dev/null 2>&1; then
  echo "Cuprum: the system python3 cannot import 'pcbnew'. Install KiCad 10 with its Python bindings." >&2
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

cd "$CALLER"
PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" exec "$REPO/.venv/bin/python" -P -m cuprum "$@"
