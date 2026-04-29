#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)

cd_repo_root() {
  cd "$REPO_ROOT"
}

has_python_module() {
  python_bin="$1"
  module_name="$2"
  "$python_bin" -c "import $module_name" >/dev/null 2>&1
}

resolve_python() {
  if [ -x "$REPO_ROOT/.venv/bin/python" ]; then
    printf '%s\n' "$REPO_ROOT/.venv/bin/python"
    return 0
  fi

  if [ -x "$REPO_ROOT/.venv/Scripts/python.exe" ]; then
    printf '%s\n' "$REPO_ROOT/.venv/Scripts/python.exe"
    return 0
  fi

  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi

  if command -v python >/dev/null 2>&1; then
    command -v python
    return 0
  fi

  echo "Python interpreter not found. Create .venv or install python/python3." >&2
  exit 1
}

resolve_python_for_module() {
  module_name="$1"

  if [ -x "$REPO_ROOT/.venv/bin/python" ] && has_python_module "$REPO_ROOT/.venv/bin/python" "$module_name"; then
    printf '%s\n' "$REPO_ROOT/.venv/bin/python"
    return 0
  fi

  if [ -x "$REPO_ROOT/.venv/Scripts/python.exe" ] && has_python_module "$REPO_ROOT/.venv/Scripts/python.exe" "$module_name"; then
    printf '%s\n' "$REPO_ROOT/.venv/Scripts/python.exe"
    return 0
  fi

  if command -v python3 >/dev/null 2>&1 && has_python_module python3 "$module_name"; then
    printf '%s\n' "python3"
    return 0
  fi

  if command -v python >/dev/null 2>&1 && has_python_module python "$module_name"; then
    printf '%s\n' "python"
    return 0
  fi

  echo "No Python interpreter with module '$module_name' was found." >&2
  exit 1
}

run_pytest() {
  if [ -n "${PYTHONPATH:-}" ]; then
    export PYTHONPATH="$REPO_ROOT:$PYTHONPATH"
  else
    export PYTHONPATH="$REPO_ROOT"
  fi

  if [ -x "$REPO_ROOT/.venv/bin/pytest" ]; then
    exec "$REPO_ROOT/.venv/bin/pytest" "$@"
  fi

  if [ -x "$REPO_ROOT/.venv/Scripts/pytest.exe" ]; then
    exec "$REPO_ROOT/.venv/Scripts/pytest.exe" "$@"
  fi

  if command -v pytest >/dev/null 2>&1; then
    exec pytest "$@"
  fi

  python_bin=$(resolve_python_for_module pytest)
  exec "$python_bin" -m pytest "$@"
}

run_compose() {
  if command -v docker-compose >/dev/null 2>&1; then
    docker-compose "$@"
    return 0
  fi

  if command -v docker >/dev/null 2>&1; then
    docker compose "$@"
    return 0
  fi

  echo "Docker Compose not found. Install docker compose or docker-compose." >&2
  exit 1
}
