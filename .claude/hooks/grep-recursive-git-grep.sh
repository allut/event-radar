#!/usr/bin/env bash
# PreToolUse(Bash): deny a recursive grep over the repo; `git grep` answers at once.
# On a slow bind mount `grep -r` walks node_modules and other ignored trees and
# can outlast the 2-minute Bash timeout. Named files, wildcards that match only files, and
# paths outside the repo pass. A denial stops the whole call, so the message says so and
# gives the `git grep` to run.
# Deny, not rewrite: the global rtk hook also rewrites Bash input and parallel rewrites race.
exec /usr/bin/env python3 -I -c '
import glob, json, os, re, shlex, sys

data = json.load(sys.stdin)
cmd = data.get("tool_input", {}).get("command") or ""
cwd = data.get("cwd") or os.getcwd()
repo = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
ARG_FLAGS = {"-e", "-f", "-m", "-A", "-B", "-C", "-d", "-D"}
SEPARATORS = "|;&()\n"
# Short flags that mean the same to `git grep`.
SHARED_FLAG = re.compile(r"-(?:[achilnoqvwEFHILP]+|[ABCm]\d*|[ef].*)")
VARIANTS = {"egrep": ["-E"], "fgrep": ["-F"]}

cmd = cmd.replace("\\\n", " ")
# A heredoc body is data. The rest of the line that opens it stays.
cmd = re.sub(
    r"<<-?\s*([\x27\"]?)(\w+)\1(.*?)\n\s*\2(?=\n|$)",
    lambda m: m[3].split("\n", 1)[0],
    cmd,
    flags=re.S,
)

try:
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=SEPARATORS + "<>")
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    tokens = list(lexer)
except ValueError:
    sys.exit(0)

def segments(tokens):
    seg, redirect = [], False
    for tok in tokens:
        if tok and set(tok) <= set("<>&|") and set(tok) & set("<>"):
            # `2>/dev/null` and `2>&1`: the descriptor and the target are no operands.
            if seg and seg[-1].isdigit():
                seg.pop()
            redirect = True
        elif tok and set(tok) <= set(SEPARATORS + "<>"):
            yield seg
            seg, redirect = [], False
        elif redirect:
            redirect = False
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

def replacement(name, flags, operands, pattern_given):
    """The same search as a `git grep`, or its shape when a flag or path has no equal."""
    kept = [re.sub("[rR]", "", f) if re.fullmatch(r"-[A-Za-z]+", f) else f for f in flags]
    kept = [f for f in kept if f != "-"]
    options = [f for i, f in enumerate(kept) if i == 0 or kept[i - 1] not in ARG_FLAGS]
    pattern, paths = ([], operands) if pattern_given else (operands[:1], operands[1:])
    in_repo = all(
        os.path.realpath(os.path.join(cwd, os.path.expanduser(p))).startswith(repo)
        for p in paths
    )
    if not in_repo or not all(SHARED_FLAG.fullmatch(f) for f in options):
        return "git grep -n <pattern> -- <pathspec>"
    words = ["git", "grep", *VARIANTS.get(name, []), *kept, *pattern]
    return shlex.join(words + (["--", *paths] if paths else []))

for seg in segments(tokens):
    if not seg or os.path.basename(seg[0]) not in {"grep", "egrep", "fgrep"}:
        continue
    recursive, pattern_given, operands, flags, skip = False, False, [], [], False
    for tok in seg[1:]:
        if skip or tok.startswith("-") and len(tok) > 1:
            flags.append(tok)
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
        instead = replacement(os.path.basename(seg[0]), flags, operands, pattern_given)
        print(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Nothing in this call ran, its other commands included. Recursive grep over the repo can outlast the 2-minute timeout on the 9p mount. Run the whole call again with `{instead}` in place of the grep (tracked files only, answers at once).",
        }}))
        break
'
