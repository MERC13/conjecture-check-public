"""Smoke test (protocol 13.1): throwaway items from papers first public 2012-2015, outside the pool (its
older stratum starts 2016-12-17). Each runs through a writer, a checker, one auditor, the auditor's own
receipt-check and the script verification. Nothing here is scored.

Steps, run as `python -I -X utf8 -m conjcheck.m2smoke <step>`:
  sources   seeded draw of the source papers (Europe PMC, open access, screen clear)
  writers   tokens, tasks and prompts for one writer and one checker per source
  recheck ID  a fresh checker for one item (new token, next attempt number)
  finalise  each checked draft into data/m2/items/SNN.json: canonical form, nonce, lineage, screen
  auditors  a token and a prompt for one auditor per finalised item
  reaudit ID  a fresh auditor for one finalised item (new token, next attempt number)
  verify    the script verification (protocol 7 step 1) of every submitted receipt
  scan      find each workflow agent's transcript, map it to its token, run the transcript and
            context scans, and record tool calls, minutes and tokens
Tokens, source identifiers, titles and prompts stay in the private folder (`smoke/`); printed output
is item ids, statuses and counts only. The workflow reads the prompts from `smoke/prompts-*.json`.
"""
from __future__ import annotations

import json
import random
import re
import secrets
import shlex
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path

from . import config, m2, m2draw, m2items, m2pool, m2prompts, m2tool, search
from .search import EPMC, Call, _q, clean_title, norm_id

WINDOW = ("2012-01-01", "2015-12-31")
SEED = "conjecture-check M2 smoke 2026-12-21"
N_ITEMS = 2
# Smoke targets are fixed, not drawn: the secret and the real items do not exist before the draw.
# Item 1 has 2 methods and no shared reference; item 2 has 3 methods and one shared reference, so
# both branches of the writer's task and of item-check run.
TARGETS = ({"organisms": 2, "data_inputs": 2, "references": 3, "methods": 2, "key_numbers": 2},
           {"organisms": 2, "data_inputs": 2, "references": 3, "methods": 3, "key_numbers": 2})
SHARED = (False, True)


def sdir() -> Path:
    p = search.private_dir() / "smoke"
    p.mkdir(parents=True, exist_ok=True)
    return p


def smoke_call(purpose: str = "m2-smoke") -> Call:
    return Call(cache_dir=sdir() / "cache", url_cache=True, log_path=sdir() / "fetch-smoke.jsonl", purpose=purpose)


def _load(name: str, default=None):
    f = sdir() / name
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else default


def _save(name: str, obj) -> Path:
    f = sdir() / name
    f.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return f


def item_ids() -> list[str]:
    return [f"S{i:02d}" for i in range(1, N_ITEMS + 1)]


# ---------------------------------------------------------------- sources

def source_query() -> str:
    return (f"({m2pool.Q_POOL}) AND FIRST_PDATE:[{WINDOW[0]} TO {WINDOW[1]}] AND OPEN_ACCESS:y AND IN_EPMC:y "
            "AND SRC:MED")


# The pilot's eligibility judges (3.5) drop resource and method papers that report no biological
# finding; the smoke draw has no judges, so a title filter does it, applied after the seeded order is
# fixed. Added after the first draws gave a database, a software tool and an assembly method (the
# earlier draws are kept as sources-draw1.json to sources-draw3.json).
RESOURCE_WORDS = re.compile(
    r"\b(?:databases?|tools?|toolkits?|software|servers?|web|webservers?|packages?|pipelines?|resources?|"
    r"portals?|browsers?|platforms?|atlas|user-friendly|updated?|assembl\w*|algorithms?|methods?|"
    r"approach(?:es)?|frameworks?|programs?|annotation)\b", re.I)
ACRONYM_HEAD = re.compile(r"^\s*[A-Za-z0-9.-]*[A-Z][A-Za-z0-9.-]*[A-Z][A-Za-z0-9.-]*(?:\s+\d+(?:\.\d+)*)?\s*:")


def resource_title(title: str | None) -> bool:
    """A database, tool or method title: a listed word, or a name with two capitals before a colon
    ('DivStat:', 'RECORD:', 'DoriC 5.0:'). The name test is case-sensitive."""
    t = clean_title(title)
    return bool(RESOURCE_WORDS.search(t) or ACRONYM_HEAD.search(t))


def eligible(recs: list[dict]) -> list[dict]:
    """The pool's record, publication-type and screen filters, then the smoke seed's order."""
    keep = [r for r in recs if m2pool.record_problem(r, WINDOW) is None and r.get("pmid") and m2pool.screen_clear(r)]
    keep.sort(key=lambda r: str(r.get("pmid")))
    random.Random(SEED).shuffle(keep)
    return keep


def first_public(vs: dict) -> str | None:
    ds = [v.get("first_public") for v in vs.get("versions") or [] if v.get("first_public")]
    return min(ds) if ds else None


def draw_sources(call: Call, n: int = N_ITEMS, skip: set[str] = frozenset()) -> tuple[list[dict], dict]:
    """The first n eligible records in the seeded order. `skip` (PMIDs the coordinator set aside under
    the biosafety rule, kept privately as smoke/skip.json) is applied after the order is fixed, so a
    skip moves the draw to the next record without reshuffling."""
    d = call.json(EPMC + "search?" + _q({"query": source_query(), "format": "json", "pageSize": 200,
                                         "resultType": "core"}))
    recs = (d.get("resultList") or {}).get("result") or []
    keep = eligible(recs)
    chosen, skipped = [], Counter()
    for r in keep:
        if len(chosen) == n:
            break
        if resource_title(r.get("title")):
            skipped["resource_title"] += 1
            continue
        if str(r.get("pmid")) in skip:
            skipped["set_aside"] += 1
            continue
        vs = m2pool.version_set(call, r)
        if any(x >= search.CUTOFF for v in vs["versions"] for x in v.get("posted") or []):
            skipped["version_after_cutoff"] += 1
            continue
        chosen.append({"source": norm_id(f"pmid:{r['pmid']}"), "ids": vs["ids"], "first_public": first_public(vs),
                       "title": clean_title(r.get("title")), "title_keys": vs.get("title_keys") or []})
    info = {"hit_count": int(d.get("hitCount") or 0), "fetched": len(recs), "eligible": len(keep),
            "chosen": len(chosen), "skipped": dict(skipped)}
    return chosen, info


def smoke_needles() -> list[dict]:
    """The smoke sources' identifiers and titles, compiled like the key's needles (protocol 5.4)."""
    vals: list[tuple[str, str]] = []
    for s in _load("sources.json", []):
        for i in s["ids"]:
            kind, _, v = i.partition(":")
            vals.append((kind if kind in ("pmid", "pmcid", "doi", "ppr") else "id", v))
        if s.get("title"):
            vals.append(("title", s["title"]))
    return m2.compile_needles(vals)


# ---------------------------------------------------------------- writers and checkers

def setup_writers() -> dict:
    srcs = _load("sources.json") or []
    if not srcs:
        raise SystemExit("run the sources step first")
    setup = _load("setup.json", {})
    prompts = []
    for i, (iid, s) in enumerate(zip(item_ids(), srcs)):
        wa, ca = f"{iid}-W", f"{iid}-C"
        wt = m2items.issue_token("writer", wa, source=s["source"], source_versions=s["ids"],
                                 source_first_public=s["first_public"] or "", shared_reference=SHARED[i])
        wtext = m2prompts.writer_task_text(s["source"], TARGETS[i], None, SHARED[i])
        wsha = m2prompts.write_task(wt, "writer", wtext, targets=TARGETS[i], kind="control", change=None)
        ct = m2items.issue_token("checker", ca, item=wa, source=s["source"])
        csha = m2prompts.write_task(ct, "checker", m2prompts.checker_task_text(s["source"], None), kind="control",
                                    change=None)
        wp, cp = m2prompts.render("writer", wt), m2prompts.render("checker", ct)
        for t in (wt, ct):
            search.work_dir(t).mkdir(parents=True, exist_ok=True)
        setup[iid] = {"writer": {"token": wt, "audit": wa, "prompt_sha256": m2prompts.sha(wp), "task_sha256": wsha},
                      "checker": {"token": ct, "audit": ca, "prompt_sha256": m2prompts.sha(cp), "task_sha256": csha}}
        prompts.append({"item": iid, "writer": wp, "checker": cp})
    _save("setup.json", setup)
    _save("prompts-pre.json", prompts)
    return {"items": [p["item"] for p in prompts], "agents": 2 * len(prompts)}


def setup_rechecker(iid: str) -> dict:
    """A fresh checker for one item, with a new token and the next attempt number (the earlier
    attempt stays in setup.json as checker_attemptN). Used when a checker could not submit its gate
    because of a tool fault, not because of the item."""
    setup = _load("setup.json", {})
    s = setup[iid]
    old = s["checker"]
    attempt = int(search.resolve_token(old["token"]).get("attempt", 1)) + 1
    src = search.resolve_token(old["token"])["source"]
    ct = m2items.issue_token("checker", old["audit"], item=s["writer"]["audit"], source=src, attempt=attempt)
    csha = m2prompts.write_task(ct, "checker", m2prompts.checker_task_text(src, None), kind="control", change=None)
    cp = m2prompts.render("checker", ct)
    search.work_dir(ct).mkdir(parents=True, exist_ok=True)
    s[f"checker_attempt{attempt - 1}"] = old
    s["checker"] = {"token": ct, "audit": old["audit"], "attempt": attempt, "prompt_sha256": m2prompts.sha(cp),
                    "task_sha256": csha}
    _save("setup.json", setup)
    _save(f"prompts-recheck-{iid}-a{attempt}.json", [{"item": iid, "checker": cp}])
    return {"item": iid, "attempt": attempt}


# ---------------------------------------------------------------- final items

def gate_of(checker_token: str) -> dict | None:
    key = search.resolve_token(checker_token).get("key")
    f = search.private_dir() / "gates" / f"{key}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def build_item(raw: dict, call: Call | None) -> tuple[dict, list[str], str]:
    """(final item, format errors, screen decision): the canonical form with a fresh nonce and the
    taxon's exact NCBI lineage (null when the name does not resolve exactly, protocol 4.1)."""
    item = dict(raw, nonce=secrets.token_hex(16))
    taxon = (item.get("slots") or {}).get("taxon")
    tid = m2draw.taxon_id(taxon, call) if taxon else None
    item["lineage"] = (m2draw.fetch_lineage(call, tid) if (tid and call is not None) else None) or None
    item = m2.canonicalise(item)
    return item, m2.check_item_format(item), m2draw.screen_item(item)


def finalise(call: Call | None = None) -> list[dict]:
    setup = _load("setup.json", {})
    out = []
    for iid, s in sorted(setup.items()):
        wf = search.private_dir() / "written" / f"{s['writer']['audit']}.json"
        row = {"item": iid}
        if not wf.exists():
            out.append(dict(row, ok=False, why="no submitted draft"))
            continue
        g = gate_of(s["checker"]["token"])
        if not g or g.get("gate_check") != "passed" or g.get("verdict") != "close":
            out.append(dict(row, ok=False, why="no passed gate"))
            continue
        item, errs, decision = build_item(json.loads(wf.read_text(encoding="utf-8")), call or smoke_call())
        if errs or decision != "clear":
            out.append(dict(row, ok=False, format_errors=len(errs), screen_clear=decision == "clear"))
            continue
        sha = m2items.write_item(iid, item)
        s["item_sha256"] = sha
        out.append(dict(row, ok=True, sha256=sha, lineage=bool(item["lineage"]), methods=len(item["methods"]),
                        organisms=len(item["organisms"]), data_inputs=len(item["data_inputs"]),
                        references=len(item["references"])))
    _save("setup.json", setup)
    return out


# ---------------------------------------------------------------- auditors

def setup_auditors() -> dict:
    setup = _load("setup.json", {})
    prompts = []
    for iid, s in sorted(setup.items()):
        if not (config.DATA / "m2" / "items" / f"{iid}.json").exists():
            continue
        at = m2items.issue_token("auditor", f"{iid}-A", item=iid)
        ap = m2prompts.render("auditor", at)
        search.work_dir(at).mkdir(parents=True, exist_ok=True)
        s["auditor"] = {"token": at, "audit": f"{iid}-A", "prompt_sha256": m2prompts.sha(ap)}
        prompts.append({"item": iid, "auditor": ap})
    _save("setup.json", setup)
    _save("prompts-audit.json", prompts)
    return {"items": [p["item"] for p in prompts], "agents": len(prompts)}


def setup_reauditor(iid: str) -> dict:
    """A fresh auditor for one finalised item, with a new token and the next attempt number. The
    earlier attempt stays in setup.json as auditor_attemptN, and its verification file is kept under
    the same suffix. Used to rerun the transcript scan after a change to the agents' context."""
    setup = _load("setup.json", {})
    s = setup[iid]
    old = s["auditor"]
    attempt = int(search.resolve_token(old["token"]).get("attempt", 1)) + 1
    at = m2items.issue_token("auditor", old["audit"], item=iid, attempt=attempt)
    ap = m2prompts.render("auditor", at)
    search.work_dir(at).mkdir(parents=True, exist_ok=True)
    s[f"auditor_attempt{attempt - 1}"] = old
    s["auditor"] = {"token": at, "audit": old["audit"], "attempt": attempt, "prompt_sha256": m2prompts.sha(ap)}
    vf = sdir() / f"verify-{iid}.json"
    if vf.exists():
        vf.replace(sdir() / f"verify-{iid}-a{attempt - 1}.json")
    _save("setup.json", setup)
    _save(f"prompts-reaudit-{iid}-a{attempt}.json", [{"item": iid, "auditor": ap}])
    return {"item": iid, "attempt": attempt}


# ---------------------------------------------------------------- script verification (protocol 7 step 1)

def audit_call(audit: str) -> Call:
    return Call(cache_dir=config.DATA / "m2" / "cache", url_cache=True,
                log_path=config.DATA / "m2" / "logs" / "fetch-audit.jsonl", purpose=f"m2:script-verify:{audit}",
                epmc_attempts=2)


def quote_checks(receipt: dict, locate) -> list[dict]:
    """locate(work, quote) for every quote of every close or related work: (rating, quote) -> status."""
    out = []
    for ri, r in enumerate(receipt.get("ratings") or []):
        if not isinstance(r, dict) or r.get("rating") not in ("close", "related"):
            continue
        for qi, q in enumerate(r.get("quotes") or [], 1):
            res = locate(r.get("version") or r.get("work"), (q or {}).get("text", ""))
            out.append({"rating_index": ri, "quote_index": qi, "status": res.get("status"),
                        "where": str(res.get("where") or "").split(":")[0] or None})
    return out


def verify() -> list[dict]:
    setup = _load("setup.json", {})
    out = []
    for iid, s in sorted(setup.items()):
        a = s.get("auditor")
        if not a:
            continue
        ctx = m2tool.load_ctx(a["token"])
        rf = config.DATA / "m2" / "receipts" / f"{ctx.k}.json"
        if not rf.exists():
            out.append({"item": iid, "receipt": False})
            continue
        receipt = json.loads(rf.read_text(encoding="utf-8"))
        log, st = m2tool.read_log(ctx), m2tool.read_state(ctx)
        wh = m2tool.withheld_ids(log, st)
        call = audit_call(ctx.audit)
        checks = quote_checks(receipt, lambda w, q: m2tool.locate_quote(ctx, call, w, q, wh))
        rc = [r for r in log if r.get("cmd") == "receipt-check"]
        row = {"item": iid, "receipt": True, "label": receipt.get("label"), "stopped_by": receipt.get("stopped_by"),
               "ratings": dict(Counter(r.get("rating") for r in receipt.get("ratings") or [])),
               "quotes_checked": len(checks), "quote_status": dict(Counter(c["status"] for c in checks)),
               "verifier_questions": len(m2prompts.verifier_questions(receipt)),
               "receipt_checks_run": len(rc), "receipt_checks_failed": sum(1 for r in rc if r.get("errors")),
               "route_status": receipt.get("route_status"), "stop_rule": receipt.get("stop_rule"),
               "effort": receipt.get("effort"), "counts": m2tool.counts(log),
               "openalex_calls": sum(1 for r in log if r.get("route") == "R3" and not r.get("busy")
                                     and r.get("route_status") != "skipped_budget" and not r.get("refused")),
               "busy_calls": sum(1 for r in log if r.get("busy")),
               "refused_calls": sum(1 for r in log if r.get("refused"))}
        row["openalex_cost_usd"] = round(row["openalex_calls"] * m2tool.OPENALEX_COST, 4)
        _save(f"verify-{iid}.json", dict(row, checks=checks))
        out.append(row)
    return out


# ---------------------------------------------------------------- transcripts (protocol 13.1 checks)

def _records(path: Path) -> list[dict]:
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _ts(s: str | None) -> datetime | None:
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None


def tool_command(cmd: str) -> str | None:
    """The tool command in an allowed Bash call (the word after the token)."""
    try:
        w = shlex.split(cmd or "")
    except ValueError:
        return None
    if "--token" in w:
        i = w.index("--token")
        return w[i + 2] if len(w) > i + 2 else None
    return None


def _owner_relay(r: dict) -> bool:
    if r.get("type") == "attachment" and (r.get("attachment") or {}).get("type") == "queued_command":
        return True
    msg = r.get("message") or {}
    c = msg.get("content")
    texts = [c] if isinstance(c, str) else [x.get("text", "") for x in c or [] if isinstance(x, dict)]
    return msg.get("role") == "user" and any(m2._opening_kind(x) == "request" for x in texts)


def transcript_stats(path: Path) -> dict:
    """Tool calls (by tool and by tool command), minutes from the agent's start to its last record,
    and token usage summed once per API message. Transcript records that copy the API request are
    skipped. A workflow agent's relay of the owner's message (and its queued-command record) carries
    the time the owner sent it, which can be minutes before the agent started, so it is not timed."""
    recs = [r for r in _records(path) if not m2._is_copy(r)]
    times = [t for t in (_ts(r.get("timestamp")) for r in recs if not _owner_relay(r)) if t]
    seen_calls, seen_msgs = set(), set()
    tools, cmds, models = Counter(), Counter(), Counter()
    usage = Counter()
    for r in recs:
        msg = r.get("message") or {}
        if msg.get("role") != "assistant":
            continue
        mid = msg.get("id")
        if mid and mid not in seen_msgs:
            seen_msgs.add(mid)
            for k, v in (msg.get("usage") or {}).items():
                if isinstance(v, int):
                    usage[k] += v
            if msg.get("model"):
                models[msg["model"]] += 1
        for c in msg.get("content") or []:
            if not isinstance(c, dict) or c.get("type") != "tool_use":
                continue
            if c.get("id") in seen_calls:
                continue
            seen_calls.add(c.get("id"))
            tools[c.get("name")] += 1
            if c.get("name") == "Bash":
                cmds[tool_command((c.get("input") or {}).get("command", "")) or "?"] += 1
    return {"minutes": round((max(times) - min(times)).total_seconds() / 60, 1) if times else None,
            "tool_calls": dict(tools), "tool_commands": dict(cmds), "api_messages": len(seen_msgs),
            "usage": dict(usage), "models": dict(models)}


def opening_text(path: Path) -> str:
    """Every user message before the agent's first reply: for a workflow agent, the harness's relay of
    the owner's message and the computed task (m2.WF_REQUEST, m2.WF_TASK)."""
    out = []
    for r in _records(path):
        if m2._is_copy(r):
            continue
        msg = r.get("message") or {}
        if msg.get("role") == "assistant":
            break
        if msg.get("role") == "user":
            out += [b.get("text", "") for b in m2._blocks(r) if b.get("type") == "text"]
    return "\n".join(out)


def agents_by_token(run_dirs: list[Path], tokens: dict[str, tuple]) -> dict[str, list[Path]]:
    """token -> transcripts whose first user message carries that token (and no other known token)."""
    out: dict[str, list[Path]] = {}
    for d in run_dirs:
        for f in sorted(Path(d).glob("agent-*.jsonl")):
            first = opening_text(f)
            have = [t for t in tokens if t in first]
            if len(have) == 1:
                out.setdefault(have[0], []).append(f)
    return out


def sent_prompts() -> dict[str, str]:
    """token -> the prompt text the workflow sent, from the saved prompts-*.json files (a template
    edited after a run would otherwise re-render differently)."""
    out = {}
    for f in sorted(sdir().glob("prompts-*.json")):
        for p in json.loads(f.read_text(encoding="utf-8")):
            for role, text in p.items():
                if role != "item":
                    m = m2prompts.TOKEN_RE.search(text)
                    if m:
                        out[m.group(0)] = text
    return out


def redact(obj, tokens: list[str]):
    s = json.dumps(obj, ensure_ascii=False)
    for t in tokens:
        s = s.replace(t, "<TOKEN>")
    return json.loads(s)


def scan(run_dirs: list[Path], guard_log: list[dict] | None = None, bindings: dict | None = None) -> list[dict]:
    setup = _load("setup.json", {})
    tokens = {a["token"]: (iid, slot, a) for iid, s in setup.items() for slot, a in s.items()
              if isinstance(a, dict) and "token" in a}
    glog = guard_log if guard_log is not None else m2.read_guard_log()
    if bindings is None:
        bf = config.STATE / "m2" / "guard-bindings.json"
        bindings = json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else {}
    needles = m2.key_needles() + smoke_needles()
    found = agents_by_token(run_dirs, tokens)
    sent = sent_prompts()
    rows = []
    for tok, (iid, slot, a) in sorted(tokens.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        paths = found.get(tok) or []
        role = re.sub(r"_attempt\d+$", "", slot)          # an earlier attempt keeps its role's prompt
        row = {"item": iid, "role": role, "attempt": int(search.resolve_token(tok).get("attempt", 1)),
               "transcripts": len(paths)}
        if len(paths) != 1:
            rows.append(row)
            continue
        f = paths[0]
        aid = f.stem[len("agent-"):]
        prompt = sent.get(tok) or m2prompts.render(role, tok)
        row["prompt_matches_setup"] = m2prompts.sha(prompt) == a.get("prompt_sha256")
        res = m2.scan_transcript(f, tok, glog, aid, first_prompt=prompt, needles=needles)
        bound = sorted(v == tok for k, v in bindings.items() if k.endswith(":" + aid))
        mine = [g for g in glog if g.get("agent_id") == aid]
        row.update({"agent_id_present": bool(aid), "agent_id": aid, "guard_lines": len(mine),
                    "guard_denied": sum(1 for g in mine if g.get("allowed") is False),
                    "bound_to_own_token": bound == [True],
                    "valid": res["valid"], "tool_calls_scanned": res["tool_calls"],
                    "blocked": len(res["blocked"]), "executed": len(res["executed"]),
                    "unlogged": res["allowed_calls_not_in_guard_log"], "guard_seen": res["guard_seen"],
                    "context": res["context"], **transcript_stats(f)})
        rows.append(row)
    ids = [r["agent_id"] for r in rows if r.get("agent_id")]
    for r in rows:
        r["agent_id_distinct"] = bool(r.get("agent_id")) and ids.count(r["agent_id"]) == 1
        r.pop("agent_id", None)                  # internal ids stay out of the saved and printed rows
    return redact(rows, list(tokens))


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    step = argv[0] if argv else ""
    if step == "sources":
        if _load("sources.json"):
            print(json.dumps({"already_drawn": len(_load("sources.json"))}))
            return 0
        chosen, info = draw_sources(smoke_call(), skip=set(_load("skip.json", [])))
        _save("sources.json", chosen)
        print(json.dumps(info, sort_keys=True))
        return 0 if len(chosen) == N_ITEMS else 1
    if step == "writers":
        print(json.dumps(setup_writers()))
        return 0
    if step == "recheck" and len(argv) == 2:
        print(json.dumps(setup_rechecker(argv[1])))
        return 0
    if step == "reaudit" and len(argv) == 2:
        print(json.dumps(setup_reauditor(argv[1])))
        return 0
    if step == "finalise":
        rows = finalise()
        print(json.dumps(rows, indent=1))
        return 0 if all(r["ok"] for r in rows) else 1
    if step == "auditors":
        print(json.dumps(setup_auditors()))
        return 0
    if step == "verify":
        rows = verify()
        _save("verify.json", rows)
        print(json.dumps([{k: r.get(k) for k in ("item", "receipt", "label", "quotes_checked", "quote_status",
                                                  "receipt_checks_run", "receipt_checks_failed")} for r in rows],
                         indent=1))
        return 0
    if step == "scan":
        if len(argv) < 2:
            print("usage: scan RUN_DIR [RUN_DIR ...]")
            return 2
        rows = scan([Path(x) for x in argv[1:]])
        _save("scan.json", rows)
        print(json.dumps(rows, indent=1))
        return 0 if all(r.get("valid") for r in rows) else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
