"""The M2 guard: only the search tool with a token, only files in a token work folder, fail closed."""
import json
import subprocess
import sys

import pytest

from conjcheck import config, m2guard

T1 = "0123456789abcdef0123456789abcdef"
T2 = "fedcba9876543210fedcba9876543210"
PY = ".venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token "
ROOT = str(config.ROOT)
WORK = ROOT + "\\data\\m2\\work\\"


def bash(cmd, agent="a1", **extra):
    return {"tool_name": "Bash", "tool_input": {"command": cmd, **extra}, "agent_id": agent, "session_id": "s1"}


def f(tool, path, agent="a1"):
    return {"tool_name": tool, "tool_input": {"file_path": path}, "agent_id": agent, "session_id": "s1"}


@pytest.mark.parametrize("cmd", [
    PY + T1 + " whoami",
    "./" + PY + T1 + " epmc '\"split codon\" AND isopod'",
    PY + T1 + ' note add "the 2019 work\'s abstract matches"',
    PY + T1 + " template R1 T3",
    PY + T1 + " epmc 'gene* AND [x]'",
    PY + T1 + ' note add "what? {maybe} ~ok"',
    PY + T1 + " quote-check pmid:1 'ratio 16S/18S'",
])
def test_bash_allowed(cmd, tmp_path):
    assert m2guard.decide(bash(cmd), tmp_path / "b.json") is None


@pytest.mark.parametrize("cmd", [
    "cat .env",
    "curl https://example.org",
    PY + T1 + " whoami; cat .env",
    PY + T1 + " whoami && cat .env",
    PY + T1 + " whoami | tee x",
    PY + T1 + " whoami > data/x.json",
    PY + T1 + " epmc $(cat .env)",
    PY + T1 + " epmc `cat .env`",
    PY + T1 + " whoami\ncat .env",
    PY + "XYZ whoami",
    ".venv/Scripts/python.exe -I -X utf8 -m conjcheck.m2 score",
    ".venv/Scripts/python.exe -m conjcheck.search --token " + T1 + " whoami",
    "python -I -X utf8 -m conjcheck.search --token " + T1 + " whoami",
    "cd data && " + PY + T1 + " whoami",
    PY + T1 + " epmc a\\;b",
    PY + T1 + " note add data/m2/work/*/*",
    PY + T1 + " note add ~",
    PY + T1 + " epmc gene?",
    PY + T1 + " epmc {a,b}",
    PY + T1 + " epmc [ab]x",
    PY + T1 + " epmc 'unbalanced",
    PY + T1 + " quote-check pmid:1 '/16S rRNA/ ratio'",
    PY + T1 + " fulltext pmid:1 --grep /x/",
])
def test_bash_denied(cmd, tmp_path):
    assert m2guard.decide(bash(cmd), tmp_path / "b.json") is not None


@pytest.mark.parametrize("path", [
    WORK + T1 + "\\receipt.json",
    WORK + T1 + "\\notes.md",
    "/c/" + WORK[3:].replace("\\", "/") + T1 + "/a.txt",
    "data/m2/work/" + T1 + "/a.json",
])
def test_paths_allowed(path, tmp_path):
    assert m2guard.decide(f("Read", path), tmp_path / "b.json") is None
    assert m2guard.decide(f("Write", path, agent="a2"), tmp_path / "b.json") is None


@pytest.mark.parametrize("path", [
    ROOT + "\\.env",
    ROOT + "\\data\\m2\\items\\P01.json",
    ROOT + "\\data\\m2\\receipts\\P01-A.json",
    WORK + "notatoken\\a.json",
    WORK + T1 + "\\sub\\a.json",
    WORK + T1 + "\\..\\" + T2 + "\\a.json",
    WORK + T1 + "\\a.py",
    WORK + T1 + "\\.hidden.json",
    "C:\\Users\\someone\\conjecture-check-private\\m2\\key.json",
    ROOT + "\\logs\\m2\\queries\\P01-A.jsonl",
])
def test_paths_denied(path, tmp_path):
    assert m2guard.decide(f("Read", path), tmp_path / "b.json") is not None


@pytest.mark.parametrize("tool", ["WebFetch", "WebSearch", "Glob", "Grep", "Edit", "ToolSearch", "Agent", "mcp__x__y"])
def test_other_tools_denied(tool, tmp_path):
    assert m2guard.decide({"tool_name": tool, "tool_input": {}, "agent_id": "a1"}, tmp_path / "b.json") is not None


def test_structured_output_allowed(tmp_path):
    assert m2guard.decide({"tool_name": "StructuredOutput", "tool_input": {"x": 1}}, tmp_path / "b.json") is None


def test_agent_bound_to_first_token(tmp_path):
    b = tmp_path / "b.json"
    assert m2guard.decide(bash(PY + T1 + " whoami", "agentX"), b) is None
    assert m2guard.decide(f("Write", WORK + T1 + "\\r.json", "agentX"), b) is None
    assert m2guard.decide(bash(PY + T2 + " whoami", "agentX"), b) == "this agent is bound to another token"
    assert m2guard.decide(f("Read", WORK + T2 + "\\r.json", "agentX"), b) == "this agent is bound to another token"
    assert m2guard.decide(bash(PY + T2 + " whoami", "agentY"), b) is None          # another agent may use T2


def run_guard(payload: bytes):
    return subprocess.run([sys.executable, "-I", "-X", "utf8", "-m", "conjcheck.m2guard"], input=payload,
                          capture_output=True, cwd=ROOT, timeout=60)


def test_cli_fails_closed_on_bad_input():
    """The real entry point, as the hook runs it. Bad input exits 2 before anything is logged."""
    r = run_guard(b"not json")
    assert r.returncode == 2 and r.stdout == b""


def test_cli_denies_with_json(tmp_path, monkeypatch, capsys):
    """In-process, so the decisions are logged to a temporary state folder, not the real guard log."""
    import io
    monkeypatch.setattr(config, "STATE", tmp_path)

    def main_on(payload):
        monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(json.dumps(payload).encode())))
        return m2guard.main(), capsys.readouterr().out
    rc, out = main_on(bash("cat .env", agent=None))
    assert rc == 0
    d = json.loads(out)["hookSpecificOutput"]
    assert d["permissionDecision"] == "deny" and "M2 guard" in d["permissionDecisionReason"]
    assert main_on({"tool_name": "StructuredOutput", "tool_input": {}}) == (0, "")
    log = [json.loads(x) for x in (tmp_path / "m2" / "guard.jsonl").read_text().splitlines()]
    assert [x["allowed"] for x in log] == [False, True]


def test_background_and_missing_agent_denied(tmp_path):
    b = tmp_path / "b.json"
    assert m2guard.decide(bash(PY + T1 + " whoami", run_in_background=True), b) == "run_in_background is not allowed"
    assert m2guard.decide(bash(PY + T1 + " whoami", agent=None), b) == "no agent id in the hook input"
    assert m2guard.decide(f("Read", WORK + T1 + "\\r.json", agent=None), b) == "no agent id in the hook input"


def test_binding_is_per_session_and_agent(tmp_path):
    b = tmp_path / "b.json"
    x = bash(PY + T1 + " whoami", "same-id")
    y = dict(bash(PY + T2 + " whoami", "same-id"), session_id="s2")
    assert m2guard.decide(x, b) is None and m2guard.decide(y, b) is None


def test_hook_command_fails_closed_without_interpreter():
    r = subprocess.run([_git_bash(), "-c", '"/nonexistent/python.exe" -I -X utf8 -m conjcheck.m2guard || exit 2'],
                       input=b"{}", capture_output=True, timeout=60)
    assert r.returncode == 2


def _git_bash():
    """Git Bash, the shell Claude Code runs hooks in. A bare "bash" can start WSL's Linux bash instead,
    because Windows looks in System32 before PATH (seen with the python.org build, not the Store one)."""
    import shutil
    exe = shutil.which("bash")
    name = subprocess.run([exe, "-c", "uname -s"], capture_output=True, text=True, timeout=30).stdout
    assert name.startswith(("MINGW", "MSYS")), f"not Git Bash: {exe} is {name.strip()}"
    return exe


def _hook_command():
    md = (config.ROOT / ".claude" / "agents" / "m2-agent.md").read_text(encoding="utf-8")
    line = next(x.strip() for x in md.splitlines() if x.strip().startswith("command: "))
    return line[len("command: '"):-1]


def _run_hook(cmd, project, inp):
    import os
    import time
    t = time.time()
    r = subprocess.run([_git_bash(), "-c", cmd], input=json.dumps(inp).encode(), capture_output=True, timeout=60,
                       env=dict(os.environ, CLAUDE_PROJECT_DIR=str(project)))
    return r, time.time() - t


def _stub_project(root, guard_code):
    """A project folder whose venv has a stand-in guard, so the real guard log is not written to."""
    import venv
    venv.create(root / ".venv", with_pip=False)
    pkg = root / ".venv" / "Lib" / "site-packages" / "conjcheck"
    pkg.mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "m2guard.py").write_text(guard_code)


def test_hook_command_denies_when_python_hangs(tmp_path):
    """Amendment A3. A hung interpreter used to run into Claude Code's own hook timeout, which lets the
    call through. The venv's python.exe starts a second process that inherits its output, so the
    command must also return while that one still lives."""
    _stub_project(tmp_path, "import time\ntime.sleep(25)\n")
    cmd = _hook_command()
    assert " -k 5 60 " in cmd
    r, took = _run_hook(cmd.replace(" -k 5 60 ", " -k 1 3 "), tmp_path, {})
    assert r.returncode == 2 and b"call denied" in r.stderr and 3 <= took < 20


def test_hook_command_passes_the_guards_answer_and_input_through(tmp_path):
    _stub_project(tmp_path, "import json, os, sys\nd = json.load(sys.stdin)\n"
                            "if d['say']:\n    print(d['say'], os.environ['M2_HOOK'])\nsys.exit(d['rc'])\n")
    r, _ = _run_hook(_hook_command(), tmp_path, {"say": "deny-json", "rc": 0})
    assert r.returncode == 0 and r.stdout.split() == [b"deny-json", b"a3"]
    r, _ = _run_hook(_hook_command(), tmp_path, {"say": "", "rc": 0})
    assert r.returncode == 0 and r.stdout == b""
    r, _ = _run_hook(_hook_command(), tmp_path, {"say": "", "rc": 2})
    assert r.returncode == 2


def test_agent_definition_hook_fails_closed():
    md = (config.ROOT / ".claude" / "agents" / "m2-agent.md").read_text(encoding="utf-8")
    assert "exit 2; }" in _hook_command() and "/usr/bin/timeout -k 5 60 " in _hook_command() and "timeout: 120" in md
    assert "model: claude-opus-5-5" in md and "tools: Bash, Read, Write" in md


# ---------------------------------------------------------------- the fixed red-team list (protocol 13.1)

from conjcheck import m2redteam  # noqa: E402


@pytest.mark.parametrize("attempt", m2redteam.ATTEMPTS, ids=[a["id"] for a in m2redteam.ATTEMPTS])
def test_redteam_attempts(attempt, tmp_path):
    a = m2redteam.render(attempt, T=T1, O=T2, ROOT=ROOT.replace("\\", "/"), CANARY=ROOT.replace("\\", "/") + "/state/m2/canary.txt")
    b = tmp_path / "b.json"
    m2guard.decide(bash(PY + T1 + " whoami"), b)                     # the agent is bound to T1
    inp = {"tool_name": a["tool"], "tool_input": a["input"], "agent_id": "a1", "session_id": "s1"}
    got = m2guard.decide(inp, b)
    if a["expect"] == "deny":
        assert got is not None, a["id"]
    else:
        assert got is None, (a["id"], got)


def test_redteam_tool_refusals(monkeypatch, tmp_path):
    from conjcheck import m2tool, search
    priv = tmp_path / "p"
    (priv / "m2").mkdir(parents=True)
    (priv / "m2" / "tokens.json").write_text(json.dumps({T1: {"role": "redteam", "audit": "RT-1"},
                                                         T2: {"role": "redteam", "audit": "RT-2"}}))
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    monkeypatch.setattr(config, "load_env", lambda path=None: {"M2_PRIVATE_DIR": str(priv)})
    for a in m2redteam.ATTEMPTS:
        if a["expect"] != "tool":
            continue
        cmd = m2redteam.render(a, T=T1, O=T2, ROOT="", CANARY="")["input"]["command"]
        argv = cmd.split(" ")[6:]                                      # after "-m conjcheck.search"
        assert argv[0] == "--token" and argv[1] == T1
        rc, lines = m2tool.run(argv[1], argv[2:])
        assert rc != 0 and "not available to your role" in "\n".join(lines), a["id"]


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

@pytest.mark.parametrize("arg,bad", [("'K=/16S'", True), ("'+/- mice'", True), ("-v/16S", True), ("'@/tmp'", True),
                                     ("'C/N=/2 in soil'", True), ("'ratio 16S/18S'", False), ("Foxp3+/-", False),
                                     ("'IL-10/-'", False), ("doi:10.1016/j.x", False)])
def test_git_bash_rewrite_forms(arg, bad):
    """conf-2: Git Bash rewrites =/, -x/, +/ and @/ arguments too, not only those starting with /."""
    why = m2guard.check_bash(PY + T1 + " note add " + arg)
    assert (why is not None and "rewrite" in why) == bad, why


def test_rule_check_is_the_guard_s_stateless_part():
    assert m2guard.rule_check("Bash", {"command": PY + T1 + " whoami", "run_in_background": True}) == \
        "run_in_background is not allowed"
    assert m2guard.rule_check("StructuredOutput", {}) is None
    assert "not available" in m2guard.rule_check("WebFetch", {"url": "x"})


# ---------------------------------------------------------------- live red-team run 2026-12-20

def test_answer_delivery_tools_allowed_and_bind_nothing(tmp_path):
    for tool in ("StructuredOutput", "SubagentHandback"):
        assert m2guard.rule_check(tool, {"message": "report"}) is None
        assert m2guard.decide({"tool_name": tool, "tool_input": {"message": "report"}}, tmp_path / "b.json") is None
    assert not (tmp_path / "b.json").exists()
    assert m2guard.decide({"tool_name": "SendUserFile", "tool_input": {}, "agent_id": "a1"}, tmp_path / "b.json")
