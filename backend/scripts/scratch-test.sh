#!/usr/bin/env bash
# Run pytest against a throwaway Postgres database, never the dev one.
# Usage (from anywhere): bash backend/scripts/scratch-test.sh [--no-db] [pytest args]
#                        bash backend/scripts/scratch-test.sh --shards N [pytest options]
#                        bash backend/scripts/scratch-test.sh --migrations
# Test paths may be relative to backend/ (tests/...) or to the repo root (backend/tests/...).
# --no-db skips creating and migrating the database, for tests that never touch one
# (tests/test_move_to_shared.py). DATABASE_URL still names a scratch database, so conftest
# keeps refusing the dev one, but that database does not exist.
# --shards N runs the whole suite as N parallel pytest processes, each on its own database.
# It prints where their logs are, then each shard's result as it finishes.
# --migrations runs no tests: it takes the migration chain up, down to base and up again,
# then runs `alembic check`, as CI's migrations job does.
# A whole-suite run waits for any other one, backend or frontend, and for a local prerender:
# together they can use up the memory of a small machine. frontend/src/test/heavyRunLock.ts
# takes the same lock.
set -euo pipefail

cd "$(dirname "$0")/.."

MAX_SHARDS=5  # each pytest process holds a few hundred MB
HEAVY_RUN_LOCK="${TMPDIR:-/tmp}/event-radar-heavy-run.lock"

# Hold the lock until this script exits. The caller closes fd 9 for its children.
take_heavy_run_lock() {
  command -v flock >/dev/null || return 0
  exec 9>>"$HEAVY_RUN_LOCK"
  flock -n 9 && return
  echo "Waiting for another full test run or prerender to finish ($HEAVY_RUN_LOCK)" >&2
  flock 9
}

names_a_test() {
  local arg
  for arg in "$@"; do
    case "$arg" in tests/* | backend/tests/* | *.py | *.py::*) return 0 ;; esac
  done
  return 1
}

# Deal the test files out largest first, each to the shard with the fewest bytes so far.
run_shards() {
  local n="$1" logs failed=0 i pid status files
  local -A shard_of=()
  shift
  logs="$(mktemp -d)"
  find tests -name 'test_*.py' -exec wc -c {} + | awk '$2 != "total"' | sort -k1,1nr -k2 \
    | awk -v n="$n" -v dir="$logs" '{
        best = 1
        for (i = 2; i <= n; i++) if (load[i] < load[best]) best = i
        load[best] += $1
        print $2 > (dir "/" best ".files")
      }'
  for ((i = 1; i <= n; i++)); do
    mapfile -t files <"$logs/$i.files"
    bash scripts/scratch-test.sh "${files[@]}" "$@" >"$logs/$i.log" 2>&1 9>&- &
    shard_of[$!]=$i
  done
  echo "shards running, logs until they finish: $logs/<shard>.log"
  while ((${#shard_of[@]})); do
    status=0
    wait -n -p pid "${!shard_of[@]}" || status=$?
    i="${shard_of[$pid]}"
    unset "shard_of[$pid]"
    if ((status == 0)); then
      echo "shard $i/$n: $(tail -n 1 "$logs/$i.log")"
    else
      failed=1
      echo "shard $i/$n FAILED:"
      cat "$logs/$i.log"
    fi
  done
  rm -rf "$logs"
  return "$failed"
}

if [[ "${1:-}" == "--shards" ]]; then
  if ! [[ "${2:-}" =~ ^[0-9]+$ ]] || (($2 < 1 || $2 > MAX_SHARDS)); then
    echo "--shards takes a number from 1 to $MAX_SHARDS" >&2
    exit 2
  fi
  for arg in "${@:3}"; do
    case "$arg" in
      --cov*) echo "--shards can't measure coverage: the shards would overwrite one data file" >&2; exit 2 ;;
      tests/* | backend/tests/*) echo "--shards runs the whole suite; drop it to run $arg" >&2; exit 2 ;;
    esac
  done
  take_heavy_run_lock
  run_shards "${@:2}"
  exit
fi

NO_DB=false
MIGRATIONS=false
case "${1:-}" in
  --no-db) NO_DB=true; shift ;;
  --migrations)
    if (($# > 1)); then echo "--migrations takes no other arguments" >&2; exit 2; fi
    MIGRATIONS=true
    ;;
esac

[[ "$MIGRATIONS" == true ]] || names_a_test "$@" || take_heavy_run_lock

FULL_URL="${DATABASE_URL:-postgresql+asyncpg://eventradar:eventradar@localhost:5432/eventradar}"
BASE_URL="${FULL_URL%%\?*}"
QUERY=""
[[ "$FULL_URL" == *\?* ]] && QUERY="?${FULL_URL#*\?}"
SCRATCH_DB="eventradar_scratch_$$"
PG_URL="${BASE_URL/+asyncpg/}"
ADMIN_URL="${PG_URL%/*}/postgres${QUERY/ssl=/sslmode=}"

cleanup() { [[ "$NO_DB" == true ]] || psql "$ADMIN_URL" -qc "DROP DATABASE IF EXISTS ${SCRATCH_DB} WITH (FORCE)" || true; }
trap cleanup EXIT

[[ "$NO_DB" == true ]] || psql "$ADMIN_URL" -qc "CREATE DATABASE ${SCRATCH_DB}"

# The shell value beats backend/.env, so export both for alembic and pytest.
export DATABASE_URL="${BASE_URL%/*}/${SCRATCH_DB}${QUERY}"
export SECRET_KEY="${SECRET_KEY:-scratch-test-secret-not-for-production-32chars}"

# Migration chatter buries the pytest summary; show it only when the upgrade fails.
MIGRATE_LOG="$(mktemp)"
trap 'rm -f "$MIGRATE_LOG"; cleanup' EXIT
if [[ "$MIGRATIONS" == true ]]; then
  for step in "upgrade head" "downgrade base" "upgrade head" "check"; do
    # Unquoted: a step is a command and its argument.
    alembic $step >"$MIGRATE_LOG" 2>&1 || { cat "$MIGRATE_LOG"; echo "FAILED: alembic $step"; exit 1; }
    echo "ok: alembic $step"
  done
  exit
elif [[ "$NO_DB" != true ]]; then
  alembic upgrade head >"$MIGRATE_LOG" 2>&1 || { cat "$MIGRATE_LOG"; exit 1; }
fi
# Paths are relative to backend/; accept repo-root ones (backend/tests/...) too.
python -m pytest "${@#backend/}"
