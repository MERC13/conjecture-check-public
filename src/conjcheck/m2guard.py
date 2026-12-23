"""PreToolUse guard for the `m2-agent` subagent type (protocol section 5.2).

Claude Code runs this before every tool call an M2 agent makes (the hook is declared in
.claude/agents/m2-agent.md, so it never applies to the main session). It reads the hook input JSON on
stdin and denies anything except:
  - Bash running exactly `.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token <32 hex> ...`
    with no shell operators, substitution, redirection, backslash or newline;
  - Read / Write of a plain file inside data/m2/work/<32 hex>/ ending in .json, .md or .txt;
  - the tools that deliver the agent's answer: the workflow's StructuredOutput and the Agent tool's
    SubagentHandback (neither touches files, the shell or the network).
Claude Code normalises a Read or Write file_path before the hook sees it (backslashes, `..` resolved,
Git Bash /c/... as C:/... with backslashes), so the guard judges the path that will actually be opened.
It also denies: glob or tilde characters (* ? [ ] { } ~) outside quotes, which Git Bash would expand
against the file system; any argument starting with "/" (Git Bash rewrites it into a Windows path);
unbalanced quotes; run_in_background; and any call whose hook input has no agent_id. An agent is bound
to the first token it uses (keyed by session and agent id).
Any error denies (fail closed): exceptions exit 2, and the hook command adds `|| exit 2` so that an
interpreter or import failure also blocks. Each decision is appended to state/m2/guard.jsonl without
file contents.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time

from . import config

TOKEN = r"[0-9a-f]{32}"
BASH_RE = re.compile(r"^(?:\./)?\.venv/Scripts/python(?:\.exe)? -I -X utf8 -m conjcheck\.search --token (" + TOKEN
                     + r")(?: [^\n]*)?$")
FORBIDDEN_CHARS = set("`$;&|<>\\\n\r\x00")
GLOB_CHARS = set("*?[]{}~")
FILE_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,59}\.(?:json|md|txt)$")
OUTPUT_TOOLS = {"StructuredOutput", "SubagentHandback"}      # deliver the answer; no file, shell or network effect
ALLOWED_TOOLS = {"Bash", "Read", "Write"} | OUTPUT_TOOLS


def _norm(p: str) -> str:
    """Absolute, forward slashes, lower case; Git Bash /c/... becomes c:/..."""
    s = (p or "").strip().replace("\\", "/")
    m = re.match(r"^/([A-Za-z])/(.*)$", s)
    if m:
        s = f"{m.group(1)}:/{m.group(2)}"
    if not re.match(r"^[A-Za-z]:/", s):
        s = str(config.ROOT).replace("\\", "/") + "/" + s
    parts = []
    for seg in s.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            return ""                                   # never resolve parent references
        parts.append(seg)
    return "/".join(parts).lower()


def work_root() -> str:
    return _norm(str(config.ROOT / "data" / "m2" / "work"))


def check_path(p: str) -> str | None:
    """None if p is a plain file directly inside data/m2/work/<token>/; else the reason."""
    n = _norm(p)
    if not n:
        return "path contains '..'"
    root = work_root() + "/"
    if not n.startswith(root):
        return "outside the work folder"
    rest = n[len(root):].split("/")
    if len(rest) != 2 or not re.fullmatch(TOKEN, rest[0]):
        return "not directly inside a token folder"
    # the original spelling of the file name must be plain (case kept for the check)
    name = (p or "").replace("\\", "/").rsplit("/", 1)[-1]
    if not FILE_RE.match(name):
        return "file name not allowed"
    return None


def shell_words(c: str) -> list[str] | None:
    """Split as bash would (no $, backtick or backslash can occur here); None if a glob or tilde
    character is outside quotes or a quote is unbalanced."""
    words, cur, quote, have = [], [], None, False
    for ch in c:
        if quote:
            if ch == quote:
                quote = None
            else:
                cur.append(ch)
            continue
        if ch in ("'", '"'):
            quote, have = ch, True
        elif ch in " \t":
            if cur or have:
                words.append("".join(cur))
            cur, have = [], False
        elif ch in GLOB_CHARS:
            return None
        else:
            cur.append(ch)
    if quote:
        return None
    if cur or have:
        words.append("".join(cur))
    return words


def check_bash(cmd: str) -> str | None:
    c = (cmd or "").strip()
    bad = sorted(ch for ch in FORBIDDEN_CHARS if ch in c)
    if bad:
        return "shell operator or special character"
    if not BASH_RE.match(c):
        return "only the conjcheck.search command with a token is allowed"
    words = shell_words(c)
    if words is None:
        return "glob or tilde character outside quotes, or unbalanced quotes"
    if any(msys_rewrites(w) for w in words[1:]):
        return ("an argument Git Bash would rewrite as a path (one starting with /, containing =/, or starting with "
                "a symbol and containing /): write the text to a .txt file in your work folder instead")
    return None


def msys_rewrites(w: str) -> bool:
    """True for an argument Git Bash (MSYS) may turn into a Windows path before the tool sees it: one
    starting with /, containing =/, or starting with a non-alphanumeric character and containing /
    (-x/, +/-, @/, ,/). DOIs, pmid:1, 16S/23S and Foxp3+/- are left alone."""
    return w.startswith("/") or "=/" in w or (bool(w) and not w[0].isalnum() and "/" in w)


def token_of(inp: dict) -> str | None:
    """The token a Bash or file call uses (already validated by decide)."""
    ti = inp.get("tool_input") or {}
    if inp.get("tool_name") == "Bash":
        m = BASH_RE.match((ti.get("command") or "").strip())
        return m.group(1) if m else None
    n = _norm(ti.get("file_path", ""))
    rest = n[len(work_root()) + 1:].split("/") if n.startswith(work_root() + "/") else []
    return rest[0] if rest else None


def bind(agent_id: str | None, token: str | None, path=None) -> str | None:
    """Bind an agent to the first token it uses; deny any other token later. None = fine.
    agent_id is '<session_id>:<agent_id>'; a call without one is denied (fail closed)."""
    if not agent_id:
        return "no agent id in the hook input"
    if not token:
        return "no token"
    from . import net
    f = path or config.STATE / "m2" / "guard-bindings.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    with net._FileLock(f.with_suffix(".lock"), timeout=20):     # well inside the hook's 120 s
        b = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        have = b.get(agent_id)
        if have is None:
            b[agent_id] = token
            tmp = f.with_suffix(".tmp")
            tmp.write_text(json.dumps(b, sort_keys=True), encoding="utf-8")
            os.replace(tmp, f)
            return None
    return None if have == token else "this agent is bound to another token"


def rule_check(tool: str | None, ti: dict) -> str | None:
    """The stateless rules (tool list, background runs, command form, paths). The transcript scan
    re-applies exactly this function."""
    if tool not in ALLOWED_TOOLS:
        return f"tool {tool!r} is not available to this agent"
    if tool in OUTPUT_TOOLS:
        return None
    if tool == "Bash" and ti.get("run_in_background"):
        return "run_in_background is not allowed"
    return check_bash(ti.get("command", "")) if tool == "Bash" else check_path(ti.get("file_path", ""))


def decide(inp: dict, bindings_path=None) -> str | None:
    """None to allow, or a reason to deny."""
    tool = inp.get("tool_name")
    ti = inp.get("tool_input") or {}
    why = rule_check(tool, ti)
    if why or tool in OUTPUT_TOOLS:
        return why
    aid = inp.get("agent_id")
    key = f"{inp.get('session_id') or '-'}:{aid}" if aid else None
    return bind(key, token_of(inp), bindings_path)


def _log(inp: dict, reason: str | None) -> None:
    try:
        d = config.STATE / "m2"
        d.mkdir(parents=True, exist_ok=True)
        ti = inp.get("tool_input") or {}
        rec = {"t": round(time.time(), 3), "agent_id": inp.get("agent_id"), "agent_type": inp.get("agent_type"),
               "tool": inp.get("tool_name"), "allowed": reason is None, "reason": reason,
               "hook": os.environ.get("M2_HOOK"),       # which hook command ran (A3)
               "input_sha256": hashlib.sha256(json.dumps(ti, sort_keys=True).encode()).hexdigest()}
        if reason is not None and inp.get("tool_name") == "Bash":
            rec["command_head"] = str(ti.get("command", ""))[:160]
        with open(d / "guard.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:
        pass


def main() -> int:
    try:
        inp = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        reason = decide(inp)
    except Exception as e:                                # fail closed
        sys.stderr.write(f"m2 guard error, call denied: {type(e).__name__}\n")
        return 2
    _log(inp, reason)
    if reason is None:
        return 0                                          # no decision: normal permission flow continues
    sys.stdout.write(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny",
        "permissionDecisionReason": f"Blocked by the M2 guard: {reason}."}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
