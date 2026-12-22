#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

RUN_DIR="$ROOT_DIR/.run"
LOG_DIR="$RUN_DIR/logs"
PID_DIR="$RUN_DIR/pids"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv}"

API_HOST="${API_HOST:-127.0.0.1}"
API_PORT="${API_PORT:-8000}"
WEB_HOST="${WEB_HOST:-127.0.0.1}"
WEB_PORT="${WEB_PORT:-3000}"
API_URL="http://$API_HOST:$API_PORT"
WEB_URL="http://$WEB_HOST:$WEB_PORT"

mkdir -p "$LOG_DIR" "$PID_DIR"

log() { printf '[KubePilot] %s\n' "$*"; }
die() { printf '[KubePilot] ERROR: %s\n' "$*" >&2; exit 1; }

require_command() {
  command -v "$1" >/dev/null 2>&1 || die "Command '$1' is required but not installed."
}

load_env_files() {
  if [[ ! -f "$ROOT_DIR/.env" ]]; then
    [[ -f "$ROOT_DIR/.env.example" ]] || die ".env.example not found."
    cp "$ROOT_DIR/.env.example" "$ROOT_DIR/.env"
    log "Created .env from .env.example. Set KUBECONFIG_ENCRYPTION_KEY before adding a cluster."
  fi

  if [[ ! -f "$ROOT_DIR/web/.env.local" ]]; then
    [[ -f "$ROOT_DIR/web/.env.example" ]] || die "web/.env.example not found."
    cp "$ROOT_DIR/web/.env.example" "$ROOT_DIR/web/.env.local"
    log "Created web/.env.local from web/.env.example."
  fi
}

prepare_backend() {
  require_command python3

  if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    log "Creating Python virtual environment..."
    python3 -m venv "$VENV_DIR"
  fi

  if [[ ! -x "$VENV_DIR/bin/uvicorn" ]] || ! "$VENV_DIR/bin/python" -c 'import kubepilot' >/dev/null 2>&1; then
    log "Installing backend and development dependencies..."
    "$VENV_DIR/bin/python" -m pip install --upgrade pip
    "$VENV_DIR/bin/python" -m pip install -e "$ROOT_DIR[dev]"
  fi
}

prepare_frontend() {
  require_command node
  require_command npm

  if [[ ! -x "$ROOT_DIR/web/node_modules/.bin/next" ]]; then
    log "Installing frontend dependencies..."
    npm --prefix "$ROOT_DIR/web" install
  fi
}

pid_is_running() {
  local pid_file="$1"
  [[ -f "$pid_file" ]] || return 1
  local pid
  pid="$(<"$pid_file")"
  [[ "$pid" =~ ^[0-9]+$ ]] && kill -0 "$pid" 2>/dev/null
}

start_service() {
  local name="$1" log_file="$2"
  shift 2

  local pid_file="$PID_DIR/$name.pid"
  if pid_is_running "$pid_file"; then
    log "$name is already running (PID $(<"$pid_file"))."
    return 0
  fi
  rm -f "$pid_file"

  if command -v setsid >/dev/null 2>&1; then
    nohup setsid "$@" >"$log_file" 2>&1 </dev/null &
  else
    nohup "$@" >"$log_file" 2>&1 </dev/null &
  fi
  local pid=$!
  printf '%s\n' "$pid" > "$pid_file"
  log "Started $name (PID $pid); log: $log_file"
}

wait_for_url() {
  local name="$1" url="$2" pid_file="$3"
  local attempts=30
  for ((i=1; i<=attempts; i++)); do
    if curl --silent --fail --output /dev/null "$url"; then
      log "$name is ready: $url"
      return 0
    fi
    if ! pid_is_running "$pid_file"; then
      log "$name exited during startup. Check its log."
      return 1
    fi
    sleep 1
  done
  log "$name did not become ready within ${attempts}s; check its log."
  return 1
}

start_all() {
  require_command curl
  load_env_files
  prepare_backend
  prepare_frontend

  # Invoke Uvicorn through the active interpreter. The console-script shebang
  # can retain an absolute path when this checkout or virtualenv is moved.
  start_service api "$LOG_DIR/api.log" "$VENV_DIR/bin/python" -m uvicorn \
    kubepilot.main:app --app-dir "$ROOT_DIR/app" --host "$API_HOST" --port "$API_PORT" --reload

  start_service web "$LOG_DIR/web.log" npm --prefix "$ROOT_DIR/web" run dev -- \
    --hostname "$WEB_HOST" --port "$WEB_PORT"

  local failed=0
  wait_for_url "FastAPI" "$API_URL/health" "$PID_DIR/api.pid" || failed=1
  wait_for_url "Next.js" "$WEB_URL" "$PID_DIR/web.pid" || failed=1

  printf '\n'
  log "API:       $API_URL"
  log "API docs:  $API_URL/docs"
  log "Dashboard: $WEB_URL"
  log "Logs:      $LOG_DIR/"
  (( failed == 0 )) || die "One or more services failed to become ready. Inspect logs above."
}

stop_service() {
  local name="$1" pid_file="$PID_DIR/$1.pid"
  if ! pid_is_running "$pid_file"; then
    rm -f "$pid_file"
    log "$name is not running."
    return 0
  fi

  local pid
  pid="$(<"$pid_file")"
  log "Stopping $name (PID $pid)..."
  if command -v setsid >/dev/null 2>&1 && [[ "$(ps -o pgid= -p "$pid" 2>/dev/null | tr -d ' ')" == "$pid" ]]; then
    kill -- "-$pid" 2>/dev/null || true
  else
    kill "$pid" 2>/dev/null || true
  fi

  for _ in {1..10}; do
    kill -0 "$pid" 2>/dev/null || break
    sleep 1
  done
  kill -9 "$pid" 2>/dev/null || true
  rm -f "$pid_file"
}

stop_all() {
  stop_service web
  stop_service api
  log "Stop command completed."
}

show_status() {
  local name pid_file
  for name in api web; do
    pid_file="$PID_DIR/$name.pid"
    if pid_is_running "$pid_file"; then
      printf '%-8s RUNNING (PID %s)\n' "$name" "$(<"$pid_file")"
    else
      printf '%-8s STOPPED\n' "$name"
      rm -f "$pid_file"
    fi
  done
  printf 'API:       %s/health\n' "$API_URL"
  printf 'API docs:  %s/docs\n' "$API_URL"
  printf 'Dashboard: %s\n' "$WEB_URL"
}

show_logs() {
  local service="${1:-all}"
  case "$service" in
    api|web)
      touch "$LOG_DIR/$service.log"
      tail -n 100 -f "$LOG_DIR/$service.log"
      ;;
    all)
      touch "$LOG_DIR/api.log" "$LOG_DIR/web.log"
      tail -n 100 -f "$LOG_DIR/api.log" "$LOG_DIR/web.log"
      ;;
    *) die "Unknown log target '$service'. Use api, web, or all." ;;
  esac
}

usage() {
  cat <<'USAGE'
KubePilot AI local development runner

Usage:
  bash scripts/dev.sh start       Prepare dependencies and start API + web
  bash scripts/dev.sh stop        Stop both services
  bash scripts/dev.sh restart     Restart both services
  bash scripts/dev.sh status      Show process status and local URLs
  bash scripts/dev.sh logs [api|web|all]
  bash scripts/dev.sh help

Optional environment overrides:
  API_HOST=127.0.0.1 API_PORT=8000
  WEB_HOST=127.0.0.1 WEB_PORT=3000
  VENV_DIR=/path/to/venv

Environment files are created from examples only when missing; existing files
are never overwritten. Runtime logs and PID files are stored under .run/.
USAGE
}

command="${1:-help}"
case "$command" in
  start) start_all ;;
  stop) stop_all ;;
  restart) stop_all; start_all ;;
  status) show_status ;;
  logs) show_logs "${2:-all}" ;;
  help|-h|--help) usage ;;
  *) usage >&2; die "Unknown command '$command'." ;;
esac
