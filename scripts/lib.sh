#!/usr/bin/env sh
set -eu

SCRIPT_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO_ROOT=$(CDPATH= cd -- "$SCRIPT_DIR/.." && pwd)

cd_repo_root() {
  cd "$REPO_ROOT"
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
