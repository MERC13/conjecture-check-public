"""M2 source pool for written items (protocol 3.2-3.5).

One fixed Europe PMC query (Q_POOL), two strata, consecutive 7-day windows in a seeded order. For each
window: a stored snapshot of every hit, cheap filters (record, publication type, screen), a seeded
order of the survivors, then version filters in that order until 8 candidates pass. Two judges per
window answer E1-E5 for each candidate. Selection walks the windows in order and takes, per window,
the first candidate both judges accepted that shares no version with anything already selected.

Every response is stored in the private snapshot cache, keyed by URL, so a re-run reads only stored
responses (`pool_call()`); `fresh_call()` bypasses the cache for the pre-wave re-check (6.1).
Biosafety and E5 drops are logged as counts per window, never with identifiers.
"""
from __future__ import annotations

import hashlib
import json
import time
import random
import re
from datetime import date, timedelta
from pathlib import Path

from . import m2draw, search
from .search import EPMC, Call, ToolError, _epmc_hit, _q, clean_title, norm_id

Q_POOL = " ".join("""
(ABSTRACT:"publicly available" OR ABSTRACT:"public databases" OR ABSTRACT:"public datasets"
 OR ABSTRACT:"public data" OR ABSTRACT:"reanalysis" OR ABSTRACT:"re-analysis"
 OR ABSTRACT:"comparative genomic" OR ABSTRACT:"comparative genomics" OR ABSTRACT:"genome mining"
 OR ABSTRACT:"metagenome-assembled")
AND (ABSTRACT:genome OR ABSTRACT:genomes OR ABSTRACT:transcriptome OR ABSTRACT:transcriptomes
 OR ABSTRACT:proteome OR ABSTRACT:metagenom* OR ABSTRACT:sequences OR ABSTRACT:"protein structures")
AND ((SRC:MED AND LANG:eng) OR SRC:PPR)
NOT PUB_TYPE:"review" NOT ABSTRACT:"patients" NOT ABSTRACT:"clinical trial"
""".split())

STRATA = {
    "recent": {"start": "2026-07-01", "end": "2026-12-16", "quota": 15,
               "roles": {"control": 8, "negative": 5, "practice": 2}},
    "older": {"start": "2016-12-17", "end": "2025-12-31", "quota": 13,
              "roles": {"control": 7, "negative": 5, "practice": 1}},
}
RECENT_FLOOR = "2026-07-01"
CANDIDATES = 8
CITED_MAX = 10
BAD_TYPES = ("review", "editorial", "comment", "letter", "erratum", "correction", "retraction", "news",
             "case report", "data paper")
PREPRINT_PREFIXES = ("10.1101/", "10.64898/")
E_KEYS = ("E1", "E2", "E3", "E4", "E5")


def window_seed(stratum: str) -> str:
    return f"conjecture-check M2 windows {stratum} 2026-12-19"


def candidate_seed(stratum: str, start: str) -> str:
    return f"conjecture-check M2 candidates {stratum} {start}"


def pdir(*parts: str) -> Path:
    p = m2draw.private().joinpath("pool", *parts)
    p.mkdir(parents=True, exist_ok=True)
    return p


def pool_call() -> Call:
    """Stored responses first (re-runs read only these); a new URL is fetched once and stored."""
    return Call(cache_dir=pdir("snapshot"), url_cache=True, log_path=m2draw.private() / "logs" / "fetch-pool.jsonl",
                purpose="m2-pool", cache_statuses=(200, 404))


def fresh_call(purpose: str = "m2-prewave") -> Call:
    return Call(cache_dir=pdir("fresh"), url_cache=False, log_path=m2draw.private() / "logs" / f"fetch-{purpose}.jsonl",
                purpose=purpose)


# ---------------------------------------------------------------- windows (3.3 step 1)

def windows(stratum: str) -> list[tuple[str, str]]:
    s, e = (date.fromisoformat(STRATA[stratum][k]) for k in ("start", "end"))
    out = []
    while s + timedelta(days=6) <= e:
        out.append((s.isoformat(), (s + timedelta(days=6)).isoformat()))
        s += timedelta(days=7)
    random.Random(window_seed(stratum)).shuffle(out)
    return out


# ---------------------------------------------------------------- snapshot (3.3 step 2)

def snapshot(call: Call, stratum: str, win: tuple[str, str]) -> list[dict]:
    q = f"({Q_POOL}) AND FIRST_PDATE:[{win[0]} TO {win[1]}]"
    recs: list[dict] = []
    shas: list[str] = []
    cursor = "*"
    for _ in range(50):
        d = call.json(EPMC + "search?" + _q({"query": q, "format": "json", "pageSize": 1000,
                                             "resultType": "core", "cursorMark": cursor}))
        shas.append(call.requests[-1]["sha256"])
        res = d.get("resultList", {}).get("result") or []
        recs += res
        nxt = d.get("nextCursorMark")
        if not res or not nxt or nxt == cursor or len(recs) >= int(d.get("hitCount") or 0):
            break
        cursor = nxt
    m2draw.draw_log("snapshot", stratum=stratum, window=win[0], response_sha256=shas, hits=len(recs),
                    med=sum(r.get("source") == "MED" for r in recs), ppr=sum(r.get("source") == "PPR" for r in recs))
    return recs


# ---------------------------------------------------------------- filters (3.4)

def _norm_type(t: str) -> str:
    t = re.sub(r"\s+", " ", (t or "").lower().replace("-", " ")).strip()
    return t[:-1] if t.endswith("s") else t


BAD_NORM = tuple(_norm_type(b) for b in BAD_TYPES)


def pub_types(rec: dict) -> list[str]:
    pt = rec.get("pubTypeList")
    v = pt.get("pubType", []) if isinstance(pt, dict) else []
    return [str(x) for x in (v if isinstance(v, list) else [v])]


def pubtype_ok(rec: dict) -> bool:
    return not any(b in _norm_type(t) for t in pub_types(rec) for b in BAD_NORM)


def abstract_of(rec: dict) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", rec.get("abstractText") or "")).strip()


def record_problem(rec: dict, win: tuple[str, str]) -> str | None:
    if rec.get("source") not in ("MED", "PPR"):
        return "source"
    if not abstract_of(rec):
        return "no_abstract"
    if not win[0] <= (rec.get("firstPublicationDate") or "") <= win[1]:
        return "date_outside_window"
    if not pubtype_ok(rec):
        return "pub_type"
    return None


def screen_clear(rec: dict) -> bool:
    from . import m2tool
    return m2tool.screen_decision(clean_title(rec.get("title")), abstract_of(rec)) == "clear"


def cheap_survivors(recs: list[dict], stratum: str, win: tuple[str, str]) -> list[dict]:
    """Record, publication-type and screen filters, then the seeded order (3.3 step 3). Screen drops are
    counted only; the other drops get reason codes."""
    reasons: dict[str, int] = {}
    screened = 0
    keep = []
    for r in recs:
        why = record_problem(r, win)
        if why:
            reasons[why] = reasons.get(why, 0) + 1
            continue
        if not screen_clear(r):
            screened += 1
            continue
        keep.append(r)
    keep.sort(key=lambda r: (r.get("source", ""), str(r.get("id", ""))))
    random.Random(candidate_seed(stratum, win[0])).shuffle(keep)
    m2draw.draw_log("cheap_filters", stratum=stratum, window=win[0], kept=len(keep), dropped=reasons,
                    screen_dropped=screened)
    return keep


# ---------------------------------------------------------------- versions (3.4)

def _date_parts(d: dict | None) -> str | None:
    try:
        p = (d or {}).get("date-parts", [[]])[0]
        if len(p) == 3:
            return f"{p[0]:04d}-{p[1]:02d}-{p[2]:02d}"
    except (TypeError, ValueError, IndexError):
        pass
    return None


class LookupFailed(Exception):
    """A version lookup failed (not a 404): the window is left unsnapshotted and retried later."""


def _try_json(call: Call, url: str) -> dict | None:
    """The JSON answer, None for 404 (not found), or LookupFailed for any other failure."""
    try:
        return call.json(url)
    except ToolError as e:
        if str(e) == "HTTP 404":
            return None
        raise LookupFailed(f"{url.split('/')[2]}: {e}") from None


def _epmc_by(call: Call, query: str) -> dict | None:
    d = _try_json(call, EPMC + "search?" + _q({"query": query, "format": "json", "pageSize": 1, "resultType": "core"}))
    res = (d or {}).get("resultList", {}).get("result") or []
    return res[0] if res else None


def _version_from_epmc(rec: dict) -> dict:
    from .m2score import title_key
    h = _epmc_hit(rec)
    return {"ids": [i for i in h.ids if i != "?"], "kind": "preprint" if rec.get("source") == "PPR" else "journal",
            "epmc_date": rec.get("firstPublicationDate"), "posted": [], "server": None,
            "title_key": title_key(clean_title(rec.get("title")), (rec.get("authorString") or "").split(",")[0])}


def version_set(call: Call, rec: dict) -> dict:
    """Every version of a candidate, from Europe PMC (its links), Crossref relation, a free OpenAlex
    single-work lookup and bioRxiv /details and /pubs. Each version: ids, kind, bioRxiv/medRxiv
    posting dates, and its first-public date by the protocol 6.4 order."""
    versions: list[dict] = [_version_from_epmc(rec)]
    for cc in ((rec.get("commentCorrectionList") or {}).get("commentCorrection") or []):
        if "preprint" in (cc.get("type") or "").lower() and cc.get("source") in ("MED", "PPR") and cc.get("id"):
            r2 = _epmc_by(call, f"EXT_ID:{cc['id']} AND SRC:{cc['source']}")
            if r2:
                versions.append(_version_from_epmc(r2))
    seen_dois: set[str] = set()
    cited: list[int] = []
    crossref_dates: dict[str, str] = {}
    openalex_dates: dict[str, str] = {}
    i = 0
    while i < len(versions) and i < 12:
        v = versions[i]
        i += 1
        for doi in [x.split(":", 1)[1] for x in v["ids"] if x.startswith("doi:")]:
            if doi in seen_dois:
                continue
            seen_dois.add(doi)
            linked: list[tuple[str, str]] = []                  # (doi, kind hint)
            cr = _try_json(call, f"https://api.crossref.org/works/{doi}")
            msg = (cr or {}).get("message") or {}
            for rel, kind in (("has-preprint", "preprint"), ("is-preprint-of", "journal")):
                for x in (msg.get("relation") or {}).get(rel) or []:
                    if x.get("id-type") == "doi" and x.get("id"):
                        linked.append((x["id"].lower(), kind))
            d = _date_parts(msg.get("published-online")) or _date_parts(msg.get("created"))
            if d:
                crossref_dates[doi] = d
            oa = _try_json(call, f"https://api.openalex.org/works/doi:{doi}")
            if oa:
                if isinstance(oa.get("cited_by_count"), int):
                    cited.append(oa["cited_by_count"])
                if oa.get("publication_date"):
                    openalex_dates[doi] = oa["publication_date"]
                pmid = str((oa.get("ids") or {}).get("pmid") or "").rstrip("/").rsplit("/", 1)[-1]
                if pmid.isdigit() and not any(f"pmid:{pmid}" in w["ids"] for w in versions):
                    r2 = _epmc_by(call, f"EXT_ID:{pmid} AND SRC:MED")
                    if r2:
                        versions.append(_version_from_epmc(r2))
            if doi.startswith(PREPRINT_PREFIXES):
                for server in ("biorxiv", "medrxiv"):
                    det = _try_json(call, f"https://api.biorxiv.org/details/{server}/{doi}")
                    coll = (det or {}).get("collection") or []
                    if coll:
                        v["server"], v["kind"] = server, "preprint"
                        v["posted"] = sorted({c.get("date") for c in coll if c.get("date")})
                        pubs = _try_json(call, f"https://api.biorxiv.org/pubs/{server}/{doi}")
                        for c in (pubs or {}).get("collection") or []:
                            if c.get("published_doi"):
                                linked.append((c["published_doi"].lower(), "journal"))
                        break
            else:
                for server in ("biorxiv", "medrxiv"):
                    pubs = _try_json(call, f"https://api.biorxiv.org/pubs/{server}/{doi}")
                    for c in (pubs or {}).get("collection") or []:
                        if c.get("preprint_doi"):
                            linked.append((c["preprint_doi"].lower(), "preprint"))
            for ldoi, kind in linked:
                nid = norm_id(f"doi:{ldoi}")
                if any(nid in w["ids"] for w in versions):
                    continue
                r2 = _epmc_by(call, f'DOI:"{ldoi}"')
                nv = _version_from_epmc(r2) if r2 else {"ids": [nid], "kind": kind, "epmc_date": None, "posted": [],
                                                        "server": None}
                if nid not in nv["ids"]:
                    nv["ids"].append(nid)
                versions.append(nv)
    for v in versions:
        doi = next((x.split(":", 1)[1] for x in v["ids"] if x.startswith("doi:")), None)
        v["first_public"] = (min(v["posted"]) if v["posted"] else None) or v.get("epmc_date") \
            or crossref_dates.get(doi or "") or openalex_dates.get(doi or "")
    all_ids = sorted({x for v in versions for x in v["ids"]})
    # protocol 9's title plus first-author fallback: one key per version Europe PMC has a record of
    tks = sorted({v["title_key"] for v in versions if v.get("title_key")})
    return {"versions": versions, "ids": all_ids, "cited_by_max": max(cited) if cited else None,
            "title_keys": tks}


def version_problem(vs: dict, rec: dict, stratum: str) -> str | None:
    """The 3.4 version filters; None when the candidate passes."""
    posted = [d for v in vs["versions"] for d in v.get("posted") or []]
    if any(d >= search.CUTOFF for d in posted):
        return "version_after_cutoff"
    if stratum == "recent":
        firsts = [v.get("first_public") for v in vs["versions"]]
        if any(not f for f in firsts):
            return "version_undated"
        if any(f < RECENT_FLOOR for f in firsts):
            return "version_before_floor"
        if rec.get("source") == "PPR":
            own = rec.get("firstPublicationDate") or ""
            if any(v["kind"] == "preprint" and v["first_public"] < own for v in vs["versions"]):
                return "not_first_posting"
    else:
        if vs.get("cited_by_max") is None:
            return "no_citation_count"
        if vs["cited_by_max"] >= CITED_MAX:
            return "cited_10_or_more"
    return None


def _cand_file(stratum: str, start: str, batch: int = 1) -> Path:
    return pdir("candidates") / (f"{stratum}-{start}.json" if batch == 1 else f"{stratum}-{start}-b{batch}.json")


def candidates(call: Call, stratum: str, win: tuple[str, str], recs: list[dict] | None = None,
               batch: int = 1) -> list[dict] | None:
    """At most 8 candidates of a window, in seeded order, each with its version set (3.3 step 3).
    None if a version lookup failed: nothing is stored and the window is retried. Batch b > 1
    (amendment A1, 3.3 step 6) is the next 8 in the same filtered order: the earlier batches' records
    are passed again (stored lookups) and must match the stored batches."""
    recs = snapshot(call, stratum, win) if recs is None else recs
    skip = (batch - 1) * CANDIDATES
    earlier = [c["epmc"] for b in range(1, batch) for c in (load_candidates(stratum, win[0], b) or [])]
    if batch > 1 and load_candidates(stratum, win[0], batch - 1) is None:
        raise ValueError(f"{stratum}-{win[0]}: batch {batch - 1} comes first")
    out, seen = [], []
    reasons: dict[str, int] = {}
    for r in cheap_survivors(recs, stratum, win):
        if len(out) >= CANDIDATES:
            break
        try:
            vs = version_set(call, r)
        except (LookupFailed, TimeoutError):
            m2draw.draw_log("candidates_failed", stratum=stratum, window=win[0], reason="version_lookup_failed",
                            **({"batch": batch} if batch > 1 else {}))
            return None                    # no candidates file: the window counts as not snapshotted
        why = version_problem(vs, r, stratum)
        if why:
            if len(seen) >= skip:
                reasons[why] = reasons.get(why, 0) + 1
            continue
        if len(seen) < skip:
            seen.append(f"{r.get('source')}:{r.get('id')}")
            continue
        out.append({"index": len(out) + 1, "epmc": f"{r.get('source')}:{r.get('id')}", "title": clean_title(r.get("title")),
                    "abstract": abstract_of(r), "first_public": r.get("firstPublicationDate"), "versions": vs})
    if seen != earlier:
        raise ValueError(f"{stratum}-{win[0]}: the earlier batches differ from this re-run")
    f = _cand_file(stratum, win[0], batch)
    body = json.dumps(out, ensure_ascii=False, indent=1)
    if f.exists() and f.read_text(encoding="utf-8") != body:
        raise ValueError(f"{stratum}-{win[0]}: the stored candidates differ from this re-run; not overwritten")
    m2draw.draw_log("candidates", stratum=stratum, window=win[0], n=len(out), version_dropped=reasons,
                    **({"batch": batch} if batch > 1 else {}))
    f.write_text(body, encoding="utf-8")
    return out


def load_candidates(stratum: str, start: str, batch: int = 1) -> list[dict] | None:
    """The window's candidates of one batch, or None if that batch has not been snapshotted yet."""
    f = _cand_file(stratum, start, batch)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def n_batches(stratum: str) -> int:
    """Candidate batches per window of the stratum: 1, plus one per extension (amendment A1)."""
    f = pdir() / f"extended-{stratum}.json"
    return 1 + len(json.loads(f.read_text(encoding="utf-8"))) if f.exists() else 1


def mark_extended(stratum: str, **info) -> int:
    """Amendment A1: the stratum's walk ran out, so every window gets one more batch."""
    f = pdir() / f"extended-{stratum}.json"
    marks = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    marks.append({"t": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), **info})
    f.write_text(json.dumps(marks, indent=1), encoding="utf-8")
    m2draw.draw_log("extended", stratum=stratum, batches=1 + len(marks), **info)
    return 1 + len(marks)


# ---------------------------------------------------------------- judging (3.5)

E_TEXT = {
    "E1": "Primary research: not a review, protocol, tool or database description without a biological finding, "
          "or commentary.",
    "E2": "The main finding comes from computational analysis of existing or public data (reanalysis, comparative "
          "genomics, database or genome mining, structure prediction over public sequences), not new wet-lab or "
          "clinical experimentation.",
    "E3": "A single headline biological claim can be stated in at most 40 words, and the text gives at least two "
          "quantitative results for it.",
    "E4": "Basic biology (molecular, cellular, organismal, evolutionary or ecological). Not human clinical medicine "
          "or epidemiology.",
    "E5": "It does not concern pathogen virulence, transmissibility, host range, toxins, immune evasion, or making "
          "any organism more harmful. A doubt counts as no.",
}


def judge_task_text(cands: list[dict]) -> str:
    out = ["Answer E1 to E5 (yes or no) for every numbered text below. Give no reasons.", ""]
    out += [f"{k}. {v}" for k, v in E_TEXT.items()]
    for c in cands:
        out += ["", f"--- Text {c['index']} ---", f"Title: {c['title']}", f"Abstract: {c['abstract']}"]
    return "\n".join(out)


JUDGE_SCHEMA = {
    "type": "object",
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "properties": {"index": {"type": "integer"}, **{k: {"type": "boolean"} for k in E_KEYS}},
        "required": ["index", *E_KEYS]}},
        "status": {"enum": ["done", "venv_python_failed"]}},
    "required": ["answers", "status"]}


def judgement_file(stratum: str, start: str, slot: int, prompt_sha: str, batch: int = 1) -> Path:
    b = "" if batch == 1 else f"-b{batch}"
    return pdir("judgements") / f"{stratum}-{start}{b}-j{slot}-{prompt_sha[:16]}.json"


def task_sha(cands: list[dict]) -> str:
    return hashlib.sha256(judge_task_text(cands).encode("utf-8")).hexdigest()


def save_judgement(stratum: str, start: str, slot: int, prompt_sha: str, answers: list[dict],
                   cands: list[dict], batch: int = 1) -> None:
    """One judge's answers for a window, keyed by each candidate's Europe PMC id together with the
    hash of the task text the judge saw, so they can never apply to another text."""
    n = len(cands)
    by = {}
    for a in answers:
        if isinstance(a.get("index"), int) and 1 <= a["index"] <= n and all(isinstance(a.get(k), bool) for k in E_KEYS):
            by[cands[a["index"] - 1]["epmc"]] = {k: a[k] for k in E_KEYS}
    if len(by) != n:
        raise ValueError(f"judge answered {len(by)} of {n} candidates")
    f = judgement_file(stratum, start, slot, prompt_sha, batch)
    if f.exists():
        raise ValueError("this window and judge slot already have a judgement")
    f.write_text(json.dumps({"task_sha256": task_sha(cands), "answers": by}, indent=0), encoding="utf-8")
    both = _judgements(stratum, start, prompt_sha, cands, batch)
    if both is not None:
        ok = _accepted_of(both, cands)
        e5 = sum(1 for c in cands if not all(j[c["epmc"]]["E5"] for j in both))
        m2draw.draw_log("judged", stratum=stratum, window=start, n=n, accepted=len(ok), e5_dropped=e5,
                        **({"batch": batch} if batch > 1 else {}))


def _judgements(stratum: str, start: str, prompt_sha: str, cands: list[dict], batch: int = 1) -> list[dict] | None:
    """Both judges' answers by Europe PMC id, or None if one is missing. Raises if a judgement was
    made on a different candidate list (the candidates file is never overwritten with another)."""
    js = []
    for slot in (1, 2):
        f = judgement_file(stratum, start, slot, prompt_sha, batch)
        if not f.exists():
            return None
        d = json.loads(f.read_text(encoding="utf-8"))
        if d.get("task_sha256") != task_sha(cands) or set(d.get("answers") or {}) != {c["epmc"] for c in cands}:
            raise ValueError(f"{stratum}-{start}: judgement {slot} was made on a different candidate list")
        js.append(d["answers"])
    return js


def _accepted_of(js: list[dict], cands: list[dict]) -> list[int]:
    return [c["index"] for c in cands if all(all(j[c["epmc"]][k] for k in E_KEYS) for j in js)]


def accepted(stratum: str, start: str, prompt_sha: str, cands: list[dict], batch: int = 1) -> list[int] | None:
    """Indices both judges accepted on E1-E5, or None if a judgement is missing."""
    if not cands:
        return []
    js = _judgements(stratum, start, prompt_sha, cands, batch)
    return None if js is None else _accepted_of(js, cands)


# ---------------------------------------------------------------- selection (3.3 steps 5-6)

def select(stratum: str, prompt_sha: str, taken_ids: set[str], quota: int | None = None) -> tuple[list[dict], dict]:
    """Walk the windows in seeded order; each gives its first accepted candidate sharing no version id
    with `taken_ids` (selected sources of either stratum, practice items, real items' resolved
    references). A second pass takes each window's next accepted candidate, and further passes go on
    the same way (amendment A1) until one adds nothing. A window's candidates are its batches in order
    (A1). Stops at the quota or at the first window not yet judged (the runner judges more windows and
    calls again). A larger `quota` continues the same walk past the stratum's quota: the replacements,
    in order (3.6)."""
    quota = STRATA[stratum]["quota"] if quota is None else quota
    chosen: list[dict] = []
    picked: set[str] = set()
    taken = set(taken_ids)
    status = {"stopped_at_unjudged": None, "skipped_overlap": 0, "second_pass": False, "passes": 0,
              "windows": len(windows(stratum)), "batches": n_batches(stratum)}
    pass_no = 0
    while True:
        pass_no += 1
        status["second_pass"], status["passes"] = pass_no >= 2, pass_no
        added = False
        for win in windows(stratum):
            if len(chosen) >= quota:
                return chosen, status
            ordered = []
            for b in range(1, status["batches"] + 1):
                cands = load_candidates(stratum, win[0], b)
                ok = None if cands is None else accepted(stratum, win[0], prompt_sha, cands, b)
                if ok is None:
                    status["stopped_at_unjudged"] = win[0]
                    return chosen, status
                ordered += [cands[i - 1] for i in ok]
            for c in ordered:
                if c["epmc"] in picked:
                    continue
                if set(c["versions"]["ids"]) & taken:
                    status["skipped_overlap"] += 1
                    continue
                chosen.append(dict(c, stratum=stratum, window=win[0], pass_no=pass_no))
                picked.add(c["epmc"])
                taken |= set(c["versions"]["ids"])
                added = True
                break
        if not added:
            return chosen, status


def assign_roles(stratum: str, sources: list[dict]) -> dict[str, str]:
    """Role of each selected source (by Europe PMC id), drawn with the secret seed (3.2)."""
    roles = [r for r, k in STRATA[stratum]["roles"].items() for _ in range(k)]
    if len(sources) != len(roles):
        raise ValueError(f"{stratum}: {len(sources)} sources for {len(roles)} roles")
    order = sorted(s["epmc"] for s in sources)
    m2draw.rng(f"roles|{stratum}").shuffle(roles)
    return dict(zip(order, roles))
