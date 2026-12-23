"""M2 audit waves (protocol 6-8): auditors, the script verification, verifiers and adjudication.

Used for the practice run (13.2, items X01-X03) and, after the owner's checkpoint, the scored
audits. Agents are registered with `m2pilot` (one registry, one workflow writer, one scan).

Steps, run as `python -I -X utf8 -m conjcheck.m2wave <step>`; each prints counts and statuses only:
  auditors ITEM...  the pre-wave check (6.1), then two auditor tokens (A and B) per item; `scored`
                    takes all 40 scored items in the drawn audit order
  rerun AUDIT       a fresh auditor for one audit (voided or failed), with the next attempt number
  verify            the script quote checks of every submitted receipt not yet checked (7 step 1)
  verifiers         one verifier per checked receipt without one (7 step 2)
  outcomes          each receipt's outcomes, and whether its item needs adjudication (8)
  adjudicators      one adjudicator per item that needs it (8)
  adjverify         the adjudicator's new tuples to a fresh verifier; the rest inherit (8 step 5)
  status            per item: receipts, checks, verifications, adjudication, as counts
"""
from __future__ import annotations

import json
import sys
from collections import Counter

from . import config, m2items, m2pilot, m2prompts, m2run, m2score, m2smoke, m2tool

SLOTS = ("A", "B")


def audits() -> dict:
    return m2pilot._load("audits.json", {})


def _save_audits(a: dict) -> None:
    m2pilot._save("audits.json", a)


def frozen() -> dict:
    """The freeze record (code hash and draw info) written when the protocol was frozen."""
    return m2pilot._load("freeze.json", {})


def prewave_check(n_audits: int, items: list[str]) -> dict:
    fz = frozen()
    real = m2pilot._load("real.json") or {}
    k = m2pilot.key()
    vkey = {i: {"versions": {"ids": k[i]["versions"]["ids"]}} for i in items if k.get(i, {}).get("versions")}
    return m2run.prewave(n_audits, fz.get("code_sha256", ""), real.get("info") or {}, vkey,
                         real_numbers=real.get("numbers") or [])


def _issue_auditor(stage: str, item: str, slot: str, attempt: int) -> str:
    audit = f"{item}-{slot}"
    tok = m2items.issue_token("auditor", audit, item=item, attempt=attempt)
    key = f"{audit}#{attempt}"
    m2pilot.register(stage, key, "auditor", tok, None, item=item, slot=slot, attempt=attempt)
    return key


def auditors_step(items: list[str], skip_prewave: bool = False) -> dict:
    """Two auditors per item. Scored items follow `m2items.audit_order`, so A and B sit side by side."""
    k = m2pilot.key()
    if items == ["scored"]:
        order = m2items.audit_order(sorted(n for n in k if n.startswith("P")))
    else:
        order = [(i, s) for i in items for s in SLOTS]
    unknown = sorted({i for i, _ in order if i not in k})
    if unknown:
        return {"started": False, "unknown_items": len(unknown)}
    au = audits()
    order = [(i, s) for i, s in order if f"{i}-{s}" not in au]
    if not order:
        return {"started": False, "why": "every audit already issued"}
    if not skip_prewave:
        pw = prewave_check(len(order), sorted({i for i, _ in order}))
        if pw["problems"]:
            return {"started": False, "problems": pw["problems"], "late_sources": len(pw["late_sources"])}
    stage = m2pilot.next_stage("audits")
    for item, slot in order:
        key = _issue_auditor(stage, item, slot, 1)
        au[f"{item}-{slot}"] = {"item": item, "slot": slot, "attempts": [key]}
    _save_audits(au)
    return {"started": True, "stage": stage, "agents": len(order)}


def rerun_step(audit: str) -> dict:
    """A fresh agent with a new token and the next attempt (6.1): the old attempt's files stay apart."""
    au = audits()
    a = au[audit]
    stage = m2pilot.next_stage("rerun")
    a["attempts"].append(_issue_auditor(stage, a["item"], a["slot"], len(a["attempts"]) + 1))
    _save_audits(au)
    return {"stage": stage, "attempt": len(a["attempts"])}


def _token(agent_key: str) -> str:
    return m2pilot.agents()[agent_key]["token"]


def receipt_of(agent_key: str) -> tuple[m2tool.Ctx, dict | None]:
    ctx = m2tool.load_ctx(_token(agent_key))
    f = config.DATA / "m2" / "receipts" / f"{ctx.k}.json"
    return ctx, (json.loads(f.read_text(encoding="utf-8")) if f.exists() else None)


def final_attempt(audit: str) -> str:
    return audits()[audit]["attempts"][-1]


# ---------------------------------------------------------------- verification (7)

def _vfile(agent_key: str) -> str:
    return f"verify/{agent_key.replace('#', '.')}.json"


def script_checks(agent_key: str) -> dict | None:
    return m2pilot._load(_vfile(agent_key))


def verify_step() -> dict:
    """Step 1: every quote of every close or related work, through the tool and the run-wide cache."""
    out = Counter()
    for audit, a in sorted(audits().items()):
        for key in _receipt_holders(a):
            if script_checks(key) is not None:
                continue
            ctx, receipt = receipt_of(key)
            if receipt is None:
                out["no_receipt"] += 1
                continue
            log, st = m2tool.read_log(ctx), m2tool.read_state(ctx)
            wh = m2tool.withheld_ids(log, st)
            call = m2smoke.audit_call(ctx.audit)
            checks = m2smoke.quote_checks(receipt, lambda w, q: m2tool.locate_quote(ctx, call, w, q, wh))
            m2pilot._save(_vfile(key), {"checks": checks})
            out["receipts"] += 1
            out["quotes"] += len(checks)
            out.update(f"quote_{c['status']}" for c in checks)
    return dict(out)


def _receipt_holders(a: dict) -> list[str]:
    """The final auditor attempt and, when present, the adjudicator."""
    return [a["attempts"][-1]] + ([a["adjudicator"]] if a.get("adjudicator") else [])


def _item_of(item: str) -> dict:
    return json.loads((config.DATA / "m2" / "items" / f"{item}.json").read_text(encoding="utf-8"))


def _issue_verifier(stage: str, item: str, label: str, questions: list[dict], for_key: str) -> str:
    it = _item_of(item)
    audit = f"{item}-V{label}"
    have = [k for k in m2pilot.agents() if k.startswith(audit + "#")]
    tok = m2items.issue_token("verifier", audit, item=item, attempt=len(have) + 1)
    tsha = m2prompts.write_task(tok, "verifier", m2prompts.verifier_task_text(it, questions),
                                exempt=m2prompts.verifier_exempt(it, questions), questions=questions)
    key = f"{audit}#{len(have) + 1}"
    m2pilot.register(stage, key, "verifier", tok, tsha, item=item, verifies=for_key, questions=questions)
    return key


def verifiers_step() -> dict:
    """Step 2: one verifier per checked receipt; its questions come from the receipt (7)."""
    au = audits()
    stage = m2pilot.next_stage("verifiers")
    n = 0
    for audit, a in sorted(au.items()):
        key = a["attempts"][-1]
        if a.get("verifier_for") == key or script_checks(key) is None:
            continue
        _ctx, receipt = receipt_of(key)
        qs = m2prompts.verifier_questions(receipt)
        a["verifier_for"] = key
        a["verifier"] = _issue_verifier(stage, a["item"], a["slot"], qs, key) if qs else None
        n += bool(qs)
    _save_audits(au)
    return {"stage": stage if n else None, "agents": n}


def _script_map(agent_key: str) -> dict:
    return {(c["rating_index"], c["quote_index"]): c for c in (script_checks(agent_key) or {}).get("checks", [])}


def outcomes_of(a: dict) -> list[dict] | None:
    """The receipt's outcomes per (quote, slot); None until its verifier has answered."""
    key = a["attempts"][-1]
    if a.get("verifier_for") != key:
        return None
    if a.get("verifier") is None:
        return []
    ans = m2pilot.answer_of(a["verifier"])
    if ans is None:
        return None
    qs = m2pilot.agents()[a["verifier"]]["questions"]
    by = {x.get("id"): x for x in ans.get("answers") or [] if isinstance(x, dict)}
    return m2score.outcomes(qs, _script_map(key), by)


def outcomes_step() -> dict:
    au = audits()
    out = Counter()
    for item in sorted({a["item"] for a in au.values()}):
        ab = [au.get(f"{item}-{s}") for s in SLOTS]
        if not all(ab):
            continue
        outs = [outcomes_of(a) for a in ab]
        if any(o is None for o in outs):
            out["waiting"] += 1
            continue
        ra, rb = (receipt_of(a["attempts"][-1])[1] for a in ab)
        for a, o in zip(ab, outs):
            m2pilot._save(f"outcomes/{a['attempts'][-1].replace('#', '.')}.json", o)
        need = m2score.needs_adjudication(ra, rb, outs[0], outs[1])
        ab[0]["needs_adjudication"] = need
        out["adjudicate" if need else "agreed"] += 1
    _save_audits(au)
    return dict(out)


def _task_outs(outs: list[dict]) -> list[dict]:
    return [{"work": o["work"], "quote_index": o["quote_index"], "slot": o["slot"], "outcome": o["outcome"]}
            for o in outs]


def adjudicators_step() -> dict:
    au = audits()
    stage = m2pilot.next_stage("adjudicators")
    n = 0
    for audit, a in sorted(au.items()):
        if a["slot"] != "A" or not a.get("needs_adjudication") or a.get("adjudicator"):
            continue
        b = au[f"{a['item']}-B"]
        reads = [m2tool.load_ctx(_token(x["attempts"][-1])).k for x in (a, b)]
        text = m2prompts.adjudicator_task_text([_task_outs(outcomes_of(x) or []) for x in (a, b)])
        tok = m2items.issue_token("adjudicator", f"{a['item']}-J", item=a["item"], reads=reads)
        tsha = m2prompts.write_task(tok, "adjudicator", text)
        key = f"{a['item']}-J#1"
        m2pilot.register(stage, key, "adjudicator", tok, tsha, item=a["item"])
        a["adjudicator"] = key
        n += 1
    _save_audits(au)
    return {"stage": stage if n else None, "agents": n}


def adjverify_step() -> dict:
    """Protocol 8 step 5: the adjudicator's tuples already verified for A or B inherit (A first); the
    rest go to one fresh verifier."""
    au = audits()
    stage = m2pilot.next_stage("adjverify")
    n = 0
    for audit, a in sorted(au.items()):
        j = a.get("adjudicator")
        if a["slot"] != "A" or not j or a.get("adj_verifier_for") == j:
            continue
        _ctx, rj = receipt_of(j)
        if rj is None or script_checks(j) is None:
            continue
        b = au[f"{a['item']}-B"]
        jq = m2prompts.verifier_questions(rj)
        prior = [(m2pilot.agents()[x["verifier"]]["questions"] if x.get("verifier") else [], outcomes_of(x) or [])
                 for x in (a, b)]
        new, inherited = m2score.inherit(jq, prior)
        a["adj_verifier_for"] = j
        a["adj_inherited"] = inherited
        a["adj_questions"] = jq
        a["adj_verifier"] = _issue_verifier(stage, a["item"], "J", new, j) if new else None
        n += bool(new)
    _save_audits(au)
    return {"stage": stage if n else None, "agents": n}


def adjudicator_outcomes(a: dict) -> list[dict] | None:
    if not a.get("adj_verifier_for"):
        return None
    new_outs = []
    if a.get("adj_verifier"):
        ans = m2pilot.answer_of(a["adj_verifier"])
        if ans is None:
            return None
        qs = m2pilot.agents()[a["adj_verifier"]]["questions"]
        new_outs = m2score.outcomes(qs, _script_map(a["adjudicator"]),
                                    {x.get("id"): x for x in ans.get("answers") or [] if isinstance(x, dict)})
    return m2score.merged_outs(a["adj_questions"], a["adj_inherited"], new_outs)


def status_step() -> dict:
    au = audits()
    st = Counter()
    for audit, a in au.items():
        _c, r = receipt_of(a["attempts"][-1])
        st["receipts"] += r is not None
        st["checked"] += script_checks(a["attempts"][-1]) is not None
        st["outcomes"] += outcomes_of(a) is not None
        st["reruns"] += len(a["attempts"]) - 1
    items = sorted({a["item"] for a in au.values()})
    st["items"] = len(items)
    st["adjudications"] = sum(1 for a in au.values() if a.get("adjudicator"))
    return dict(st)


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    step, rest = (argv[0] if argv else ""), argv[1:]
    simple = {"verify": verify_step, "verifiers": verifiers_step, "outcomes": outcomes_step,
              "adjudicators": adjudicators_step, "adjverify": adjverify_step, "status": status_step}
    if step in simple and not rest:
        print(json.dumps(simple[step](), sort_keys=True))
        return 0
    if step == "auditors" and rest:
        print(json.dumps(auditors_step(rest), sort_keys=True))
        return 0
    if step == "rerun" and len(rest) == 1:
        print(json.dumps(rerun_step(rest[0]), sort_keys=True))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
