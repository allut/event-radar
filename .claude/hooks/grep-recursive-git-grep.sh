#!/usr/bin/env bash
# PreToolUse(Bash): deny a recursive grep over the repo; `git grep` answers at once.
# On a slow bind mount `grep -r` walks node_modules and other ignored trees and
# can outlast the 2-minute Bash timeout. Named files, wildcards that match only files, and
# paths outside the repo pass.
# Deny, not rewrite: the global rtk hook also rewrites Bash input and parallel rewrites race.
exec /usr/bin/env python3 -I -c '
import glob, json, os, shlex, sys

data = json.load(sys.stdin)
cmd = data.get("tool_input", {}).get("command") or ""
cwd = data.get("cwd") or os.getcwd()
repo = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
ARG_FLAGS = {"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D"}

try:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    tokens = list(lexer)
except ValueError:
    sys.exit(0)

def segments(tokens):
    seg = []
    for tok in tokens:
        if tok and set(tok) <= set("|;&()"):
            yield seg
            seg = []
        else:
            seg.append(tok)
    yield seg

def walks_repo(path):
    joined = os.path.join(cwd, os.path.expanduser(path))
    fulls = [os.path.realpath(p) for p in glob.glob(joined) or [joined]]
    return any(
        not os.path.isfile(full) and (full == repo or full.startswith(repo + os.sep))
        for full in fulls
    )

for seg in segments(tokens):
    if not seg or os.path.basename(seg[0]) not in {"grep", "egrep", "fgrep"}:
        continue
    recursive, pattern_given, operands, skip = False, False, [], False
    for tok in seg[1:]:
        if skip:
            skip = False
            continue
        if tok in ARG_FLAGS:
            pattern_given |= tok in {"-e", "-f"}
            skip = True
        elif tok.startswith("--"):
            recursive |= tok in {"--recursive", "--dereference-recursive"}
            pattern_given |= tok.startswith(("--regexp", "--file"))
        elif tok.startswith("-") and len(tok) > 1:
            recursive |= "r" in tok or "R" in tok
        else:
            operands.append(tok)
    paths = operands if pattern_given else operands[1:]
    if recursive and any(walks_repo(p) for p in (paths or ["."])):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "Recursive grep over the repo can outlast the 2-minute timeout on the 9p mount. Use `git grep -n <pattern> -- <pathspec>` instead (tracked files only, answers at once).",
        }}))
        break
'
