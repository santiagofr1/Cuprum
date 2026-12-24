#!/usr/bin/env bash
set -euo pipefail
REPO="$(dirname "$(readlink -f "$0")")"
CALLER="$PWD"            # relative project paths are relative to where the person is
cd "$REPO"

# ---- --docker: run in the image (KiCad 10 included); needs only docker ----
args=()
use_docker=0
for a in "$@"; do
  if [ "$a" = "--docker" ]; then use_docker=1; else args+=("$a"); fi
done
if [ "$use_docker" = 1 ]; then
  set -- "${args[@]+"${args[@]}"}"
  if [ "${1:-}" = plugin ]; then
    echo "Cuprum: the KiCad plugin runs Cuprum natively: ./cuprum.sh plugin install, without --docker" >&2
    exit 2
  fi
  command -v docker >/dev/null 2>&1 || { echo "Cuprum: docker not found." >&2; exit 1; }
  split=()
  for a in "$@"; do                                                  # --opt=value and -oFILE as two words
    case "$a" in
      --*=*) split+=("${a%%=*}" "${a#*=}") ;;
      -o?*) split+=(-o "${a#-o}") ;;
      *) split+=("$a") ;;
    esac
  done
  set -- "${split[@]+"${split[@]}"}"
  absolute() {                                                       # as seen from where the person is; it need not exist
    (cd "$CALLER"
     if [ -e "$1" ]; then readlink -f "$1"
     elif [ -d "$(dirname -- "$1")" ]; then echo "$(cd "$(dirname -- "$1")" && pwd -P)/$(basename -- "$1")"
     else case "$1" in /*) echo "$1" ;; *) echo "$PWD/$1" ;; esac
     fi)
  }
  project="" port=8765 run=0 browser=1 prev="" output="" written="" passed=() watch=0
  for a in "$@"; do [ "$a" != "--watch" ] || watch=1; done          # it writes -o after every save, so in the container
  cmd=""                                                             # the subcommand; none in the old forms
  case "${1:-}" in
    open) cmd="$1"; passed+=("$1"); shift ;;
    run|snapshot|report|export|resistance|list|validate|import-kipi|bug-report|trust|mcp) cmd="$1"; run=1; passed+=("$1"); shift ;;
  esac
  for a in "$@"; do
    case "$prev" in
      --port) port="$a"; prev=""; continue ;;                          # chosen again below, once a free one is known
      --only|--skip|--mode|--jobs|--format|--fail-on) passed+=("$a"); prev=""; continue ;;
      --import-kipi|--snapshot) passed+=("$(absolute "$a")"); prev=""; continue ;;    # inside the project's folder
      -o|--output)
        if [ "$cmd" = run ] && [ "$watch" = 0 ]; then output="$(absolute "$a")"            # written here, from what the container prints
        else written="$(absolute "$a")"; passed+=("$prev" "$written"); fi
        prev=""; continue ;;
    esac
    case "$a" in
      --import-kipi|--snapshot) run=1; prev="$a"; passed+=("$a") ;;
      -o|--output) prev="$a" ;;
      --port) prev="$a" ;;
      --only|--skip|--mode|--jobs|--format|--fail-on) prev="$a"; passed+=("$a") ;;
      --run|--list|--validate|--resistance) run=1; passed+=("$a") ;;      # headless: no port, no browser
      --no-browser) browser=0 ;;
      -*) passed+=("$a") ;;
      *) if [ -z "$project" ]; then
           project="$(cd "$CALLER" && readlink -f "$a")"
           [ -e "$project" ] || { echo "Cuprum: does not exist: $a" >&2; exit 1; }
           passed+=("$project")
         elif [ "$cmd" = import-kipi ]; then passed+=("$(absolute "$a")")
         else passed+=("$a"); fi ;;
    esac
  done
  case "$prev" in -o|--output) passed+=("$prev") ;; esac             # no file after it: Cuprum says so
  if [ -n "$output" ] && { [ ! -d "$(dirname "$output")" ] || [ -d "$output" ]; }; then
    echo "Cuprum: cannot write $output: not a file in an existing folder" >&2
    exit 2
  fi
  set -- "${passed[@]+"${passed[@]}"}"
  home_dir="$(readlink -f "$HOME")"
  shared="${CUPRUM_PROJECTS:-}"
  if [ -n "$shared" ]; then
    shared="$(readlink -f "$shared")"
    if [ "$shared" = "$home_dir" ] || [ "$shared" = "/" ]; then
      echo "Cuprum: CUPRUM_PROJECTS must not be your home folder or /; point it at the folder that holds your projects." >&2
      exit 1
    fi
  fi
  if [ -n "$shared" ] && { [ -z "$project" ] || [ "$project" = "$shared" ] || [[ "$project" == "$shared"/* ]]; }; then
    mount="$shared"
  elif [ -n "$project" ]; then
    folder="$project"
    [ -d "$folder" ] || folder="$(dirname "$folder")"
    mount="$(dirname "$folder")"
    if [ "$mount" = "$home_dir" ] || [ "$mount" = "/" ]; then mount="$folder"; fi
  else
    echo "Cuprum: give a project, or set CUPRUM_PROJECTS to the folder that holds your projects." >&2
    exit 1
  fi
  if [ "$cmd" = bug-report ] && [ -z "$written" ]; then           # where the person is, if the container sees it
    written="$(absolute "cuprum-bug-report-$(date +%Y%m%d-%H%M%S).zip")"
    [[ "$written" == "$mount"/* ]] || written="$mount/$(basename -- "$written")"
    set -- "$@" -o "$written"
  fi
  if [ -n "$written" ] && [[ "$written" != "$mount"/* ]]; then
    echo "Cuprum: with --docker, write inside $mount: the container sees nothing else" >&2
    exit 2
  fi
  commit="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
  dirty="$(git status --porcelain 2>/dev/null | head -c1 || true)"      # not a git checkout: nothing to compare
  have="$(docker image inspect cuprum:local --format '{{index .Config.Labels "cuprum.commit"}}' 2>/dev/null || true)"
  if [ -n "$dirty" ] || [ "$have" != "$commit" ]; then
    docker build -q --target runtime -t cuprum:local --build-arg CUPRUM_COMMIT="$commit" \
      --build-arg CUPRUM_VERSION="$(sed -n 's/^__version__ = "\(.*\)"$/\1/p' cuprum/__init__.py)" . >/dev/null
  fi
  recents="$HOME/.config/cuprum-docker"
  mkdir -p "$recents"
  tty=()
  [ -t 0 ] && [ -t 1 ] && [ -z "$output" ] && tty=(-it)              # a terminal would mix stderr into the document
  [ "$cmd" != mcp ] || tty=(-i)                                      # the protocol goes through stdin and stdout
  publish=()
  if [ "$run" = 0 ]; then
    for _ in $(seq 20); do
      if ! (exec 3<>"/dev/tcp/127.0.0.1/$port") 2>/dev/null; then break; fi
      port=$((port + 1))
    done
    publish=(-p "127.0.0.1:$port:$port")
    set -- "$@" --no-browser --port "$port"
    url="http://127.0.0.1:$port"
    # the token is made here so the browser can be opened with it; docker takes it from the environment, not the command line
    CUPRUM_TOKEN="${CUPRUM_TOKEN:-$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')}"
    export CUPRUM_TOKEN
    publish+=(-e CUPRUM_TOKEN)
    if [ "$browser" = 1 ]; then
      (
        for _ in $(seq 100); do
          if curl -fs -o /dev/null "$url/" 2>/dev/null; then
            if command -v xdg-open >/dev/null 2>&1; then xdg-open "$url/?token=$CUPRUM_TOKEN" >/dev/null 2>&1
            elif command -v open >/dev/null 2>&1; then open "$url/?token=$CUPRUM_TOKEN" >/dev/null 2>&1; fi
            break
          fi
          sleep 0.3
        done
      ) &
    fi
  fi
  docker_run=(docker run --rm --init "${tty[@]+"${tty[@]}"}" --user "$(id -u):$(id -g)" --cap-drop ALL --security-opt no-new-privileges \
    --memory "${CUPRUM_MEMORY:-6g}" "${publish[@]+"${publish[@]}"}" -e CUPRUM_ROOTS="$mount" \
    -e CUPRUM_DATA_DIR=/home/cuprum/.config/cuprum \
    -v "$mount:$mount" -v "$recents:/home/cuprum/.config/cuprum" cuprum:local "$@")
  [ -n "$output" ] || exec "${docker_run[@]}"
  document="$(mktemp)"
  trap 'rm -f "$document"' EXIT
  code=0
  "${docker_run[@]}" >"$document" || code=$?
  [ "$code" -gt 1 ] || cat "$document" >"$output"                      # 1: there are findings; the document is whole
  exit "$code"
fi

if ! command -v kicad-cli >/dev/null 2>&1; then
  echo "Cuprum: 'kicad-cli' not found, so only .cuprum snapshots can be opened. Install KiCad 10 to open projects." >&2
fi
if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  echo "Cuprum: needs python3, version 3.11 or newer." >&2
  exit 1
fi

# an environment of 0.1.0 also saw the packages of the system: made again on its own
if [ ! -d .venv ] || grep -qi '^include-system-site-packages *= *true' .venv/pyvenv.cfg; then
  python3 -m venv --clear .venv
fi
if [ ! -f .venv/.installed ] || [ requirements.txt -nt .venv/.installed ]; then
  .venv/bin/pip install -q -r requirements.txt >&2          # stdout is for what Cuprum prints
  touch .venv/.installed
fi

cd "$CALLER"
PYTHONPATH="$REPO${PYTHONPATH:+:$PYTHONPATH}" exec "$REPO/.venv/bin/python" -P -m cuprum "$@"
