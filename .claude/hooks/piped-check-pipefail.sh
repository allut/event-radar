#!/usr/bin/env bash
# PreToolUse(Bash): deny piping the quick checks or a full test suite without pipefail.
# A pipe exits with its last command's status, so `check.sh | tail` passes when it fails.
# Deny, not rewrite: the global rtk hook also rewrites Bash input and parallel rewrites race.
exec /usr/bin/env python3 -I -c '
import json, os, re, shlex, sys

cmd = json.load(sys.stdin).get("tool_input", {}).get("command") or ""
SEPARATORS = "|;&()\n"
RUNNERS = {"bash", "sh", "env", "exec", "nohup", "rtk", "time", "timeout"}

cmd = cmd.replace("\\\n", " ")
# A heredoc body is data. The rest of the line that opens it stays.
cmd = re.sub(
    r"<<-?\s*([\x27\"]?)(\w+)\1(.*?)\n\s*\2(?=\n|$)",
    lambda m: m[3].split("\n", 1)[0],
    cmd,
    flags=re.S,
)
# The & of 2>&1 would read as a separator.
cmd = re.sub(r"(?:\d*|&)>>?\s*(?:&\d+|[^\s|;&()\"\x27]+)", " ", cmd)

try:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
except ValueError:
    sys.exit(0)

def without_env(seg):
    """The segment from its command word on, past `{` and VAR=value."""
    for i, tok in enumerate(seg):
        if tok != "{" and not re.match(r"\w+=", tok):
            return seg[i:]
    return []

def runs_script(seg, name):
    names = [os.path.basename(tok) for tok in seg]
    return name in names and names[0] in RUNNERS | {name}

def runs_npm_test(seg):
    if "npm" not in seg or seg[0] not in RUNNERS | {"npm"}:
        return False
    words, skip = [], False
    for tok in seg[seg.index("npm") + 1 :]:
        if not skip and not tok.startswith("-"):
            words.append(tok)
        skip = tok in {"--prefix", "-C"}
    if words[:1] in (["run"], ["run-script"]):
        words = words[1:]
        return bool(words) and words[0].startswith("test")
    return words[:1] in (["test"], ["t"])

def runs_vitest(seg):
    return "vitest" in seg and seg[0] in RUNNERS | {"npx", "vitest"}

def is_check(seg):
    if not seg:
        return False
    names_a_test = any("tests/" in tok or ".py" in tok for tok in seg)
    return (
        runs_script(seg, "check.sh")
        or (runs_script(seg, "scratch-test.sh") and not names_a_test)
        or runs_npm_test(seg)
        or runs_vitest(seg)
    )

# A pipe after a closing bracket, as in `(cd frontend && npm test) | tail`, counts too.
seg, after_check, pipefail = [], False, False
for tok in tokens:
    if tok != "}" and not set(tok) <= set(SEPARATORS):
        if not seg:
            after_check = False
        seg.append(tok)
        continue
    command, seg = without_env(seg), []
    after_check = after_check or is_check(command)
    pipefail = pipefail or (command[:1] == ["set"] and "pipefail" in command)
    if after_check and not pipefail and re.search(r"(?<!\|)\|(?!\|)", tok):
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": "This pipe hides a failure: it exits with the last command\u0027s status, not the check\u0027s. Start the command with `set -o pipefail;`.",
        }}))
        break
'
