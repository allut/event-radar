#!/usr/bin/env bash
# The quick checks: the ones CI's lint job runs (except its website build) plus the
# guard tests, on the areas that changed. The owner-PII guard runs on any change. No
# database and no full test suite.
# --staged also scans for secrets. The backend and frontend checks run side by side, and
# both finish even when one fails.
# Usage: bash scripts/check.sh            # everything changed since HEAD
#        bash scripts/check.sh --staged   # what the commit stages (.githooks/pre-commit)
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

if [ "${1:-}" = --staged ]; then
  staged_only=true
  files=$(git diff --cached --name-only --diff-filter=ACMR)
else
  staged_only=false
  files=$(git diff --name-only --diff-filter=ACMR HEAD; git ls-files --others --exclude-standard)
fi

# Names the step that starts and, at the end, how long each one took.
timings=""
current=""
step() {
  if [ -n "$current" ]; then timings+="${timings:+, }$current $((SECONDS - started))s"; fi
  current="${1:-}"
  started=$SECONDS
  if [ -n "$current" ]; then echo "check: $current"; fi
}

# First, so a leaked key stops the commit before the slow checks. --redact keeps the
# value out of the terminal.
if $staged_only; then
  if command -v gitleaks >/dev/null; then
    step "secrets"
    gitleaks git --pre-commit --staged --redact --no-banner --log-level warn --verbose
  else
    echo "check: gitleaks not installed, skipping the secret scan (CI runs it)"
  fi
fi

changed() { grep -qE "$1" <<<"$files"; }

# Whether files under the given paths differ from the index, untracked ones included.
unstaged() { ! git diff --quiet -- "$@" || [ -n "$(git ls-files --others --exclude-standard -- "$@")" ]; }

# The checks read files from disk, so with unstaged or untracked changes about they would
# judge the working tree while the commit itself is broken. With --staged, a stack with such
# changes is checked in a copy of the index. The copy stays between commits, and so do its
# caches: only the files that differ from the last one are written. It lives outside .git,
# which Vite refuses to read from, in one folder per checkout.
gitdir=$(git rev-parse --absolute-git-dir)
cache="${XDG_CACHE_HOME:-$HOME/.cache}/event-radar-check/$(cksum <<<"$gitdir" | cut -d' ' -f1)"
snapshot="$cache/tree"
staged_snapshot() {
  local index="$cache/index" tree
  tree=$(git write-tree)
  # Without its index, git can't tell what an existing copy holds.
  [ -f "$index" ] && [ -d "$snapshot/scripts" ] || rm -rf "$snapshot" "$index"
  mkdir -p "$snapshot"
  GIT_INDEX_FILE="$index" GIT_WORK_TREE="$snapshot" git read-tree --reset -u "$tree"
}

# Where each stack's checks run: the checkout, or the copy.
backend_root=. frontend_root=. shared_root=.
if $staged_only; then
  if changed '^(backend/|shared/|scripts/|ruff\.toml$|\.gitleaks\.toml$)' && unstaged backend/ scripts/ ruff.toml .gitleaks.toml; then
    backend_root="$snapshot"
  fi
  if changed '^(frontend/|shared/)' && unstaged frontend/ shared/; then
    frontend_root="$snapshot"
  fi
  if changed '^(backend/|frontend/|shared/|scripts/)' && unstaged backend/ frontend/ shared/ scripts/; then
    shared_root="$snapshot"
  fi
  if [ "$backend_root$frontend_root$shared_root" != ... ]; then
    echo "check: unstaged changes, checking a copy of what is staged"
    staged_snapshot
  fi
fi

# The generator also refuses an English product name in the content pages.
if changed '^(shared/|backend/app/_generated/|frontend/src/(_generated|content)/)'; then
  step "generated files"
  python "$shared_root/scripts/generate_shared.py" --check
fi

if changed '^shared/i18n/'; then
  step "quoted labels"
  python scripts/check_label_quotes.py "$@"
fi

backend="$backend_root/backend"
mypy_cache=()
[ "$backend_root" = . ] || mypy_cache=(--cache-dir "$cache/mypy")

# ../scripts holds the repo-root scripts (generate_shared.py and the rest).
backend_checks() {
  if changed '^(backend/|shared/|scripts/|ruff\.toml$)'; then
    step "ruff"
    (cd "$backend" && python -m ruff check . ../scripts)
    (cd "$backend" && python -m ruff format --check . ../scripts)
  fi

  # One pytest run for all of them: starting it takes longer than the tests.
  local guards=()
  if changed '^(backend/|\.gitleaks\.toml$)'; then
    guards+=(tests/test_code_rules.py tests/test_constants_unique.py)
  fi
  if changed '^backend/app/'; then
    guards+=(tests/runtime_config/test_imports.py)
  fi
  if changed '^(backend/app/|frontend/src/)'; then
    guards+=(tests/test_file_length.py)
  fi
  if [ -n "$files" ]; then
    guards+=(tests/test_no_owner_pii.py)
    if $staged_only; then
      # Every file counts, but a commit can only add to the ones it stages.
      OWNER_PII_ROOT="$gitdir/precommit-owner-pii"
      export OWNER_PII_ROOT
      rm -rf "$OWNER_PII_ROOT"
      git diff --cached --name-only -z --diff-filter=ACMR | git checkout-index -z --stdin --prefix="$OWNER_PII_ROOT/"
    fi
  fi
  if [ ${#guards[@]} -gt 0 ]; then
    step "backend guard tests"
    out=$(bash "$backend/scripts/scratch-test.sh" --no-db "${guards[@]}" -q 2>&1) || { echo "$out"; exit 1; }
  fi

  if changed '^(backend/|shared/|scripts/)'; then
    step "mypy"
    (cd "$backend" && python -m mypy app ../scripts "${mypy_cache[@]}")
  fi

  if changed '^(backend/app/constants/|frontend/src/constants/|shared/)'; then
    step "cross-stack hand copies"
    out=$(bash "$shared_root/backend/scripts/scratch-test.sh" --no-db \
      tests/test_move_to_shared.py::test_no_constant_is_copied_by_hand_across_stacks \
      tests/test_move_to_shared.py::test_no_set_of_values_is_copied_by_hand_across_stacks -q 2>&1) || { echo "$out"; exit 1; }
  fi
}

frontend_checks() {
  # A fresh worktree has no node_modules; link frontend/node_modules from the main
  # checkout to run these. CI runs them either way.
  if [ ! -d frontend/node_modules ]; then
    if changed '^(frontend/|shared/)'; then
      echo "check: frontend/node_modules missing, skipping eslint, type-check and the vitest guards"
    fi
    return 0
  fi

  local frontend="$frontend_root/frontend" lint_cache=() tsc_cache=()
  if [ "$frontend_root" != . ]; then
    ln -sfn "$PWD/frontend/node_modules" "$frontend/node_modules"
    lint_cache=(--cache-location "$cache/eslintcache")
    tsc_cache=(--tsBuildInfoFile "$cache/tsbuildinfo")
  fi

  if changed '^(frontend/|shared/)'; then
    step "eslint"
    if $staged_only; then
      (cd "$frontend" && npm run --silent lint -- "${lint_cache[@]}")
    else
      # Linting everything takes over a minute, so before the commit only what changed.
      mapfile -t lintable < <(grep -E '^frontend/(src|scripts|functions|tests)/.*\.tsx?$' <<<"$files" | sed 's|^frontend/||')
      [ ${#lintable[@]} -eq 0 ] || (cd frontend && npx eslint --cache --cache-strategy content "${lintable[@]}")
    fi
    step "type-check"
    (cd "$frontend" && npm run --silent type-check -- "${tsc_cache[@]}")
  fi

  if changed '^frontend/src/(.*\.css$|constants/)'; then
    step "guard tests"
    (cd "$frontend" && npx vitest run src/cssRules.test.ts src/constants/mirrors.test.ts src/displayTokens.test.ts)
  fi
}

# Only told, never a failure: some tests are renamed or deleted on purpose.
if ! $staged_only; then
  step "test names"
  gone=$(python scripts/compare-test-names.py HEAD --worktree | grep '^missing' || true)
  if [ -n "$gone" ]; then
    echo "check: tests HEAD has and your changes don't. Fine if you meant to rename or delete them:"
    echo "$gone"
  fi
fi

step
lanes=$(mktemp -d)
trap 'rm -rf "$lanes"' EXIT
# The lanes ignore Ctrl-C as background jobs, so end the whole process group.
trap 'kill 0' INT

# Each lane is a subshell of its own, not `lane || failed=1`, which would turn off
# errexit inside it. The frontend's output waits, so the two don't mix.
run_lane() {
  timings=""
  "$1"
  step
  echo "$timings" >"$lanes/$1"
}
run_lane frontend_checks >"$lanes/frontend.log" 2>&1 &
frontend_pid=$!
run_lane backend_checks &
backend_pid=$!

failed=0
wait "$backend_pid" || { failed=1; echo "check: the backend checks failed" >&2; }
frontend_status=0
wait "$frontend_pid" || frontend_status=$?
cat "$lanes/frontend.log"
[ "$frontend_status" = 0 ] || { failed=1; echo "check: the frontend checks failed" >&2; }
[ "$failed" = 0 ] || exit 1

for lane in backend_checks frontend_checks; do
  took=$(cat "$lanes/$lane")
  [ -z "$took" ] || timings+="${timings:+; }${lane%_checks}: $took"
done
[ -z "$timings" ] || echo "check: took ${SECONDS}s ($timings)"
