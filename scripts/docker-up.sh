#!/usr/bin/env sh
set -eu

. "$(dirname "$0")/lib.sh"

cd_repo_root

run_compose up --build "$@"
