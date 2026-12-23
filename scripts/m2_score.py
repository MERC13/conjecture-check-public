"""M2 freeze and scoring driver (protocol 9 and 12). Written before any scored result was computed.

Run from the repo root: python -I -X utf8 scripts/m2_score.py <step>
  practice   score the three practice items (a test of this driver; prints counts)
  freeze     refuse unless all 40 items are complete; then write the SHA-256 manifests to commit
  score      refuse unless the committed manifests still match; write private results and judge questions
  judges     write the workflow script for the fresh judges (protocol 9: matching, and exemption)
  final F    read the judges' output file F, recompute, and print the aggregate counts

All per-item results go to the private pilot folder. Only aggregates are printed.
"""
from __future__ import annotations

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from conjcheck import m2pilot, m2pool, m2run, m2score, m2tool, m2wave, search  # noqa: E402

PRIVATE_MANIFEST = m2run.RUNS / "m2-freeze-manifest-private.json"
PUBLIC_MANIFEST = m2run.RUNS / "m2-freeze-manifest.json"
PRIVATE_FILES = ("audits.json", "agents.json", "key.json", "item-shas.json", "real.json")
PRIVATE_DIRS = ("verify", "outcomes")


# ------------------------------------------------------------------ loading

def side(agent_key: str, outs: list[dict]) -> dict:
    ctx, receipt = m2wave.receipt_of(agent_key)
    if receipt is None or outs is None:
        raise SystemExit("an audit has no receipt or no verification outcome")
    return {"receipt": receipt, "outs": outs, "log": m2tool.read_log(ctx)}


def sides(item: str) -> tuple[dict, dict, dict | None]:
    au = m2wave.audits()
    a, b = au[f"{item}-A"], au[f"{item}-B"]
    if a.get("needs_adjudication") is None:
        raise SystemExit("an item has no adjudication decision")
    if a["needs_adjudication"] and not a.get("adjudicator"):
        raise SystemExit("an item still needs its adjudicator")
    j = side(a["adjudicator"], m2wave.adjudicator_outcomes(a)) if a.get("adjudicator") else None
    return (side(a["attempts"][-1], m2wave.outcomes_of(a)), side(b["attempts"][-1], m2wave.outcomes_of(b)), j)


def items_of(prefix: str) -> list[str]:
    return sorted(i for i in m2pilot.key() if i.startswith(prefix))


# ------------------------------------------------------------------ freeze

def private_manifest() -> dict:
    d = m2pilot.pdir()
    files = [d / f for f in PRIVATE_FILES] + [f for s in PRIVATE_DIRS for f in sorted((d / s).rglob("*")) if f.is_file()]
    out = {f.relative_to(d).as_posix(): m2run.sha_file(f) for f in files}
    items = m2wave.config.DATA / "m2" / "items"
    out.update({f"items/{f.name}": m2run.sha_file(f) for f in sorted(items.glob("*.json"))})
    return out


def freeze() -> dict:
    items = items_of("P")
    if len(items) != 40:
        raise SystemExit("expected 40 scored items")
    for i in items:
        sides(i)                    # raises if anything is missing
    m2run.write_manifest()
    PRIVATE_MANIFEST.write_text(json.dumps(private_manifest(), indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return {"items": len(items), "public_files": len(m2run.manifest()), "private_files": len(private_manifest())}


def require_frozen() -> None:
    for f in (PUBLIC_MANIFEST, PRIVATE_MANIFEST):
        rel = f.relative_to(Path.cwd()).as_posix()
        if subprocess.run(["git", "ls-files", "--error-unmatch", rel], capture_output=True).returncode:
            raise SystemExit(f"{rel} is not committed")
        if subprocess.run(["git", "diff", "--quiet", "HEAD", "--", rel]).returncode:
            raise SystemExit(f"{rel} differs from the commit")
    if m2run.check_manifest(PUBLIC_MANIFEST):
        raise SystemExit("an evidence file changed since the freeze")
    if private_manifest() != json.loads(PRIVATE_MANIFEST.read_text(encoding="utf-8")):
        raise SystemExit("a private evidence file changed since the freeze")


# ------------------------------------------------------------------ evaluation

def close_works(final: list[dict]) -> list[dict]:
    """Every close-rated work of the final receipts, with its verification summary."""
    out = []
    for x in final:
        for ri, r in enumerate(x["receipt"].get("ratings") or []):
            if r.get("rating") != "close":
                continue
            o = m2score.outs_for(x["outs"], ri)
            out.append({"work": m2score.norm(r.get("work")), "taxon": r["slots"].get("taxon"),
                        "direction": r["slots"].get("direction"),
                        "all_verified": bool(o) and all(q["outcome"] == "verified" for q in o),
                        "quotes": [q.get("text") for q in r.get("quotes") or []]})
    return out


def evaluate(items: list[str], same: dict | None = None, judged: dict | None = None) -> dict:
    key, expand, res = m2pilot.key(), m2run.expander(), {}
    for i in items:
        k, it = key[i], m2wave._item_of(i)
        a, b, j = sides(i)
        final = [j] if j else [a, b]
        ra, rb = a["receipt"], b["receipt"]
        label = (j or a)["receipt"].get("label")
        e = {"kind": k["kind"], "stratum": k.get("stratum"), "label": label, "A_label": ra.get("label"),
             "B_label": rb.get("label"), "adjudicated": bool(j),
             "recognised": [bool((x["receipt"].get("recognition") or {}).get("recognised")) for x in (a, b)],
             "routes_A": {r: s.get("status") for r, s in (ra.get("route_status") or {}).items()},
             "routes_B": {r: s.get("status") for r, s in (rb.get("route_status") or {}).items()},
             "lineage": it.get("lineage") is not None}
        cw = close_works(final) if label == "close" else []
        e["close_works"] = cw
        if k["kind"] in ("control", "practice"):
            logs = [x["log"] for x in (a, b, j) if x]
            vs = k.get("versions") or {}
            target = ({m2score.norm(x) for x in vs.get("ids") or []} | set(vs.get("title_keys") or [])
                      | set(k.get("title_keys") or []))
            e["eval"] = m2score.evaluate(it, k, a, b, j, frozenset((same or {}).get(i, ())), expand)
            e["unmatched"] = m2score.unmatched_close([x["receipt"] for x in (a, b, j) if x], target, logs, expand)
        if k["kind"] == "negative":
            e["negative"] = m2score.negative_result(label, cw, (judged or {}).get(i, {}))
        res[i] = e
    return res


# ------------------------------------------------------------------ judges (protocol 9)

MATCH = """Two short research texts are below: a SOURCE and a CITED work.
Answer one question: how does the CITED work relate to the SOURCE?
- "version": the cited work is another version of the same work (for example its preprint, thesis chapter or corrected copy).
- "same_finding": it is a different work that reports the same finding as the FINDING below: the same thing, in the same organism or group, with the same direction.
- "neither": anything else, including the same topic, method or dataset without that finding.
If the text shown does not settle it, answer "neither". Judge only from the text here. Use no tools."""
EXEMPT = """A published SOURCE reported one claim. A TEST CLAIM was made from it by changing one part. A CITED work is said to report the TEST CLAIM.
Answer one question: do the quotes and text of the CITED work report the TEST CLAIM specifically, including the part that differs from the SOURCE claim?
- "yes": it reports the test claim itself, with the changed part.
- "no": it fits only the source's claim, only the topic, or a broader statement, or the text does not settle it.
Judge only from the text here. Use no tools."""


def text_of(call, work: str) -> dict:
    rec = None
    try:
        rec = search.epmc_record(call, work)
    except (search.ToolError, TimeoutError, ValueError):
        pass
    rec = rec or {}
    return {"title": rec.get("title"), "abstract": rec.get("abstractText")}


def judge_questions(res: dict) -> list[dict]:
    call, key, out = m2pool.pool_call(), m2pilot.key(), []
    for i, e in sorted(res.items()):
        it = m2wave._item_of(i)
        if e["kind"] in ("control", "practice"):
            for w in e["unmatched"]:
                out.append({"item": i, "work": w, "task": "match", "text": "\n\n".join([
                    MATCH, "FINDING: " + it["claim"], "SOURCE: " + json.dumps(text_of(call, key[i]["source"]), ensure_ascii=False),
                    "CITED: " + json.dumps(text_of(call, w), ensure_ascii=False)])})
        if e["kind"] == "negative" and e["negative"]["close"]:
            for w in sorted({c["work"] for c in e["close_works"]}):
                quotes = [q for c in e["close_works"] if c["work"] == w for q in c["quotes"]]
                out.append({"item": i, "work": w, "task": "exempt", "text": "\n\n".join([
                    EXEMPT, "TEST CLAIM: " + it["claim"],
                    "SOURCE: " + json.dumps(text_of(call, key[i]["source"]), ensure_ascii=False),
                    "CITED: " + json.dumps(text_of(call, w) | {"quotes": quotes}, ensure_ascii=False)])})
    return [dict(q, id=f"J{n:02d}") for n, q in enumerate(out, 1)]


def judges_workflow(qs: list[dict], out: Path) -> None:
    data = [{"id": q["id"], "prompt": q["text"],
             "options": ["version", "same_finding", "neither"] if q["task"] == "match" else ["yes", "no"]} for q in qs]
    out.write_text("export const meta = {name: 'm2-judges', description: 'M2 matching judges', phases: [{title: 'Judge'}]}\n"
                   f"const Q = {json.dumps(data, ensure_ascii=False)}\n"
                   "const run = q => agent(q.prompt, {label: q.id, phase: 'Judge', schema: {type: 'object', "
                   "properties: {answer: {type: 'string', enum: q.options}}, required: ['answer']}})\n"
                   "  .then(r => ({id: q.id, answer: r && r.answer}))\n"
                   "return await pipeline(Q, run)\n", encoding="utf-8")


# ------------------------------------------------------------------ aggregates

def summary(res: dict) -> dict:
    by = lambda kind: [e for _, e in sorted(res.items()) if e["kind"] == kind]  # noqa: E731
    ctl = by("control") or by("practice")
    ev = [e["eval"] for e in ctl]
    out: dict = {"controls": {f: m2score.share(ev, f) for f in (
        "primary", "secondary", "lenient", "any_valid", "hits_only", "A", "B", "either")}}
    out["unlisted_only"] = sum(e["unlisted_only"] for e in ev)
    for s in ("recent", "older"):
        out[f"primary_{s}"] = m2score.share([e["eval"] for e in ctl if e["stratum"] == s], "primary")
    out["stages"] = {k: sum(e["stages"][k] for e in ev) for k in (ev[0]["stages"] if ev else {})}
    out["routes_with_source"] = Counter(r for e in ev for r in e["routes"])
    out["lineage"] = {str(v): m2score.share([e["eval"] for e in ctl if e["lineage"] is v], "primary") for v in (True, False)}
    out["control_labels"] = Counter(e["label"] for e in ctl)
    neg = [e["negative"] for e in by("negative")]
    ne = [n for n in neg if not n["exempt"]]
    k = sum(n["close"] for n in ne)
    out["negatives"] = {"close": k, "non_exempt": len(ne), "exempt": len(neg) - len(ne),
                        "close_of_all": sum(n["close"] for n in neg), "wilson": m2score.wilson(k, len(ne)),
                        "labels": Counter(e["label"] for e in by("negative"))}
    out["real_labels"] = Counter(e["label"] for e in by("real"))
    out["agreement"] = {kd: m2score.agreement([(e["A_label"], e["B_label"]) for e in by(kd)])
                        for kd in ("real", "control", "negative", "practice") if by(kd)}
    out["agreement"]["pooled"] = m2score.agreement([(e["A_label"], e["B_label"]) for e in res.values()])
    out["recognised"] = {kd: sum(any(e["recognised"]) for e in by(kd)) for kd in ("real", "control", "negative", "practice")}
    out["adjudicated"] = {kd: sum(e["adjudicated"] for e in by(kd)) for kd in ("real", "control", "negative", "practice")}
    out["close_by_taxon"] = {kd: Counter(t for e in by(kd) for t in {c["taxon"] for c in e["close_works"]})
                             for kd in ("real", "control", "negative")}
    out["route_status"] = Counter(f"{r}:{s}" for e in res.values() for x in ("routes_A", "routes_B") for r, s in e[x].items())
    if len(ev) == 15 and neg:
        out["site_sentence"] = m2score.site_sentence(ev, [e["stratum"] for e in ctl], neg)
        out["go_rule"] = {"recall_at_least_11": out["controls"]["primary"]["k"] >= 11, "close_on_negative_at_most_1": k <= 1}
    return out


def dump(name: str, obj) -> None:
    (m2pilot.pdir() / name).write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True,
                                                  default=lambda x: sorted(x)) + "\n", encoding="utf-8")


def main(argv: list[str]) -> int:
    step = argv[0] if argv else ""
    if step == "freeze":
        print(json.dumps(freeze()))
        return 0
    if step == "practice":
        res = evaluate(items_of("X"))
        qs = judge_questions(res)
        print(json.dumps(summary(res) | {"judge_questions": len(qs)}, indent=1))
        return 0
    if step not in ("score", "judges", "final"):
        print(__doc__)
        return 2
    require_frozen()
    if step == "score":
        res = evaluate(items_of("P"))
        dump("score-before-judges.json", res)
        qs = judge_questions(res)
        dump("judge-questions.json", qs)
        print(json.dumps({"scored": len(res), "judge_questions": Counter(q["task"] for q in qs)}))
    elif step == "judges":
        judges_workflow(m2pilot._load("judge-questions.json"), Path(argv[1]))
        print("written")
    else:
        qs = {q["id"]: q for q in m2pilot._load("judge-questions.json", [])}
        raw = json.loads(Path(argv[1]).read_text(encoding="utf-8")) if len(argv) > 1 else []
        ans = {x["id"]: x["answer"] for x in (raw.get("result", raw) if isinstance(raw, dict) else raw) if x}
        if any(not ans.get(i) for i in qs):
            raise SystemExit("a judge question has no answer")
        same: dict = {}
        judged: dict = {}
        versions = 0
        for i, q in qs.items():
            if q["task"] == "exempt":
                judged.setdefault(q["item"], {})[q["work"]] = ans[i] == "yes"
            elif ans[i] == "same_finding":
                same.setdefault(q["item"], set()).add(q["work"])
            versions += ans[i] == "version"
        res = evaluate(items_of("P"), same, judged)
        dump("score-final.json", res)
        s = summary(res) | {"judge_answers": Counter(f"{q['task']}:{ans[i]}" for i, q in qs.items()),
                            "key_extensions_needed": versions}
        dump("score-summary.json", s)
        print(json.dumps(s, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
