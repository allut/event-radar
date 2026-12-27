#!/usr/bin/env bash
# PreToolUse(Bash): deny `gh issue view <n> --comments` without --json.
# Plain --comments prints comments only, so an issue with none prints nothing.
# Each command in the line is judged alone, so a --json elsewhere excuses nothing.
# Deny, not rewrite: the global rtk hook also rewrites Bash input and parallel rewrites race.
exec /usr/bin/env python3 -I -c '
import json, shlex, sys

cmd = json.load(sys.stdin).get("tool_input", {}).get("command") or ""
SEPARATORS = "|;&()\n"

try:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
except ValueError:
    sys.exit(0)

def segments(tokens):
    seg = []
    for tok in tokens:
        if tok and set(tok) <= set(SEPARATORS):
            yield seg
            seg = []
        else:
            seg.append(tok)
    yield seg

def views_an_issue(seg):
    return any(seg[i : i + 3] == ["gh", "issue", "view"] for i in range(len(seg)))

for seg in segments(tokens):
    if not views_an_issue(seg) or not {"--comments", "-c"} & set(seg):
        continue
    if any(tok.split("=")[0] == "--json" for tok in seg):
        continue
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": "`gh issue view <n> --comments` prints comments only (nothing for an issue without comments). Run `gh issue view <n> --json title,body,labels,comments` instead.",
    }}))
    break
'
