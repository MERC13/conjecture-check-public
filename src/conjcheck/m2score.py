"""M2 verification outcomes and scoring (protocol 7-9).

Pure functions over receipts, query logs, verifier answers and the key; nothing here touches the
network or the private folder. Scoring runs only after the freeze manifest is committed (protocol 12).
"""
from __future__ import annotations

import math
from collections import Counter

from . import m2, search

# ---------------------------------------------------------------- verification (protocol 7)


def quote_outcome(script: dict | None, answer: dict | None, asked_applies: bool) -> str:
    """verified / not_supported / unverified for one (quote, slot)."""
    s = (script or {}).get("status")
    a = answer or {}
    if (s == "absent" or a.get("present") == "no" or a.get("supports") == "no"
            or (asked_applies and a.get("applies_to_result") == "no")):
        return "not_supported"
    if (s == "found" and a.get("present") == "yes" and a.get("supports") == "yes"
            and (not asked_applies or a.get("applies_to_result") == "yes")):
        return "verified"
    return "unverified"


def outcomes(questions: list[dict], script: dict, answers: dict) -> list[dict]:
    """questions from m2prompts.verifier_questions; script maps (rating_index, quote_index) to the
    quote-check result; answers maps question id to the verifier's answer."""
    out = []
    for q in questions:
        a = answers.get(q["id"])
        out.append({"id": q["id"], "rating_index": q["rating_index"], "work": q["work"], "quote_index": q["quote_index"],
                    "slot": q["slot"],
                    "outcome": quote_outcome(script.get((q["rating_index"], q["quote_index"])), a,
                                             bool(q.get("result_quote"))),
                    "credited": bool(q.get("ask_credited") and (a or {}).get("credited") == "credited")})
    return out


def verified_rating(rating: dict, outs: list[dict], item: dict, mode: str = "primary") -> str:
    """The work's rating recomputed with unverified quoted slots set to not_stated (primary: a slot
    counts if any of its quotes is verified; secondary: it drops only if all its quotes are
    not_supported). A result credited to another work makes the basis attributed."""
    if rating.get("rating") not in ("close", "related"):
        return rating.get("rating") or "unrelated"
    slots = dict(rating["slots"])
    for s, v in rating["slots"].items():
        if v not in m2.QUOTED_SLOT_VALUES:
            continue
        got = [o["outcome"] for o in outs if o["slot"] == s]
        keep = ("verified" in got) if mode == "primary" else (not got or any(g != "not_supported" for g in got))
        if not keep:
            slots[s] = "not_stated"
    basis = "attributed" if any(o.get("credited") for o in outs) else rating["basis"]
    return m2.rate(slots, basis, direction_applicable=m2.has_direction((item.get("slots") or {}).get("direction_or_number")),
                   lineage_known=item.get("lineage") is not None)


def outs_for(outs: list[dict], ri: int) -> list[dict]:
    return [o for o in outs if o["rating_index"] == ri]


# ---------------------------------------------------------------- adjudication and final result (protocol 8)

def _fold_text(t: str | None) -> str:
    return " ".join((t or "").split()).casefold()


def tuple_key(q: dict) -> tuple:
    """A verified (work, text, slot, value) tuple (protocol 8 step 5), with the result sentence a taxon or
    entity question was paired with and whether `credited` was asked, since both change the answer."""
    return (norm(q.get("work")), _fold_text(q.get("quote")), q.get("slot"), q.get("value"),
            _fold_text(q.get("result_quote")), bool(q.get("ask_credited")))


def inherit(j_questions: list[dict], prior: list[tuple[list[dict], list[dict]]]) -> tuple[list[dict], dict]:
    """Split the adjudicator's questions into new ones (to verify) and outcomes inherited from the
    auditors' verification, by question id. `prior` is [(questions, outs)] for A and B, aligned."""
    known: dict[tuple, dict] = {}
    for qs, outs in prior:
        by_id = {o.get("id"): o for o in outs}
        for q in qs:
            o = by_id.get(q["id"])
            if o is not None:
                known.setdefault(tuple_key(q), o)
    new, got = [], {}
    for q in j_questions:
        o = known.get(tuple_key(q))
        if o is None:
            new.append(q)
        else:
            got[q["id"]] = o
    return new, got


def merged_outs(j_questions: list[dict], inherited: dict, new_outs: list[dict]) -> list[dict]:
    """The adjudicator's full outcomes in its own indexing: inherited ones plus the new verification.
    Raises if any question has no outcome."""
    by_id = {o["id"]: o for o in new_outs}
    out = []
    for q in j_questions:
        o = inherited.get(q["id"]) or by_id.get(q["id"])
        if o is None:
            raise ValueError(f"adjudicator question {q['id']} has no outcome")
        out.append(dict(o, id=q["id"], rating_index=q["rating_index"], work=q["work"],
                        quote_index=q["quote_index"], slot=q["slot"]))
    return out

def needs_adjudication(ra: dict, rb: dict, oa: list[dict], ob: list[dict]) -> bool:
    if ra.get("label") != rb.get("label"):
        return True
    if ra.get("label") == "close":
        for r, outs in ((ra, oa), (rb, ob)):
            closes = [i for i, x in enumerate(r.get("ratings") or []) if x.get("rating") == "close"]
            if closes and all(any(o["outcome"] == "not_supported" for o in outs_for(outs, i)) for i in closes):
                return True
    return False


# ---------------------------------------------------------------- matching (protocol 9)

def norm(x: str | None) -> str | None:
    """A cited identifier in canonical form (search.norm_id), or as given if it is not one."""
    if not x:
        return x
    try:
        return search.norm_id(str(x))
    except search.ToolError:
        return str(x)


def title_key(title: str | None, first_author: str | None) -> str | None:
    """The protocol 9 fallback: normalised title plus the first author's surname, as one id-like key.
    `first_author` is in Europe PMC's "Surname Initials" form (the first author of `authorString`)."""
    t = " ".join("".join(ch if ch.isalnum() else " " for ch in (title or "").casefold()).split())
    a = "".join(ch for ch in ((first_author or "").split(",")[0].strip().split(" ") or [""])[0].casefold()
                if ch.isalpha())
    return f"title:{t}|{a}" if t and a else None


def ids_seen(work: str, logs: list[list[dict]], expand=None) -> set[str]:
    """Every identifier the logs recorded for the hit or open that carries `work`, in canonical form;
    with `expand` (a single-work lookup: id -> set of ids and title keys), its expansion too."""
    work = norm(work)
    out = {work}
    for log in logs:
        for rec in log:
            for blk in (rec.get("hits") or []) + [rec.get("opened") or {}]:
                ids = blk.get("ids") if isinstance(blk, dict) else None
                if ids and work in ids:
                    out |= set(ids)
    if expand is not None:
        for x in sorted(i for i in out if i):
            out |= set(expand(x) or ())
    return out


def catches(receipt: dict, outs: list[dict], log: list[dict], item: dict, target: set[str],
            logs: list[list[dict]], expand=None) -> list[dict]:
    """Works in a receipt rated close whose identifiers meet `target` (a key version set)."""
    unlisted_opened = set()
    for rec in log:
        if rec.get("unlisted") and not rec.get("refused"):
            unlisted_opened |= set(((rec.get("opened") or {}).get("ids")) or [rec.get("work")])
    out = []
    for i, r in enumerate(receipt.get("ratings") or []):
        if r.get("rating") != "close":
            continue
        ids = ids_seen(r.get("work"), logs, expand) | ids_seen(r.get("version") or r.get("work"), logs, expand)
        if not ids & target:
            continue
        o = outs_for(outs, i)
        out.append({"work": r.get("work"), "primary": verified_rating(r, o, item, "primary") == "close",
                    "secondary": verified_rating(r, o, item, "secondary") == "close",
                    "unlisted": bool(ids & unlisted_opened), "taxon": r["slots"].get("taxon"),
                    "direction": r["slots"].get("direction"), "all_verified": bool(o) and all(
                        x["outcome"] == "verified" for x in o)})
    return out


ROUTES = {"R1", "R2", "R3", "R4", "R5", "R6", "R7", "free"}


def expand_target(target: set[str], expand=None) -> set[str]:
    """The key's version identifiers plus, with `expand`, every identifier a single-work lookup gives
    for them, so a logged hit that carries only another identifier of a version still matches
    (protocol 9). Expanding the key's few identifiers costs a handful of lookups per item."""
    out = {norm(x) for x in target if x}
    if expand is not None:
        for x in sorted(i for i in out if i and not i.startswith("title:")):
            out |= set(expand(x) or ())
    return out


def routes_with(target: set[str], log: list[dict]) -> set[str]:
    """Routes whose lists held the target: searches, references, data inputs, chaining. An open,
    full text or quote check is not a route (its `hits` are the opened work itself). `target`
    should already be expanded (expand_target)."""
    out = set()
    for rec in log:
        if rec.get("refused") or rec.get("cmd") in ("open", "fulltext", "quote-check") or rec.get("route") not in ROUTES:
            continue
        for h in rec.get("hits") or []:
            if {norm(x) for x in (h.get("ids") or [h.get("id")]) if x} & target and rec.get("route"):
                out.add(rec["route"])
    return out


# ---------------------------------------------------------------- one item (protocol 9)

def evaluate(item: dict, key: dict, a: dict, b: dict, j: dict | None = None, same_finding: set[str] = frozenset(),
             expand=None) -> dict:
    """a, b, j: {'receipt', 'outs', 'log'} for auditor A, auditor B and the adjudicator (if any); the
    adjudicator's outs must be complete (merged_outs). key: {'kind', 'versions': {'ids': [...]},
    'title_keys': [...]} plus the flags used to filter recall. `expand`: a single-work lookup."""
    vs = key.get("versions") or {}
    target = ({norm(x) for x in vs.get("ids") or []} | set(vs.get("title_keys") or [])
              | set(key.get("title_keys") or []))
    target_x = expand_target(target, expand)          # for routes and stages, which read the logs only
    logs = [x["log"] for x in (a, b, j) if x]
    per = {}
    for name, x in (("A", a), ("B", b), ("J", j)):
        if x:
            per[name] = {"label": x["receipt"].get("label"),
                         "catches": catches(x["receipt"], x["outs"], x["log"], item, target, logs, expand),
                         "valid_other": catches(x["receipt"], x["outs"], x["log"], item,
                                                {norm(s) for s in same_finding}, logs, expand)
                         if same_finding else [],
                         "routes": routes_with(target_x, x["log"])}
    final = ["J"] if j else ["A", "B"]
    label = per["J"]["label"] if j else (a["receipt"].get("label") if a["receipt"].get("label") == b["receipt"].get("label")
                                          else None)
    fc = [c for n in final for c in per[n]["catches"]]
    close = label == "close"

    def hit(cs, field):
        return any(c[field] and not c["unlisted"] for c in cs)

    search_routes = {"R1", "R2", "R3", "R4", "R5"}
    ev = {
        "label": label,
        "primary": close and hit(fc, "primary"),
        "secondary": close and hit(fc, "secondary"),
        "lenient": close and bool(fc),
        "any_valid": close and (any(c["primary"] for c in fc) or any(
            c["primary"] for n in final for c in per[n]["valid_other"])),
        "unlisted_only": close and not hit(fc, "primary") and any(c["primary"] and c["unlisted"] for c in fc),
        "A": per["A"]["label"] == "close" and hit(per["A"]["catches"], "primary"),
        "B": per["B"]["label"] == "close" and hit(per["B"]["catches"], "primary"),
        "routes": sorted(set().union(*(per[n]["routes"] for n in per))),
        "stages": {
            "in_hits": any(per[n]["routes"] for n in per),
            "opened": any(bool(ids_seen_opened(target_x, x["log"])) for x in (a, b, j) if x),
            "rated_close_by_auditor": bool(per["A"]["catches"] or per["B"]["catches"]),
            "cited_with_quotes": any(r.get("quotes") and (ids_seen(r.get("work"), logs, expand) & target)
                                     for x in (a, b, j) if x for r in x["receipt"].get("ratings") or []),
            "final_close": bool(fc),
        },
        "close_taxon_types": sorted({c["taxon"] for c in fc}),
        "final_catches": fc,
    }
    ev["hits_only"] = ev["primary"] and bool(set(ev["routes"]) & search_routes)
    ev["either"] = ev["A"] or ev["B"]
    return ev


def unmatched_close(receipts: list[dict], target: set[str], logs: list[list[dict]], expand=None) -> list[str]:
    """Close citations on a control that match no version of the source after expansion: they go to
    the fresh matching agent (protocol 9)."""
    out = []
    for rc in receipts:
        for r in rc.get("ratings") or []:
            if isinstance(r, dict) and r.get("rating") == "close":
                ids = ids_seen(r.get("work"), logs, expand) | ids_seen(r.get("version") or r.get("work"), logs, expand)
                if not ids & target:
                    out.append(norm(r.get("work")))
    return sorted(set(out))


def ids_seen_opened(target: set[str], log: list[dict]) -> set[str]:
    out = set()
    for rec in log:
        ids = {norm(x) for x in ((rec.get("opened") or {}).get("ids")) or [] if x}
        if ids & target and not rec.get("refused"):
            out |= ids
    return out


# ---------------------------------------------------------------- negatives (protocol 9)

def close_work_exempt(c: dict, judged_specific: bool) -> bool:
    return (c["taxon"] in ("same", "narrower") and c["direction"] in ("same", "not_applicable")
            and c["all_verified"] and judged_specific)


def negative_result(label: str | None, final_close_works: list[dict], judged: dict) -> dict:
    """final_close_works: per close work {'work', 'taxon', 'direction', 'all_verified'}; judged maps work
    to the fresh agent's yes/no on 'reports the negative's claim specifically'."""
    close = label == "close"
    exempt = close and bool(final_close_works) and all(close_work_exempt(c, bool(judged.get(c["work"])))
                                                       for c in final_close_works)
    return {"close": close, "exempt": exempt}


# ---------------------------------------------------------------- statistics

def wilson(k: int, n: int, z: float = 1.959964) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (max(0.0, c - h), min(1.0, c + h))


def share(evs: list[dict], field: str) -> dict:
    k, n = sum(1 for e in evs if e[field]), len(evs)
    lo, hi = wilson(k, n)
    return {"k": k, "n": n, "lo": round(lo, 3), "hi": round(hi, 3)}


LABELS = ("close", "related", "unrelated")


def agreement(pairs: list[tuple[str, str]]) -> dict:
    """3x3 table, raw agreement, PABAK (3*po-1)/2 and Cohen's kappa for (A label, B label) pairs."""
    n = len(pairs)
    table = {a: {b: sum(1 for x, y in pairs if (x, y) == (a, b)) for b in LABELS} for a in LABELS}
    if n == 0:
        return {"table": table, "n": 0}
    po = sum(1 for x, y in pairs if x == y) / n
    ca, cb = Counter(x for x, _ in pairs), Counter(y for _, y in pairs)
    pe = sum(ca[lab] * cb[lab] for lab in LABELS) / (n * n)
    kappa = None if pe == 1 else (po - pe) / (1 - pe)
    return {"table": table, "n": n, "raw": round(po, 3), "pabak": round((3 * po - 1) / 2, 3),
            "kappa": None if kappa is None else round(kappa, 3)}


SITE_SENTENCE = ("In a blinded pilot, our search found the published source for {p} of 15 restated findings (95% "
                 "interval {lo}–{hi}; recent {r}/8, older {o}/7) and labelled {c} of {n} near-miss restatements as "
                 "close. The restated findings are computational results stated in the abstracts of works indexed by "
                 "Europe PMC; the figure does not cover work outside the sources searched, results stated only in "
                 "full text, or highly cited older work.")


def site_sentence(controls: list[dict], strata: list[str], neg: list[dict]) -> str:
    """controls: evaluations of the 15 controls; strata: their strata in the same order; neg: negative
    results. Numbers are primary recall and the non-exempt close-on-negative count (protocol 9)."""
    p = sum(1 for e in controls if e["primary"])
    lo, hi = wilson(p, len(controls))
    r = sum(1 for e, s in zip(controls, strata) if s == "recent" and e["primary"])
    o = sum(1 for e, s in zip(controls, strata) if s == "older" and e["primary"])
    ne = [x for x in neg if not x["exempt"]]
    text = SITE_SENTENCE.format(p=p, lo=f"{lo:.2f}", hi=f"{hi:.2f}", r=r, o=o, c=sum(1 for x in ne if x["close"]),
                                n=len(ne))
    if m2.lint(text):
        raise ValueError(f"site sentence fails the wording lint: {m2.lint(text)}")
    return text
