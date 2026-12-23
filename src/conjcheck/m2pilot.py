"""M2 pilot runner (protocol 3-5): every step from the secret to the spotter test.

Steps, run as `python -I -X utf8 -m conjcheck.m2pilot <step>`. Each prints counts and statuses only;
identifiers, titles, tokens, prompts and answers stay in the private folder (`pilot/`).
  secret            make the secret once and print its SHA-256 (committed before any draw, 3.0)
  real              draw the real entries in order: references, lineage, build, screen (3.1, 4.2)
  pool S N          snapshot and filter the next N windows of stratum S, in seeded order (3.3, 3.4);
                    after an extension, the next N windows' later batches
  extend S          amendment A1: if stratum S's walk has run out, one more candidate batch per window
  judges            two judge tokens for every window with candidates and no judgement yet (3.5)
  select            select both strata's sources and draw their roles (3.3 steps 5-6, 3.2)
  realjudges        two judge tokens over the built real items (3.1 step 4; a count report)
  writers           a writer and a checker per selected source: the faithful restatement (4.3)
  rerun             amendment A3: replace agents stopped by a fault of ours, not of the item
  rewrite BUILD     a fresh writer and checker after a failed check, once (4.5)
  negatives         the changed slot of each negative with a passed restatement, and a second
                    writer and checker for the change (4.4)
  e5judges          two judge tokens over the changed items (E5 only, 4.4)
  replace BUILD     drop a written build and take the next accepted source of its stratum (3.6)
  restyle           amendment A7: a writer and a checker per scored written item, for style and references
  finalise          final items, feature report, null lineages, names, key and needles (4.1, 5.1)
  spotters          three spotters over the 40 items and three over the 25 written ones (5.3)
  spotscore         the spotter scores and the trigger (5.3)
  status            every build's state, as counts
  check             the screen check and, once frozen, the code-hash check (run before every stage)
  archive           move finished pre-audit agents' work folders into the private folder (4.5)
  workflow STAGE F  run `check`, then write the workflow script for one stage's agents to file F
  answers STAGE F   read a finished workflow's output file and store its answers
  scan RUN_DIR...   transcript and context scans of every registered agent found in the run dirs

Negatives are written in two phases (4.4): a writer restates the source as for a control and a
checker passes it, gate included; the changed slot is then drawn from that checked restatement
(`m2items.change_slot`, which needs to know whether it has a direction and an exact lineage), and a
fresh writer makes the one change, with the restatement in its task text.
"""
from __future__ import annotations

import json
import secrets
import shutil
import sys
from collections import Counter
from pathlib import Path

from . import config, m2, m2draw, m2items, m2pool, m2prompts, m2smoke, m2tool, search
from .search import Call, norm_id

STAGE_ROLES = ("judge", "writer", "checker", "spotter", "auditor", "verifier", "adjudicator")
CONCURRENCY = {"judge": 12, "spotter": 6, "writer": 7, "checker": 7, "auditor": 7, "verifier": 7,
               "adjudicator": 7}
SPOTTER_PICKS = {"main": 15, "altered": 10}


# ---------------------------------------------------------------- private state

def pdir(*parts: str) -> Path:
    p = m2draw.private().joinpath("pilot", *parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def _load(name: str, default=None):
    f = pdir() / name
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else default


def _save(name: str, obj) -> Path:
    f = pdir() / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    return f


def pre_call(purpose: str) -> Call:
    """Private fetch log and cache for the pre-audit scripts (3.0)."""
    return Call(cache_dir=m2draw.private() / "cache", url_cache=True, log_path=m2draw.private() / "fetch-pre.jsonl",
                purpose=purpose)


def judge_prompt_sha() -> str:
    """The judge prompt's hash that keys every saved judgement (3.3 step 4)."""
    return m2prompts.sha(m2prompts.template("judge"))


# ---------------------------------------------------------------- agent registry, workflows, answers

def agents() -> dict:
    return _load("agents.json", {})


def _new_key(prefix: str, width: int = 3) -> str:
    have = [k for k in agents() if k.startswith(prefix) and k[len(prefix):].isdigit()]
    return f"{prefix}{len(have) + 1:0{width}d}"


def next_stage(name: str) -> str:
    have = {a["stage"] for a in agents().values()}
    i = 1
    while f"{name}-{i:02d}" in have or (pdir() / f"prompts-{name}-{i:02d}.json").exists():
        i += 1
    return f"{name}-{i:02d}"


def register(stage: str, key: str, role: str, token: str, task_sha: str | None = None, **meta) -> dict:
    """Record one agent (its token, rendered prompt hash and task hash) and save its prompt for the
    stage's workflow. Every rendered prompt and task text is hashed into the run log (5.4)."""
    if role not in STAGE_ROLES:
        raise ValueError(f"unknown role {role}")
    ag = agents()
    if key in ag:
        raise ValueError(f"agent key {key} already used")
    prompt = m2prompts.render(role, token)
    search.work_dir(token).mkdir(parents=True, exist_ok=True)
    rec = {"stage": stage, "role": role, "token": token, "prompt_sha256": m2prompts.sha(prompt),
           "task_sha256": task_sha, "state": "issued", **meta}
    ag[key] = rec
    _save("agents.json", ag)
    pf = f"prompts-{stage}.json"
    ps = _load(pf, [])
    ps.append({"key": key, "role": role, "prompt": prompt})
    _save(pf, ps)
    return rec


def schema_for(role: str) -> dict:
    if role == "judge":
        return m2pool.JUDGE_SCHEMA
    if role == "spotter":
        return m2prompts.SPOTTER_SCHEMA
    return m2prompts.SCHEMAS[role]


def workflow_script(stage: str) -> str:
    """A workflow script that starts the stage's agents (each an `m2-agent` with its committed
    output schema) and returns [{key, answer}]. Agents run in chains (amendment A2): a checker
    registered with its writer runs after that writer, and only if the writer submitted; every other
    agent is a chain of one. At most CONCURRENCY chains of the stage's roles run at a time."""
    ps = _load(f"prompts-{stage}.json", [])
    if not ps:
        raise ValueError(f"no prompts for stage {stage}")
    ag = agents()
    roles = sorted({p["role"] for p in ps})
    keys = {p["key"] for p in ps}
    items = []
    for p in ps:
        after = ag.get(p["key"], {}).get("writer") if p["role"] == "checker" else None
        items.append({"key": p["key"], "role": p["role"], "prompt": p["prompt"],
                      "after": after if after in keys else None})
    data = {"items": items, "schemas": {r: schema_for(r) for r in roles},
            "limit": min(CONCURRENCY[r] for r in roles)}
    return ("export const meta = {\n"
            f"  name: 'm2-{stage}',\n"
            f"  description: 'M2 stage {stage}: {len(ps)} confined agents ({', '.join(roles)})',\n"
            f"  phases: [{{title: '{stage}'}}],\n"
            "}\n"
            f"const A = {json.dumps(data, ensure_ascii=False)}\n"
            "const out = A.items.map(it => ({key: it.key, answer: null}))\n"
            "const head = {}\n"
            "const chains = []\n"
            "A.items.forEach((it, k) => {\n"
            "  if (it.after && head[it.after] !== undefined) { chains[head[it.after]].push(k) }\n"
            "  else { head[it.key] = chains.length; chains.push([k]) }\n"
            "})\n"
            "let next = 0\n"
            "async function worker() {\n"
            "  while (next < chains.length) {\n"
            "    const chain = chains[next++]\n"
            "    let prev = null\n"
            "    for (const k of chain) {\n"
            "      const it = A.items[k]\n"
            "      if (prev !== null && !(out[prev].answer && out[prev].answer.status === 'submitted')) break\n"
            "      try {\n"
            f"        out[k].answer = await agent(it.prompt, {{label: it.key, phase: '{stage}', agentType: 'm2-agent', "
            "schema: A.schemas[it.role]})\n"
            "      } catch (e) { out[k].answer = null }\n"
            "      prev = k\n"
            "    }\n"
            "  }\n"
            "}\n"
            "await Promise.all(Array.from({length: Math.min(A.limit, chains.length)}, () => worker()))\n"
            "return out\n")


def stage_check() -> dict:
    """Before every agent stage (3.1, 6.1): the saved screen is current and skips no drawn real entry,
    and, once frozen, the code, prompts and agent definition match the frozen hash."""
    from . import m2run
    real = _load("real.json") or {}
    sc = m2run.screen_check(real.get("numbers") or [], real.get("info"))
    problems = list(sc["problems"])
    fz = _load("freeze.json")
    if fz and m2run.code_sha() != fz.get("code_sha256"):
        problems.append("code, prompts or agent definition changed since the freeze or the last amendment")
    return {"problems": problems, "now_skipped": len(sc["now_skipped"])}


def archive_step() -> dict:
    """4.5: when a pre-audit agent has finished, its work folder moves into the private folder."""
    from .m2tool import PRE_ROLES
    ag = agents()
    n = 0
    for k, a in ag.items():
        if a["role"] not in PRE_ROLES or a["state"] == "issued" or a.get("archived"):
            continue
        src = search.work_dir(a["token"])
        if src.exists():
            dst = pdir("work") / k
            if dst.exists():
                raise ValueError(f"{k}: archive folder already exists")
            src.replace(dst)
        a["archived"] = True
        n += 1
    _save("agents.json", ag)
    return {"archived": n}


def read_output(path: Path) -> list[dict]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    res = d.get("result", d) if isinstance(d, dict) else d
    return [r for r in res or [] if isinstance(r, dict) and r.get("key")]


def store_answers(stage: str, results: list[dict]) -> dict:
    """Save each agent's answer and state; judge answers on windows become judgement files."""
    ag = agents()
    out = Counter()
    for r in results:
        key, ans = r["key"], r.get("answer")
        a = ag.get(key)
        if not a or a["stage"] != stage:
            out["unknown_key"] += 1
            continue
        a["answer"] = ans
        ok = isinstance(ans, dict) and ans.get("status", ans.get("verdict")) not in (None, "venv_python_failed")
        a["state"] = "answered" if ok else "failed"
        out[a["state"]] += 1
        if ok and a["role"] == "judge" and a.get("task_kind") == "window":
            b = a.get("batch", 1)
            cands = m2pool.load_candidates(a["stratum"], a["window"], b)
            try:
                m2pool.save_judgement(a["stratum"], a["window"], a["slot"], judge_prompt_sha(), ans.get("answers") or [],
                                      cands, b)
            except ValueError as e:
                a["state"] = "failed"
                a["error"] = str(e)[:200]
                out["answered"] -= 1
                out["failed"] += 1
    for a in ag.values():
        if a["stage"] == stage and a["state"] == "issued":
            a["state"] = "failed"
            a["error"] = "no answer in the workflow output"
            out["failed"] += 1
    _save("agents.json", ag)
    return dict(out)


def answer_of(key: str | None) -> dict | None:
    a = agents().get(key or "")
    return a.get("answer") if a and a.get("state") == "answered" else None


# ---------------------------------------------------------------- secret and real entries (3.0, 3.1, 4.2)

def secret_step() -> dict:
    sha = m2draw.make_secret()
    if not any(r.get("event") == "secret" for r in _draw_log()):
        m2draw.draw_log("secret", sha256=sha)
    return {"secret_sha256": sha}


def _draw_log() -> list[dict]:
    f = m2draw.private() / "draw.jsonl"
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines()] if f.exists() else []


def exact_lineage(name: str | None, call: Call) -> list[dict] | None:
    tid = m2draw.taxon_id(name, call) if name else None
    return (m2draw.fetch_lineage(call, tid) if tid else None) or None


def real_step(call: Call | None = None) -> dict:
    """The first 15 buildable, screen-clear entries of the seeded permutation; any other is replaced
    by the next number in order (3.1, 3.6). Built items wait in `pilot/built/` until naming."""
    st = _load("real.json")
    if st:
        return {"already_drawn": len(st["numbers"])}
    order, info = m2draw.real_draw()
    call = call or pre_call("m2-real")
    built, replaced, refstats = [], Counter(), {}
    pos = 0
    while len(built) < m2draw.REAL_N and pos < len(order):
        n = order[pos]
        pos += 1
        try:
            refs, rs = m2draw.resolve_references(n, call)
            probe = m2draw.build_real_item(n, references=refs)
            item = m2draw.build_real_item(n, references=refs, nonce=probe["nonce"],
                                          lineage=exact_lineage(probe["slots"].get("taxon"), call))
        except m2draw.NotBuildable:
            replaced["not_buildable"] += 1
            continue
        if m2draw.screen_item(item) != "clear":
            replaced["screen"] += 1
            continue
        _save(f"built/real-{n}.json", item)
        built.append(n)
        refstats[str(n)] = rs
    m2draw.draw_log("real", numbers=built, next_position=pos, replaced=dict(replaced), **info)
    _save("real.json", {"numbers": built, "next_position": pos, "replaced": dict(replaced), "info": info,
                        "references": refstats})
    return {"drawn": len(built), "replaced": dict(replaced), "eligible": info.get("eligible"),
            "references_resolved": sum(r["resolved"] for r in refstats.values()),
            "references_unresolved": sum(r["unresolved"] for r in refstats.values())}


def real_items() -> dict[str, dict]:
    st = _load("real.json") or {"numbers": []}
    return {f"real-{n}": json.loads((pdir("built") / f"real-{n}.json").read_text(encoding="utf-8"))
            for n in st["numbers"]}


# ---------------------------------------------------------------- pool, judges, selection (3.2-3.5)

def pool_step(stratum: str, n: int, call: Call | None = None) -> dict:
    """Snapshot and filter the next n windows, in seeded order, that have no candidates file. A failed
    version lookup leaves the window without one; it is retried on the next call. After an extension
    (amendment A1) the later batches are filtered the same way, window by window, in the same order."""
    call = call or m2pool.pool_call()
    done = failed = n_cands = 0
    nb = m2pool.n_batches(stratum)
    for b in range(1, nb + 1):
        for win in m2pool.windows(stratum):
            if done + failed >= n:
                break
            if m2pool.load_candidates(stratum, win[0], b) is not None:
                continue
            if b > 1 and m2pool.load_candidates(stratum, win[0], b - 1) is None:
                continue
            c = m2pool.candidates(call, stratum, win, batch=b)
            if c is None:
                failed += 1
                continue
            done += 1
            n_cands += len(c)
    have = sum(1 for w in m2pool.windows(stratum) if m2pool.load_candidates(stratum, w[0], nb) is not None)
    return {"stratum": stratum, "batch": nb, "windows_filtered": done, "windows_failed": failed, "candidates": n_cands,
            "windows_with_candidates_file": have, "windows_total": len(m2pool.windows(stratum))}


def extend_step(stratum: str) -> dict:
    """Amendment A1 (3.3 step 6): when the stratum's walk runs out (every window judged, every pass
    done) before its quota, or before a needed replacement, every window of the stratum gets one more
    batch of up to 8 candidates, the next ones in the same filtered order."""
    jsha = judge_prompt_sha()
    srcs = sources()
    if srcs:
        need = sum(1 for x in srcs if x["stratum"] == stratum) + 1
        taken = _walk_taken(stratum, srcs)
    else:
        need = m2pool.STRATA[stratum]["quota"]
        taken = _taken_real_refs()
        if stratum == "older":
            rc, _ = m2pool.select("recent", jsha, taken)
            taken |= {i for c in rc for i in c["versions"]["ids"]}
    chosen, st = m2pool.select(stratum, jsha, taken, quota=need)
    if st["stopped_at_unjudged"] or len(chosen) >= need:
        return {"extended": False, "why": "the walk has not run out", "found": len(chosen), "need": need,
                "stopped_at_unjudged": bool(st["stopped_at_unjudged"])}
    nb = m2pool.mark_extended(stratum, found=len(chosen), need=need, passes=st["passes"])
    return {"extended": True, "batches": nb, "found": len(chosen), "need": need}


def _pending(role: str, task_kind: str) -> dict:
    return {(a.get("stratum"), a.get("window"), a.get("slot"), a.get("batch", 1)): k for k, a in agents().items()
            if a["role"] == role and a.get("task_kind") == task_kind and a["state"] == "issued"}


def judges_step() -> dict:
    """Two judge tokens per window that has candidates and lacks a judgement for that slot."""
    stage = next_stage("judges")
    jsha = judge_prompt_sha()
    pending = _pending("judge", "window")
    n = 0
    for stratum in m2pool.STRATA:
        for b in range(1, m2pool.n_batches(stratum) + 1):
            for win in m2pool.windows(stratum):
                cands = m2pool.load_candidates(stratum, win[0], b)
                if not cands:
                    continue
                for slot in (1, 2):
                    if m2pool.judgement_file(stratum, win[0], slot, jsha, b).exists() or \
                            (stratum, win[0], slot, b) in pending:
                        continue
                    key = _new_key("J")
                    tok = m2items.issue_token("judge", key)
                    tsha = m2prompts.write_task(tok, "judge", m2pool.judge_task_text(cands))
                    meta = {"batch": b} if b > 1 else {}
                    register(stage, key, "judge", tok, tsha, task_kind="window", stratum=stratum, window=win[0],
                             slot=slot, **meta)
                    n += 1
    return {"stage": stage if n else None, "agents": n}


def _taken_real_refs() -> set[str]:
    out = set()
    for it in real_items().values():
        for r in it.get("references") or []:
            try:
                out.add(norm_id(r["id"]))
            except search.ToolError:
                continue
    return out


def source_id(epmc: str) -> str:
    src, _, ident = epmc.partition(":")
    return norm_id(("pmid:" if src == "MED" else "ppr:") + ident)


def _source_record(c: dict, role: str) -> dict:
    return {"epmc": c["epmc"], "source": source_id(c["epmc"]), "stratum": c["stratum"], "window": c["window"],
            "pass_no": c["pass_no"], "role": role, "title": c["title"], "first_public": m2smoke.first_public(c["versions"]),
            "versions": c["versions"]}


def _needles_for(s: dict) -> list[tuple[str, str]]:
    vals = []
    for i in s["versions"]["ids"]:
        kind, _, v = i.partition(":")
        vals.append((kind if kind in ("pmid", "pmcid", "doi", "ppr") else "id", v))
    if s.get("title"):
        vals.append(("title", s["title"]))
    return vals


def select_step() -> dict:
    """Both strata in turn (recent, then older), each sharing no version with the real items'
    resolved references or the sources already selected. Saved only when both quotas are full."""
    if _load("sources.json"):
        return {"already_selected": len(_load("sources.json"))}
    jsha = judge_prompt_sha()
    taken = _taken_real_refs()
    chosen_all, out = [], {}
    for stratum in ("recent", "older"):
        chosen, status = m2pool.select(stratum, jsha, taken)
        quota = m2pool.STRATA[stratum]["quota"]
        out[stratum] = {"selected": len(chosen), "quota": quota, "skipped_overlap": status["skipped_overlap"],
                        "second_pass": status["second_pass"], "stopped_at_unjudged": bool(status["stopped_at_unjudged"])}
        if len(chosen) < quota:
            return dict(out, complete=False)
        for c in chosen:
            taken |= set(c["versions"]["ids"])
        chosen_all.append((stratum, chosen))
    sources = []
    for stratum, chosen in chosen_all:
        roles = m2pool.assign_roles(stratum, chosen)
        sources += [_source_record(c, roles[c["epmc"]]) for c in chosen]
    _save("sources.json", sources)
    m2draw.add_needles([v for s in sources for v in _needles_for(s)])
    m2draw.draw_log("selected", **{k: {"selected": v["selected"], "skipped_overlap": v["skipped_overlap"],
                                       "second_pass": v["second_pass"]} for k, v in out.items()},
                    roles=dict(Counter(s["role"] for s in sources)))
    return dict(out, complete=True, roles=dict(Counter(s["role"] for s in sources)))


def item_judge_text(items: list[dict]) -> str:
    """The judges' view of built items (3.1 step 4, 4.4): claim, slots, methods and key numbers, with
    E3 read against the key numbers."""
    out = ["Answer E1 to E5 (yes or no) for every numbered text below. Give no reasons. For E3, the "
           "quantitative results are the key numbers.", ""]
    out += [f"{k}. {v}" for k, v in m2pool.E_TEXT.items()]
    for i, it in enumerate(items, 1):
        s = it.get("slots") or {}
        out += ["", f"--- Text {i} ---", f"Claim: {it.get('claim')}",
                "Slots: " + "; ".join(f"{k}: {s.get(k)}" for k in ("taxon", "entity", "phenomenon", "direction_or_number")),
                "Methods: " + "; ".join(it.get("methods") or []), "Key numbers:"]
        out += [f"  - {k}" for k in it.get("key_numbers") or []]
    return "\n".join(out)


def _item_judges(stage_name: str, task_kind: str, entries: list[tuple[str, dict]]) -> dict:
    if any(a.get("task_kind") == task_kind and a["state"] in ("issued", "answered")
           and a.get("covers") == [b for b, _ in entries] for a in agents().values()):
        return {"already_issued": True}
    stage = next_stage(stage_name)
    text = item_judge_text([it for _, it in entries])
    for slot in (1, 2):
        key = _new_key("J")
        tok = m2items.issue_token("judge", key)
        tsha = m2prompts.write_task(tok, "judge", text)
        register(stage, key, "judge", tok, tsha, task_kind=task_kind, slot=slot, covers=[b for b, _ in entries])
    return {"stage": stage, "agents": 2, "items": len(entries)}


def realjudges_step() -> dict:
    return _item_judges("realjudges", "real", sorted(real_items().items()))


def item_judge_results(task_kind: str) -> dict[str, list[dict]]:
    """build id -> the answers of each judge (latest answered agents covering it)."""
    out: dict[str, list[dict]] = {}
    for a in agents().values():
        if a.get("task_kind") != task_kind or a["state"] != "answered":
            continue
        by = {x.get("index"): x for x in (a["answer"] or {}).get("answers") or [] if isinstance(x, dict)}
        for i, b in enumerate(a["covers"], 1):
            if i in by:
                out.setdefault(b, []).append(by[i])
    return out


def realjudge_report() -> dict:
    res = item_judge_results("real")
    fail = sorted(b for b, js in res.items() if len(js) >= 2 and not all(all(j.get(k) for k in m2pool.E_KEYS) for j in js))
    return {"items_judged_by_both": sum(1 for js in res.values() if len(js) >= 2), "would_fail": len(fail),
            "over_limit": len(fail) > 3}


# ---------------------------------------------------------------- writers and checkers (4.3-4.5)

def sources() -> list[dict]:
    return _load("sources.json", [])


def builds() -> dict:
    return _load("builds.json", {})


def _writer(stage: str, s: dict, targets: dict, coin: bool, change: str | None, extra: str = "",
            text: str | None = None, fields: dict | None = None) -> str:
    key = _new_key("W")
    tok = m2items.issue_token("writer", key, source=s["source"], source_versions=s["versions"]["ids"],
                              source_first_public=s["first_public"] or "", shared_reference=coin)
    text = text or m2prompts.writer_task_text(s["source"], targets, change, coin) + extra      # text: a rerun (A3)
    tsha = m2prompts.write_task(tok, "writer", text, targets=targets, kind="negative" if change else "control",
                                change=change, **(fields or {}))
    register(stage, key, "writer", tok, tsha, build=f"written-{s['epmc']}")
    return key


def _checker(stage: str, s: dict, writer_key: str, change: str | None) -> str:
    key = _new_key("C")
    tok = m2items.issue_token("checker", key, item=writer_key, source=s["source"])
    tsha = m2prompts.write_task(tok, "checker", m2prompts.checker_task_text(s["source"], change),
                                kind="negative" if change else "control", change=change)
    register(stage, key, "checker", tok, tsha, build=f"written-{s['epmc']}", writer=writer_key)
    return key


def _start_build(stage: str, s: dict, real: list[dict]) -> dict:
    bid = f"written-{s['epmc']}"
    targets = m2items.draw_targets(s["epmc"], real)
    coin = m2items.shared_coin(s["epmc"])
    w = _writer(stage, s, targets, coin, None)
    c = _checker(stage, s, w, None)
    return {"build": bid, "source": s["epmc"], "role": s["role"], "stratum": s["stratum"], "targets": targets,
            "coin": coin, "attempts": [{"phase": "restate", "writer": w, "checker": c}], "state": "writing"}


def writers_step() -> dict:
    srcs = sources()
    if not srcs:
        raise SystemExit("run select first")
    real = list(real_items().values())
    bs = builds()
    stage = next_stage("writers")
    n = 0
    for s in srcs:
        if f"written-{s['epmc']}" in bs or s.get("dropped"):
            continue
        bs[f"written-{s['epmc']}"] = _start_build(stage, s, real)
        n += 1
    _save("builds.json", bs)
    return {"stage": stage if n else None, "builds": n, "agents": 2 * n}


def _src(epmc: str) -> dict:
    return next(s for s in sources() if s["epmc"] == epmc)


def gate_of(checker_key: str) -> dict | None:
    tok = agents()[checker_key]["token"]
    return m2smoke.gate_of(tok)


def written_draft(writer_key: str) -> dict | None:
    f = search.private_dir() / "written" / f"{writer_key}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def invalid_agents() -> set[str]:
    """Agents whose transcript scan (6.1) was not valid, from every saved scan."""
    return {r["key"] for f in sorted(pdir().glob("scan-*.json")) for r in json.loads(f.read_text(encoding="utf-8"))
            if r.get("key") and not r.get("valid")}


def needs_gate(att: dict) -> bool:
    """A faithful restatement, and a restyled control (A7), must pass the checker's gate."""
    return att["phase"] == "restate" or bool(att.get("gate"))


def task_of(agent_key: str) -> dict:
    """The stored task of an agent: its text and the fields item-check reads."""
    return json.loads((search.private_dir() / "tasks" / f"{agents()[agent_key]['token']}.json").read_text(encoding="utf-8"))


def _kept_fields(task: dict) -> dict:
    return {k: task[k] for k in ("keep", "style_texts") if k in task}


def live_phase(b: dict) -> str:
    """The phase whose passed draft is the build's item. A restyling that failed twice leaves the
    earlier checked item in place (A7)."""
    if not b.get("restyle_failed") and any(a["phase"] == "restyle" for a in b["attempts"]):
        return "restyle"
    return "change" if b["role"] == "negative" and b.get("change") else "restate"


def check_never_finished(token: str) -> bool:
    """Amendment A5: the writer ran item-check and no run reached a verdict (a slow service), so its
    draft was never judged. A finished run records `errors`, the number of problems found."""
    runs = [r for r in m2tool.read_log(m2tool.load_ctx(token)) if r.get("cmd") in ("item-check", "item-submit")]
    return bool(runs) and not any("errors" in r for r in runs)


def harness_fault(att: dict, invalid: set[str] | None = None) -> tuple[str, str] | None:
    """Amendment A3: (agent to replace, reason) when an attempt stopped through a fault of ours: an
    agent that gave no answer or could not start Python, one whose transcript scan was not valid, or
    a checker that passed the item but submitted no gate. None for any judgement on the item."""
    ag = agents()
    invalid = invalid_agents() if invalid is None else invalid
    w, c = ag[att["writer"]], ag[att["checker"]]
    if w["state"] == "issued":
        return None
    if w["state"] == "failed":
        return "writer", "stopped"
    if att["writer"] in invalid:
        return "writer", "scan"
    if (w.get("answer") or {}).get("status") == "cannot_fill" and check_never_finished(w["token"]):
        return "writer", "service"
    if (w.get("answer") or {}).get("status") != "submitted" or written_draft(att["writer"]) is None \
            or c["state"] == "issued":
        return None
    if c["state"] == "failed":
        return "checker", "stopped"
    if att["checker"] in invalid:
        return "checker", "scan"
    if needs_gate(att) and (c.get("answer") or {}).get("verdict") == "pass" and not gate_of(att["checker"]) \
            and not att.get("gate_refused_twice"):
        return "checker", "no_gate"
    return None


def attempt_status(att: dict) -> str:
    """writing, passed, rerun (a fault of ours, A3), or failed (checker's fail, or no draft) for one
    writer/checker pair."""
    if harness_fault(att):
        return "rerun"
    w, c = answer_of(att["writer"]), answer_of(att["checker"])
    if w is None or c is None:
        ag = agents()
        if any(ag[k]["state"] == "failed" for k in (att["writer"], att["checker"])):
            return "failed"
        return "writing"
    if w.get("status") != "submitted" or written_draft(att["writer"]) is None:
        return "failed"
    if c.get("verdict") != "pass":
        return "failed"
    if needs_gate(att):
        g = gate_of(att["checker"])
        if not g or g.get("gate_check") != "passed" or g.get("verdict") != "close":
            return "failed"
    return "passed"


def phase_attempts(b: dict, phase: str) -> list[dict]:
    """The phase's attempts that count towards its one rewrite; those stopped by a fault of ours do not (A3)."""
    return [a for a in b["attempts"] if a["phase"] == phase and not a.get("void")]


def rerun_step() -> dict:
    """Amendment A3: for every live build whose latest attempt stopped through a fault of ours, void
    that attempt and issue a fresh one with the same task text. A checker's fault keeps the
    submitted draft and replaces the checker only. The one rewrite of 4.5 is not used up."""
    bs = builds()
    invalid = invalid_agents()
    stage = next_stage("rerun")
    out = Counter()
    for bid, b in sorted(bs.items()):
        if b.get("dropped") or b.get("state") == "replace":
            continue
        att = b["attempts"][-1]
        fault = harness_fault(att, invalid)
        if not fault:
            continue
        who, why = fault
        if why == "no_gate" and any(a.get("void") == "checker:no_gate" and a["writer"] == att["writer"]
                                    for a in b["attempts"]):
            att["gate_refused_twice"] = True             # A5: a failure of the item, so its one rewrite applies
            out["no_gate_twice"] += 1
            continue
        s, ch = _src(b["source"]), b.get("change") if att["phase"] in ("change", "restyle") else None
        w = att["writer"]
        if who == "writer":
            old = task_of(w)
            w = _writer(stage, s, b["targets"], b["coin"], ch, text=old["text"], fields=_kept_fields(old))
        c = _checker(stage, s, w, ch)
        att["void"] = f"{who}:{why}"
        b["attempts"].append({"phase": att["phase"], "writer": w, "checker": c, **({"gate": True} if att.get("gate") else {})})
        out[f"{who}:{why}"] += 1
    _save("builds.json", bs)
    n = sum(v for k, v in out.items() if k != "no_gate_twice")
    return {"stage": stage if n else None, "builds": n, "reasons": dict(out)}


def rewrite_step(bid: str) -> dict:
    """A fresh writer gets the failed draft and the checker's verdict, once per phase (4.5)."""
    bs = builds()
    b = bs[bid]
    phase = b["attempts"][-1]["phase"]
    atts = phase_attempts(b, phase)
    if attempt_status(atts[-1]) != "failed":
        return {"build_state": attempt_status(atts[-1]), "rewritten": False}
    if len(atts) >= 2 and phase == "restyle":
        b["restyle_failed"] = True                      # A7: the earlier checked item stays
        _save("builds.json", bs)
        return {"rewritten": False, "why": "second failure: the earlier checked item stays (A7)"}
    if len(atts) >= 2:
        return {"rewritten": False, "why": "second failure: replace the source (3.6)"}
    s = _src(b["source"])
    last = atts[-1]
    draft = written_draft(last["writer"])
    verdict = answer_of(last["checker"]) or {}
    extra = "\n\nA previous draft of this item did not pass its check. Write a new item; you may reuse what was right."
    if draft:
        extra += "\nPrevious draft:\n" + json.dumps({k: v for k, v in draft.items() if k != "nonce"}, ensure_ascii=False,
                                                    indent=1)
    if verdict:
        extra += ("\nChecker's verdict: " + str(verdict.get("verdict")) + "; fields: "
                  + ", ".join(verdict.get("fields") or []) + "; reason: " + str(verdict.get("reason") or ""))
    if last.get("gate_refused_twice"):
        extra += ("\nTwo checkers could not support this draft with quotes from the source. Name the taxon, entity and "
                  "phenomenon with terms the source itself uses, in the parts of it that can be read.")
    if phase == "change":
        extra = _change_context(b) + extra
    stage = next_stage("rewrite")
    first = task_of(phase_attempts(b, phase)[0]["writer"]) if phase == "restyle" else {}
    w = _writer(stage, s, b["targets"], b["coin"], b.get("change"), extra,
                text=first["text"] + extra if first else None, fields=_kept_fields(first))
    c = _checker(stage, s, w, b.get("change"))
    b["attempts"].append({"phase": phase, "writer": w, "checker": c, **({"gate": True} if last.get("gate") else {})})
    _save("builds.json", bs)
    return {"stage": stage, "rewritten": True, "agents": 2}


def _change_context(b: dict) -> str:
    base = written_draft(b["restated_by"]) or {}
    return ("\n\nThe faithful restatement of the source, already checked, is below. Start from it and change only "
            "what the task names:\n" + json.dumps({k: v for k, v in base.items() if k != "nonce"}, ensure_ascii=False,
                                                  indent=1))


def negatives_step(call: Call | None = None) -> dict:
    """For each negative whose restatement passed: draw the changed slot from that restatement and
    start the change writer and its checker (4.4). No direction and no exact lineage: replace."""
    bs = builds()
    call = call or pre_call("m2-negatives")
    stage = next_stage("negatives")
    out = Counter()
    for bid, b in sorted(bs.items()):
        if b["role"] != "negative" or b.get("change_drawn") or b.get("dropped"):
            continue
        ok = [a for a in phase_attempts(b, "restate") if attempt_status(a) == "passed"]
        if not ok:
            continue
        base = written_draft(ok[-1]["writer"]) or {}
        slots = base.get("slots") or {}
        has_dir = m2.has_direction(slots.get("direction_or_number"))
        lin = exact_lineage(slots.get("taxon"), call)
        ch = m2items.change_slot(b["source"], has_dir, bool(lin))
        b["change_drawn"] = True
        b["restated_by"] = ok[-1]["writer"]
        b["restated_lineage"] = lin
        if ch is None:
            b["state"] = "replace"
            b["replace_reason"] = "no_direction_no_lineage"
            out["replace"] += 1
            continue
        b["change"] = ch
        s = _src(b["source"])
        w = _writer(stage, s, b["targets"], b["coin"], ch, _change_context(b))
        c = _checker(stage, s, w, ch)
        b["attempts"].append({"phase": "change", "writer": w, "checker": c})
        out[ch] += 1
    _save("builds.json", bs)
    return {"stage": stage if (out["taxon"] + out["direction"]) else None, **dict(out)}


def style_examples() -> list[dict]:
    """Amendment A7: our own layer-2 wording of the 12 buildable, screen-clear entries nearest the end of
    the seeded permutation, so none is drawn and none is close to being a replacement."""
    order, _ = m2draw.real_draw()
    st = _load("real.json") or {}
    used = set(st.get("numbers") or [])
    out = []
    for n in reversed(order[int(st.get("next_position") or 0):]):
        if len(out) == 12:
            break
        if n in used:
            continue
        try:
            it = m2draw.build_real_item(n)
        except m2draw.NotBuildable:
            continue
        if m2draw.screen_item(it) == "clear":
            out.append(it)
    if len(out) < 3:
        raise SystemExit("too few style examples")
    return out


def reopen_final() -> bool:
    """Set the first final items, their key, hashes and feature report aside (A7), so that `finalise`
    can run again. Names come from the same seeded shuffle, so they do not change."""
    if not _load("key.json"):
        return False
    if _load("key-r1.json"):
        raise SystemExit("the final items were already reopened once")
    d = pdir("items-r1")
    d.mkdir(parents=True, exist_ok=True)
    for name in key():
        shutil.copyfile(config.DATA / "m2" / "items" / f"{name}.json", d / f"{name}.json")
    for f in ("item-shas", "feature-report", "key"):
        (pdir() / f"{f}.json").replace(pdir() / f"{f}-r1.json")
    m2draw.draw_log("reopened", reason="A7")
    return True


def restyle_step() -> dict:
    """Amendment A7: for every scored written item, a writer rewords the checked item in the catalog
    items' style with a new reference list, and a checker compares it with the source."""
    bs = builds()
    todo = [b for _, b in sorted(bs.items()) if not b.get("dropped") and b["role"] != "practice"
            and not any(a["phase"] == "restyle" for a in b["attempts"])]
    if not todo:
        return {"stage": None, "builds": 0}
    if any(build_state(b) != "ready" for b in todo):
        raise SystemExit("some builds are not ready")
    real, pool = list(real_items().values()), style_examples()
    reopened = reopen_final()
    stage = next_stage("restyle")
    for b in todo:
        s, ch, (_w, draft) = _src(b["source"]), b.get("change"), final_draft(b)
        ex = m2draw.rng(f"style-examples|{b['source']}").sample(pool, 3)
        text = m2prompts.restyle_task_text(s["source"], b["targets"], ch, b["coin"], draft,
                                           m2items.style_goals(b["source"], real), ex)
        fields = {"keep": m2items.keep_of(draft), "style_texts": [x for e in ex for x in m2prompts.style_example_lines(e)]}
        w = _writer(stage, s, dict(b["targets"], data_inputs=0), b["coin"], ch, text=text, fields=fields)
        c = _checker(stage, s, w, ch)
        b["attempts"].append({"phase": "restyle", "writer": w, "checker": c, "gate": ch is None})
    _save("builds.json", bs)
    return {"stage": stage, "builds": len(todo), "agents": 2 * len(todo), "reopened": reopened}


def e5_kind(b: dict) -> str:
    return "e5-restyle" if live_phase(b) == "restyle" else "e5"


def e5judges_step() -> dict:
    """Two fresh judges over every changed item whose check passed (E5 only counts; any doubt drops).
    A restyled one is judged again (A7)."""
    re_ent = [(bid, final_draft(b)[1]) for bid, b in sorted(builds().items())
              if b["role"] == "negative" and not b.get("dropped") and live_phase(b) == "restyle"
              and attempt_status(phase_attempts(b, "restyle")[-1]) == "passed" and e5_result(bid, "e5-restyle") is None]
    if re_ent:
        return _item_judges("e5judges", "e5-restyle", re_ent)
    ent = []
    for bid, b in sorted(builds().items()):
        if b["role"] != "negative" or b.get("dropped"):
            continue
        ch = [a for a in phase_attempts(b, "change") if attempt_status(a) == "passed"]
        if ch and not b.get("e5_done"):
            ent.append((bid, written_draft(ch[-1]["writer"])))
    if not ent:
        return {"agents": 0}
    return _item_judges("e5judges", "e5", ent)


def e5_result(bid: str, kind: str = "e5") -> bool | None:
    js = item_judge_results(kind).get(bid) or []
    if len(js) < 2:
        return None
    return all(j.get("E5") is True for j in js)


def _walk_taken(stratum: str, srcs: list[dict]) -> set[str]:
    """What the stratum's seeded walk avoids: the real items' references and, for the older stratum,
    every recent source ever selected (recent is selected first, 3.3)."""
    taken = _taken_real_refs()
    if stratum == "older":
        taken |= {i for x in srcs if x["stratum"] == "recent" for i in x["versions"]["ids"]}
    return taken


def replace_step(bid: str) -> dict:
    """Drop a written build and take the next accepted source of the same stratum, which inherits the
    dropped build's role (3.6): the stratum's seeded walk continued past its quota, skipping any
    source already selected or sharing a version with one. Its writers start at the next `writers`."""
    bs, srcs = builds(), sources()
    b = bs[bid]
    s = next(x for x in srcs if x["epmc"] == b["source"])      # the record saved below, not a fresh copy
    if s.get("dropped"):
        return {"replaced": False, "why": "already dropped"}
    have = {x["epmc"] for x in srcs}
    live_ids = {i for x in srcs if not x.get("dropped") and x["epmc"] != s["epmc"] for i in x["versions"]["ids"]}
    q = m2pool.STRATA[s["stratum"]]["quota"]
    new = None
    while new is None:
        q += 1
        chosen, status = m2pool.select(s["stratum"], judge_prompt_sha(), _walk_taken(s["stratum"], srcs), quota=q)
        if len(chosen) < q:
            return {"replaced": False, "why": "no accepted source left in the judged windows",
                    "stopped_at_unjudged": bool(status["stopped_at_unjudged"])}
        c = chosen[-1]
        if c["epmc"] not in have and not set(c["versions"]["ids"]) & live_ids:
            new = _source_record(c, s["role"])
    new["replaces"] = s["epmc"]
    s["dropped"] = b.get("replace_reason") or "replaced"
    b["dropped"] = True
    srcs.append(new)
    _save("sources.json", srcs)
    _save("builds.json", bs)
    m2draw.add_needles(_needles_for(new))
    m2draw.draw_log("replaced", stratum=s["stratum"], reason=s["dropped"])
    return {"replaced": True, "stratum": s["stratum"]}


# ---------------------------------------------------------------- final items, key, names (4.1, 5.1)

def build_state(b: dict) -> str:
    """dropped, replace, writing, rerun (A3), failed (rewrite or replace), e5 (awaiting judges), ready."""
    if b.get("dropped"):
        return "dropped"
    if b.get("state") == "replace":
        return "replace"
    phase = live_phase(b)
    atts = phase_attempts(b, phase)
    st = attempt_status(atts[-1]) if atts else "writing"
    if b["role"] == "negative" and phase == "restate" and st == "passed":
        return "restated"
    if st != "passed":
        return st
    if b["role"] == "negative":
        e5 = e5_result(b["build"], e5_kind(b))
        if e5 is None:
            return "e5"
        if e5 is False:
            return "replace"
    return "ready"


def final_draft(b: dict) -> tuple[str, dict]:
    phase = live_phase(b)
    att = [a for a in phase_attempts(b, phase) if attempt_status(a) == "passed"][-1]
    return att["writer"], written_draft(att["writer"])


def build_written(b: dict, call: Call) -> tuple[dict | None, list[str]]:
    """The final written item: canonical form, fresh nonce, exact lineage; for a taxon change, the
    4.4 disjointness check and the seeded data inputs of the new taxon; then format and screen."""
    _w, raw = final_draft(b)
    item = dict(raw, nonce=secrets.token_hex(16))
    taxon = (item.get("slots") or {}).get("taxon")
    item["lineage"] = exact_lineage(taxon, call)
    errs = []
    if b.get("change") == "taxon":
        why = m2draw.taxon_change_ok(b.get("restated_lineage"), item["lineage"])
        if why:
            errs.append("taxon change: " + why)
    if b.get("change") == "taxon" or live_phase(b) == "restyle" or b.get("restyle_failed"):      # A7: all scored ones
        item["data_inputs"] = m2items.negative_inputs(call, b["source"], taxon, b["targets"]["data_inputs"])
    item["references"], _n = m2items.doi_references(call, item.get("references") or [])
    item = m2.canonicalise(item)
    errs += m2.check_item_format(item)
    if m2draw.screen_item(item) != "clear":
        errs.append("screen")
    return (None if errs else item), errs


def finalise_step(call: Call | None = None) -> dict:
    """Every build ready: the 40 scored items named P01-P40 with the secret shuffle, the 3 practice
    items X01-X03, the feature report, null lineages at the real items' rate, the key and needles."""
    if _load("key.json"):
        return {"already_final": True}
    bs = builds()
    states = Counter(build_state(b) for b in bs.values())
    live = {bid: b for bid, b in bs.items() if not b.get("dropped")}
    if any(build_state(b) != "ready" for b in live.values()):
        return {"ready": False, "states": dict(states)}
    call = call or pre_call("m2-finalise")
    real = real_items()
    written, problems = {}, {}
    for bid, b in sorted(live.items()):
        item, errs = build_written(b, call)
        if errs:
            problems[bid] = len(errs)
        else:
            written[bid] = item
    if problems:
        return {"ready": False, "items_with_problems": len(problems)}
    by_kind = {"real": list(real.values()),
               "control": [it for bid, it in written.items() if live[bid]["role"] == "control"],
               "negative": [it for bid, it in written.items() if live[bid]["role"] == "negative"]}
    report = m2items.feature_report(by_kind)
    real_null = sum(1 for it in real.values() if not it.get("lineage")) / max(1, len(real))
    scored_written = {live[bid]["source"]: it for bid, it in written.items() if live[bid]["role"] != "practice"}
    nulled = m2items.null_lineages(scored_written, real_null)
    _save("feature-report.json", {"report": report, "real_null_share": real_null, "nulled": len(nulled)})
    scored = sorted(real) + sorted(bid for bid in written if live[bid]["role"] != "practice")
    if len(scored) != 40:
        return {"ready": False, "scored_items": len(scored)}
    names = m2items.item_names(scored)
    practice = sorted(bid for bid in written if live[bid]["role"] == "practice")
    names.update({bid: f"X{i:02d}" for i, bid in enumerate(practice, 1)})
    key, shas = {}, {}
    for bid, name in sorted(names.items(), key=lambda kv: kv[1]):
        item = real[bid] if bid in real else written[bid]
        shas[name] = m2items.write_item(name, item)
        if bid in real:
            key[name] = {"build": bid, "kind": "real", "stratum": None, "entry": int(bid.split("-")[1])}
        else:
            b = live[bid]
            s = _src(b["source"])
            key[name] = {"build": bid, "kind": b["role"], "stratum": b["stratum"], "source": s["source"],
                         "epmc": s["epmc"], "versions": s["versions"], "title_keys": s["versions"].get("title_keys") or [],
                         "change": b.get("change"), "coin": b["coin"], "first_public": s["first_public"],
                         "writer": final_draft(b)[0]}
    kf = _save("key.json", key)
    _save("item-shas.json", shas)
    m2draw.draw_log("named", items=len(names), key_sha256=m2draw.file_sha(kf))
    return {"ready": True, "items": len(names), "scored": len(scored), "practice": len(practice),
            "lineage_nulled": len(nulled), "key_sha256": m2draw.file_sha(kf), "states": dict(states)}


def key() -> dict:
    return _load("key.json", {})


# ---------------------------------------------------------------- spotter test (5.3)

SPOT_TEXT = {
    "main": ("There are {n} items. {k} of them are entries from a catalog of proposed findings; the other {r} were "
             "written by agents from published papers. For every item, give your probability (0 to 1) that it is a "
             "catalog entry. Then pick the {k} items you think most likely to be catalog entries, and list the cues "
             "you used."),
    "altered": ("There are {n} items, all written by agents from published papers. In {k} of them, one part of the "
                "finding was altered so that it no longer matches the paper. For every item, give your probability "
                "(0 to 1) that it was altered. Then pick the {k} items you think most likely to be altered, and list the "
                "cues you used."),
}


def spotter_task_text(test: str, items: dict[str, dict]) -> str:
    from .m2tool import item_lines
    k = SPOTTER_PICKS[test]
    out = [SPOT_TEXT[test].format(n=len(items), k=k, r=len(items) - k), ""]
    for name, it in sorted(items.items()):
        out += [f"--- {name} ---"] + item_lines(it) + [""]
    return "\n".join(out)


def _named_items(names: list[str]) -> dict[str, dict]:
    return {n: json.loads((config.DATA / "m2" / "items" / f"{n}.json").read_text(encoding="utf-8")) for n in names}


def spotters_step(rnd: int = 1) -> dict:
    """Three spotters over all 40 scored items and three over the 25 written ones (report only)."""
    k = key()
    if not k:
        raise SystemExit("run finalise first")
    ag = agents()
    for a in ag.values():                       # amendment A6: one that did not see every item is replaced
        if a["role"] == "spotter" and a.get("round") == rnd and not a.get("void"):
            if a["state"] == "failed":
                a["void"] = "stopped"
            elif a["state"] == "answered" and m2tool.unread_task_pages(a["token"]):
                a["void"] = "task_not_read"
    _save("agents.json", ag)
    live = {(a["test"], a["slot"]) for a in ag.values()
            if a["role"] == "spotter" and a.get("round") == rnd and not a.get("void")}
    if len(live) == 6:
        return {"already_issued": True}
    scored = sorted(n for n in k if n.startswith("P"))
    written = [n for n in scored if k[n]["kind"] != "real"]
    stage = next_stage("spotters")
    for test, names in (("main", scored), ("altered", written)):
        text = spotter_task_text(test, _named_items(names))
        for slot in (1, 2, 3):
            if (test, slot) in live:
                continue
            key_ = _new_key("Q", 2)
            tok = m2items.issue_token("spotter", key_)
            tsha = m2prompts.write_task(tok, "spotter", text)
            register(stage, key_, "spotter", tok, tsha, test=test, slot=slot, round=rnd, items=names)
    return {"stage": stage, "agents": 6 - len(live)}


def spot_scores(test: str, answers: list[dict], items: list[str], positives: set[str]) -> dict:
    """Mean probability per item over the spotters, its AUC with a seeded permutation p-value, and the
    pooled count of correct picks with its chance tail (5.3)."""
    k = SPOTTER_PICKS[test]
    probs: dict[str, list[float]] = {n: [] for n in items}
    pooled = 0
    valid = 0
    for a in answers:
        ps = {}
        for e in a.get("probabilities") or []:
            if isinstance(e, dict) and e.get("item") in probs and isinstance(e.get("p"), (int, float)):
                ps[e["item"]] = min(1.0, max(0.0, float(e["p"])))
        picks = [p for p in dict.fromkeys(a.get("picks") or []) if p in probs]
        if len(ps) != len(items) or len(picks) != k:
            continue
        valid += 1
        for n, p in ps.items():
            probs[n].append(p)
        pooled += len(set(picks) & positives)
    if not valid:
        return {"valid_spotters": 0}
    mean = {n: sum(v) / len(v) for n, v in probs.items()}
    auc, p = m2.auc_permutation_p(mean, positives)
    tail = m2.pooled_hits_tail(pooled, spotters=valid, N=len(items), K=len(positives), n=k)
    return {"valid_spotters": valid, "auc": round(auc, 3), "auc_p": round(p, 4), "pooled_correct": pooled,
            "pooled_of": valid * k, "pooled_p": round(tail, 4), "mean": mean}


def spotscore_step(rnd: int = 1) -> dict:
    k = key()
    out = {}
    for test in ("main", "altered"):
        ans = [a for a in agents().values() if a["role"] == "spotter" and a.get("test") == test
               and a.get("round") == rnd and a["state"] == "answered" and not a.get("void")
               and not m2tool.unread_task_pages(a["token"])]
        if not ans:
            continue
        items = ans[0]["items"]
        pos = {n for n in items if k[n]["kind"] == ("real" if test == "main" else "negative")}
        sc = spot_scores(test, [a["answer"] for a in ans], items, pos)
        cues = [c for a in ans for c in (a["answer"].get("cues") or [])]
        _save(f"spot-{test}-r{rnd}.json", dict(sc, cues=cues))
        sc.pop("mean", None)
        if test == "main" and sc.get("valid_spotters"):
            sc["trigger"] = sc["auc"] >= 0.65 or sc["pooled_correct"] >= 21
        out[test] = sc
    return out


# ---------------------------------------------------------------- status and transcript scan

def status_step() -> dict:
    bs = builds()
    return {"sources": len(sources()), "builds": len(bs),
            "states": dict(Counter(build_state(b) for b in bs.values())),
            "by_role": {r: dict(Counter(build_state(b) for b in bs.values() if b["role"] == r))
                        for r in ("control", "negative", "practice")},
            "agents": dict(Counter(f"{a['role']}:{a['state']}" for a in agents().values()))}


def sent_prompts() -> dict[str, str]:
    out = {}
    for f in sorted(pdir().glob("prompts-*.json")):
        for p in json.loads(f.read_text(encoding="utf-8")):
            m = m2prompts.TOKEN_RE.search(p["prompt"])
            if m:
                out[m.group(0)] = p["prompt"]
    return out


def scan(run_dirs: list[Path], guard_log: list[dict] | None = None, bindings: dict | None = None,
         registry: dict | None = None) -> list[dict]:
    """The 6.1 transcript scan and 5.4 context scan of every registered agent found in the run dirs:
    each transcript mapped to its token by its opening, its calls matched to the guard log by agent id."""
    reg = registry if registry is not None else agents()
    tokens = {a["token"]: (k, a.get("role"), a) for k, a in reg.items()}
    glog = guard_log if guard_log is not None else m2.read_guard_log()
    if bindings is None:
        bf = config.STATE / "m2" / "guard-bindings.json"
        bindings = json.loads(bf.read_text(encoding="utf-8")) if bf.exists() else {}
    needles = m2.key_needles()
    found = m2smoke.agents_by_token(run_dirs, tokens)
    sent = sent_prompts()
    rows = []
    for tok, (k, role, a) in sorted(tokens.items(), key=lambda kv: kv[1][0]):
        paths = found.get(tok) or []
        if not paths:
            continue
        row = {"key": k, "role": role, "stage": a.get("stage"), "transcripts": len(paths)}
        if len(paths) != 1:
            rows.append(row)
            continue
        f = paths[0]
        aid = f.stem[len("agent-"):]
        prompt = sent.get(tok) or m2prompts.render(role, tok)
        row["prompt_matches_setup"] = m2prompts.sha(prompt) == a.get("prompt_sha256")
        res = m2.scan_transcript(f, tok, glog, aid, first_prompt=prompt, needles=needles)
        bound = sorted(v == tok for kk, v in bindings.items() if kk.endswith(":" + aid))
        mine = [g for g in glog if g.get("agent_id") == aid]
        row.update({"agent_id": aid, "guard_lines": len(mine),
                    "guard_denied": sum(1 for g in mine if g.get("allowed") is False),
                    "bound_to_own_token": bound == [True], "valid": res["valid"],
                    "tool_calls_scanned": res["tool_calls"], "blocked": len(res["blocked"]),
                    "executed": len(res["executed"]), "unlogged": res["allowed_calls_not_in_guard_log"],
                    "guard_seen": res["guard_seen"], "context": res["context"], **m2smoke.transcript_stats(f)})
        rows.append(row)
    ids = [r["agent_id"] for r in rows if r.get("agent_id")]
    for r in rows:
        r["agent_id_distinct"] = bool(r.get("agent_id")) and ids.count(r["agent_id"]) == 1
        r.pop("agent_id", None)
    return m2smoke.redact(rows, list(tokens))


def scan_summary(rows: list[dict]) -> dict:
    bad = [r for r in rows if not r.get("valid")]
    return {"agents": len(rows), "valid": len(rows) - len(bad),
            "invalid_by_reason": dict(Counter(
                "executed" if r.get("executed") else "unlogged" if r.get("unlogged") else
                "no_guard_lines" if not r.get("guard_seen") else
                "transcripts_not_1" if r.get("transcripts") != 1 else "context" for r in bad)),
            "blocked_calls": sum(r.get("blocked") or 0 for r in rows),
            "design_words": sum(((r.get("context") or {}).get("context_hits") or {}).get("design_words", 0) for r in rows),
            "output_tokens": sum((r.get("usage") or {}).get("output_tokens", 0) for r in rows),
            "tool_calls": sum(r.get("tool_calls_scanned") or 0 for r in rows)}


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    step, rest = (argv[0] if argv else ""), argv[1:]
    simple = {"secret": secret_step, "real": real_step, "judges": judges_step, "select": select_step,
              "realjudges": realjudges_step, "writers": writers_step, "rerun": rerun_step, "negatives": negatives_step,
              "e5judges": e5judges_step, "restyle": restyle_step, "finalise": finalise_step, "status": status_step,
              "archive": archive_step, "check": stage_check}
    if step in simple and not rest:
        print(json.dumps(simple[step](), sort_keys=True))
        return 0
    if step == "pool" and len(rest) == 2:
        print(json.dumps(pool_step(rest[0], int(rest[1])), sort_keys=True))
        return 0
    if step == "extend" and len(rest) == 1:
        print(json.dumps(extend_step(rest[0]), sort_keys=True))
        return 0
    if step in ("rewrite", "replace") and len(rest) == 1:
        print(json.dumps((rewrite_step if step == "rewrite" else replace_step)(rest[0]), sort_keys=True))
        return 0
    if step == "realreport" and not rest:
        print(json.dumps(realjudge_report(), sort_keys=True))
        return 0
    if step in ("spotters", "spotscore"):
        rnd = int(rest[0]) if rest else 1
        print(json.dumps((spotters_step if step == "spotters" else spotscore_step)(rnd), sort_keys=True))
        return 0
    if step == "workflow" and len(rest) == 2:
        sc = stage_check()
        if sc["problems"]:
            print(json.dumps(sc, sort_keys=True))
            return 1
        Path(rest[1]).write_text(workflow_script(rest[0]), encoding="utf-8", newline="\n")
        print(json.dumps({"stage": rest[0], "agents": len(_load(f"prompts-{rest[0]}.json", []))}))
        return 0
    if step == "answers" and len(rest) == 2:
        print(json.dumps(store_answers(rest[0], read_output(Path(rest[1]))), sort_keys=True))
        return 0
    if step == "scan" and rest:
        rows = scan([Path(x) for x in rest])
        _save(f"scan-{len(list(pdir().glob('scan-*.json'))) + 1:02d}.json", rows)
        print(json.dumps(scan_summary(rows), sort_keys=True))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
