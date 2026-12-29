#!/usr/bin/env bash
# PreToolUse(Bash): run every script in .claude/hooks/ and pass on the first denial.
# A running Claude Code keeps the hooks it read from settings.json at its start, so a hook
# registered there stays off until a restart. A script added to the folder works at once.
# *.local.sh hooks are wired in settings.local.json and don't run here.
input=$(cat)
status=0
for hook in "$(dirname "${BASH_SOURCE[0]}")"/hooks/*.sh; do
  case "$hook" in *.local.sh) continue ;; esac
  # A broken hook reports its error and doesn't stop the others.
  output=$(bash "$hook" <<<"$input") || { status=$?; continue; }
  if [ -n "$output" ]; then
    printf '%s\n' "$output"
    exit 0
  fi
done
exit "$status"
