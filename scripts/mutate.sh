#!/usr/bin/env bash
# Prove a backend test can fail: make one change to a copy of the code and run the tests
# there. The working tree is never touched, so several can run side by side.
# Usage: bash scripts/mutate.sh <file> <old> <new> <scratch-test.sh args>
#   e.g. bash scripts/mutate.sh backend/app/publish.py 'is not None' 'is None' tests/test_publish.py -k gate
#        put --no-db before the tests when none of them needs a database
# <old> must occur exactly once in <file>. The copy holds the repo as it is on disk,
# uncommitted edits included, without gitignored files or git history.
# Run the tests on the real code first: one that already fails would look like a catch.
# Exits 0 when a test failed (caught), 1 when all passed (survived), 2 when neither is shown.
set -euo pipefail

if [[ $# -lt 4 ]]; then
  sed -n '2,11s/^# \{0,1\}//p' "$0" >&2
  exit 2
fi
file="$1" old="$2" new="$3"
shift 3

cd "$(dirname "$0")/.."
copy="$(mktemp -d)"
trap 'rm -rf "$copy"' EXIT

git ls-files -z --cached --others --exclude-standard \
  | while IFS= read -r -d '' path; do [[ ! -e "$path" ]] || printf '%s\0' "$path"; done \
  | tar --null -T - -cf - | tar -C "$copy" -xf -

python - "$copy/$file" "$old" "$new" <<'E' || exit 2
import sys
from pathlib import Path

path, old, new = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
if not path.is_file():
    sys.exit("mutate: <file> must be a repo path that git doesn't ignore")
source = path.read_text(encoding="utf-8")
if (found := source.count(old)) != 1 or old == new:
    sys.exit(f"mutate: <old> occurs {found} times, needs exactly 1 and a different <new>")
path.write_text(source.replace(old, new), encoding="utf-8")
E

# Its exit code alone can't tell a failed test from a failed migration, so read the summary.
log="$copy/mutate.log"
bash "$copy/backend/scripts/scratch-test.sh" "$@" >"$log" 2>&1 || true
summary="$(tail -n 1 "$log")"
if grep -qE '\b[0-9]+ failed\b' <<<"$summary"; then
  echo "caught: $summary"
  grep '^FAILED ' "$log" || true
elif grep -qE '\b[0-9]+ passed\b' <<<"$summary" && ! grep -qE '\berrors?\b' <<<"$summary"; then
  echo "SURVIVED: $summary"
  exit 1
else
  echo "inconclusive, no test passed or failed:" >&2
  tail -n 30 "$log" >&2
  exit 2
fi
