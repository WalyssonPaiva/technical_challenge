#!/usr/bin/env sh
set -eu

. "$(dirname "$0")/lib.sh"

cd_repo_root

echo "Running test suite inside the API container. External CRM calls are mocked in tests."
run_compose build api
run_compose run --rm --no-deps api python -m pytest "$@"
