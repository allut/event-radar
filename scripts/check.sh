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

# The generator also refuses an English product name in the content pages.
if changed '^(shared/|backend/app/_generated/|frontend/src/(_generated|content)/)'; then
  step "generated files"
  python scripts/generate_shared.py --check
fi

if changed '^shared/i18n/'; then
  step "quoted labels"
  python scripts/check_label_quotes.py "$@"
fi

# The backend checks read files from disk, so with unstaged or untracked backend,
# scripts/, ruff.toml or .gitleaks.toml changes they would pass on the working tree
# while the commit itself is broken.
# With --staged, check a copy of the index instead; its mypy cache persists under
# .git. The copy holds frontend/src/ too, which the file-length guard scans.
backend=backend
mypy_cache=()
if $staged_only && changed '^(backend/|shared/|scripts/|ruff\.toml$|\.gitleaks\.toml$)' && unstaged backend/ scripts/ ruff.toml .gitleaks.toml; then
  snapshot="$(git rev-parse --absolute-git-dir)/precommit-snapshot"
  rm -rf "$snapshot"
  git ls-files -z -- backend/ scripts/ frontend/src/ ruff.toml .gitleaks.toml | git checkout-index -z --stdin --prefix="$snapshot/"
  backend="$snapshot/backend"
  mypy_cache=(--cache-dir "$(git rev-parse --absolute-git-dir)/precommit-mypy-cache")
  echo "check: unstaged backend changes, checking the staged snapshot"
fi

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
      OWNER_PII_ROOT="$(git rev-parse --absolute-git-dir)/precommit-owner-pii"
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
    # The test reads both stacks' constants, so it needs the whole tree, not the
    # backend snapshot; with --staged and other changes about, a checkout of the index.
    copies_root=.
    if $staged_only && unstaged .; then
      copies_root="$(git rev-parse --absolute-git-dir)/precommit-copies-snapshot"
      rm -rf "$copies_root"
      git checkout-index -a --prefix="$copies_root/"
    fi
    out=$(bash "$copies_root/backend/scripts/scratch-test.sh" --no-db \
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

  if changed '^(frontend/|shared/)'; then
    step "eslint"
    if $staged_only; then
      (cd frontend && npm run --silent lint)
    else
      # Linting everything takes over a minute, so before the commit only what changed.
      mapfile -t lintable < <(grep -E '^frontend/(src|scripts|functions|tests)/.*\.tsx?$' <<<"$files" | sed 's|^frontend/||')
      [ ${#lintable[@]} -eq 0 ] || (cd frontend && npx eslint --cache --cache-strategy content "${lintable[@]}")
    fi
    step "type-check"
    (cd frontend && npm run --silent type-check)
  fi

  if changed '^frontend/src/(.*\.css$|constants/)'; then
    step "guard tests"
    (cd frontend && npx vitest run src/cssRules.test.ts src/constants/mirrors.test.ts src/displayTokens.test.ts)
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
