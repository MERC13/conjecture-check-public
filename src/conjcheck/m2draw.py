"""M2 draws and item building (protocol 3 and 4.2).

Everything that could link an item to its kind (control, negative, real) lives in the private folder
(`.env` key M2_PRIVATE_DIR): the secret, the draw log, the key, window snapshots and the needles the
key check looks for. Only hashes of those are committed before scoring.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
import secrets
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

from . import biosafety, config, m2, pipeline, search, textnorm
from .search import Call, ToolError

REAL_SEED = "conjecture-check M2 real 2026-12-19"
REAL_N = 15
STUDY_TYPES = ("bioproject", "sra_study", "geo", "pride", "massive", "ena_study")


def study_level(acc_type: str | None, acc: str) -> bool:
    """A study-level identifier (protocol 4.1): a STUDY_TYPES type, and for GEO a series (GSE), not a
    sample, platform or dataset. Real and written items use the same rule."""
    return acc_type in STUDY_TYPES and (acc_type != "geo" or (acc or "").upper().startswith("GSE"))
CLAIM_PREFIX = re.compile(r"^\s*the entry proposes that\s*,?\s*", re.I)
ITEMS = config.DATA / "m2" / "items"


# ---------------------------------------------------------------- secret, rng, private logs

def private() -> Path:
    p = search.private_dir()
    p.mkdir(parents=True, exist_ok=True)
    return p


def make_secret() -> str:
    """Create the secret once; return its SHA-256 (the value committed)."""
    f = private() / "secret.txt"
    if not f.exists():
        f.write_text(secrets.token_hex(32), encoding="utf-8")
    return hashlib.sha256(f.read_text(encoding="utf-8").strip().encode()).hexdigest()


def rng(label: str) -> random.Random:
    sec = (private() / "secret.txt").read_text(encoding="utf-8").strip()
    return random.Random(sec + "|" + label)


def draw_log(event: str, **kw) -> None:
    rec = {"t": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event,
           "python": sys.version.split()[0], **kw}
    with open(private() / "draw.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n")


def add_needles(values: list[tuple[str, str]]) -> None:
    """Identifiers the key check must never find in a commit (source works and their versions)."""
    f = private() / "needles.json"
    cur = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
    have = {(d["kind"], d["value"]) for d in cur}
    for kind, v in values:
        if v and (kind, v) not in have:
            cur.append({"kind": kind, "value": v})
            have.add((kind, v))
    f.write_text(json.dumps(cur, indent=0), encoding="utf-8")


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ---------------------------------------------------------------- real entries (3.1)

def eligible_real() -> tuple[list[int], dict]:
    """Entries with a derived layer-2 record, not skipped by the current screen, claim judged faithful.
    Raises if the saved screen is stale."""
    scr, problems = pipeline.screen_status()
    if problems:
        raise RuntimeError("biosafety screen is stale; run `conjcheck screen` first")
    skip = {int(n) for n in scr.get("skipped", [])} | biosafety.manual_skip()
    out, unfaithful = [], []
    for p in sorted((config.DERIVED / "layer2").glob("[0-9][0-9][0-9][0-9].json")):
        n = int(p.stem)
        if n in skip or str(n) not in scr["entries"]:
            continue
        d = json.loads(p.read_text(encoding="utf-8"))
        if (d.get("entry_verdict") or {}).get("claim_faithful") is False or d.get("biosafety_concern"):
            unfaithful.append(n)
            continue
        out.append(n)
    info = {"screen_sha256": file_sha(config.DERIVED / "biosafety-screen.json"), "list_version": scr.get("list_version"),
            "eligible": len(out), "excluded_unfaithful_or_concern": len(unfaithful)}
    return out, info


def screen_changed(info: dict) -> bool:
    """True if the screen file or list version differs from those recorded at the draw (protocol 3.1:
    checked before each agent stage; the runner then recomputes and replaces any entry now skipped)."""
    scr = json.loads((config.DERIVED / "biosafety-screen.json").read_text(encoding="utf-8"))
    return (file_sha(config.DERIVED / "biosafety-screen.json") != info.get("screen_sha256")
            or scr.get("list_version") != info.get("list_version"))


def now_skipped(numbers: list[int]) -> list[int]:
    """Drawn real entries the current screen (manual list included) skips. Raises if the screen is stale."""
    scr, problems = pipeline.screen_status()
    if problems:
        raise RuntimeError("biosafety screen is stale; run `conjcheck screen` first")
    skip = {int(n) for n in scr.get("skipped", [])} | biosafety.manual_skip()
    return [n for n in numbers if n in skip]


def real_order(eligible: list[int]) -> list[int]:
    """The full permutation; the first 15 are drawn, the rest replace in order."""
    return random.Random(REAL_SEED).sample(sorted(eligible), len(eligible))


def real_draw(k: int = REAL_N) -> tuple[list[int], dict]:
    el, info = eligible_real()
    return real_order(el), info          # drawn: order[:k]; replacements: order[k], order[k+1], ...


def _ok(x: dict) -> bool:
    return x.get("script_check") == "pass" and x.get("agent_verdict") == "supported"


def text_ok(t: str) -> bool:
    """A field value an item may carry: no banned word, link, year or lint word (protocol 4.1, 11)."""
    return not (m2.BANNED.search(t) or m2.URL_RE.search(t) or m2.YEAR_RE.search(t) or m2.lint(t))


class NotBuildable(Exception):
    """The entry cannot make a valid item; the draw replaces it (3.6)."""


def method_count(build_id: str) -> int:
    """The item's number of methods (2 or 3), drawn with the secret seed, independent of kind (4.1)."""
    return rng(f"counts|{build_id}").choice(m2.METHOD_CHOICES)


def build_real_item(n: int, references: list[dict] | None = None, lineage: list[dict] | None = None,
                    nonce: str | None = None, n_methods: int | None = None) -> dict:
    """Protocol 4.2: from our own layer-2 wording only. Methods and key numbers are truncated to the
    item's counts (4.1); an entry that cannot fill them is not buildable and is replaced (3.6)."""
    n_methods = n_methods if n_methods is not None else method_count(f"real-{n}")
    d = json.loads((config.DERIVED / "layer2" / f"{n:04d}.json").read_text(encoding="utf-8"))
    e = json.loads((config.DERIVED / "entries" / f"{n:04d}.json").read_text(encoding="utf-8"))
    claim = CLAIM_PREFIX.sub("", d["claim"]["ours"]).strip()
    s = d["claim"]["slots"]
    slots = {k: (s.get(k) or {}).get("value") for k in ("taxon", "entity", "phenomenon", "direction_or_number")}
    slots["secondary"] = []
    if not text_ok(claim) or any(isinstance(v, str) and not text_ok(v) for v in slots.values()):
        raise NotBuildable("claim or slot wording")
    orgs = [o["name"] for o in d.get("organisms", []) if o.get("role") == "focal" and _ok(o) and text_ok(o["name"])][:8]
    methods = [m_["name"] for m_ in d.get("methods", []) if _ok(m_) and text_ok(m_["name"])][:n_methods]
    kn = [k for k in d.get("key_numbers", []) if _ok(k) and text_ok(k["ours"])]
    kn = [k["ours"] for k in kn if k.get("role") == "headline"] + [k["ours"] for k in kn if k.get("role") != "headline"]
    if len(methods) < n_methods or len(kn) < m2.KEY_NUMBERS:
        raise NotBuildable("too few checked methods or key numbers")
    data = [a["id"] for a in e.get("accessions", []) if study_level(a.get("type"), a.get("id", ""))
            and not a.get("inferred")][:6]
    item = {"claim": claim, "slots": slots, "lineage": lineage, "organisms": orgs, "methods": methods,
            "key_numbers": kn[:m2.KEY_NUMBERS], "data_inputs": data, "references": (references or [])[:15],
            "nonce": nonce or secrets.token_hex(16)}
    return m2.canonicalise(item)


def item_text(item: dict) -> str:
    parts = [item.get("claim") or ""] + [v for v in (item.get("slots") or {}).values() if isinstance(v, str)]
    for f in ("organisms", "methods", "key_numbers", "data_inputs"):
        parts += item.get(f) or []
    parts += [r.get("title", "") for r in item.get("references") or []]
    return "\n".join(parts)


def screen_item(item: dict) -> str:
    raw = {"title": "", "blocks": [{"section": "Summary", "heading": "", "markdown": item_text(item)}]}
    return biosafety.screen(raw, biosafety.load_list())["decision"]


# ---------------------------------------------------------------- lineage (4.1)

def taxon_id(name: str, call: Call | None = None) -> int | None:
    """Exact NCBI scientific-name resolution, else None (no guessing). Uses derived/taxa.json, then,
    with a call, the same esearch the M1 resolver uses, logged privately."""
    if not name:
        return None
    f = config.DERIVED / "taxa.json"
    names = json.loads(f.read_text(encoding="utf-8")).get("names", {}) if f.exists() else {}
    r = names.get(name)
    if r and r.get("status") == "resolved":
        return int(r["taxid"])
    if r or call is None:
        return None
    clean = name.replace('"', " ").strip()
    try:
        er = call.json(search.EUTILS + "esearch.fcgi?" + search._q(
            {"db": "taxonomy", "term": f'"{clean}"[Scientific Name]', "retmode": "json"})).get("esearchresult", {})
        ids = er.get("idlist", [])
        if not ids:
            return None
        summ = call.json(search.EUTILS + "esummary.fcgi?" + search._q(
            {"db": "taxonomy", "id": ",".join(ids[:20]), "retmode": "json"})).get("result", {})
    except ToolError:
        return None
    exact = [int(i) for i in ids[:20] if isinstance(summ.get(i), dict)
             and (summ[i].get("scientificname") or "").lower() == clean.lower()]
    return exact[0] if len(exact) == 1 else None


def fetch_lineage(call: Call, taxid: int) -> list[dict] | None:
    status, body = call.get(search.EUTILS + "efetch.fcgi?" + search._q({"db": "taxonomy", "id": taxid, "retmode": "xml"}))
    if status != 200 or not body:
        return None
    root = search._safe_xml(body)
    t = root.find("Taxon")
    if t is None:
        return None
    lin = [{"taxid": int(x.findtext("TaxId") or 0), "name": x.findtext("ScientificName"), "rank": x.findtext("Rank")}
           for x in t.findall("LineageEx/Taxon")]
    lin.append({"taxid": int(t.findtext("TaxId") or 0), "name": t.findtext("ScientificName"), "rank": t.findtext("Rank")})
    return lin


def taxon_change_ok(source_lineage: list[dict] | None, new_lineage: list[dict] | None) -> str | None:
    """None if a 4.4 taxon change is far enough from the source taxon; else why not. Both taxa need
    an exact NCBI lineage; neither may lie in the other's lineage; and the new taxon may not lie
    under the source taxon's nearest ancestor at genus rank or above (so no sister species in one genus,
    whatever species groups lie between)."""
    from .m2tool import NAMED_RANKS
    if not source_lineage or not new_lineage:
        return "both taxa need a resolved NCBI lineage (otherwise use a direction change or replace the source)"
    s_id, n_id = source_lineage[-1].get("taxid"), new_lineage[-1].get("taxid")
    s_ids = {x.get("taxid") for x in source_lineage}
    n_ids = {x.get("taxid") for x in new_lineage}
    if s_id in n_ids or n_id in s_ids:
        return "one taxon contains the other"
    # the nearest ancestor at genus rank or above: species groups and subgenera would let a sister
    # species in the same genus through
    up = NAMED_RANKS - {"subgenus", "species group", "species subgroup", "species", "subspecies"}
    parent = next((x for x in reversed(source_lineage[:-1]) if (x.get("rank") or "").lower() in up), None)
    if parent and parent.get("taxid") in n_ids:
        return f"the new taxon lies under the source taxon's {parent.get('rank')}"
    return None


# ---------------------------------------------------------------- reference titles (3.1)

def _fold(s: str) -> str:
    s = textnorm.canon(re.sub(r"<[^>]+>", " ", s or ""), fold=True).lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def raw_reference_titles(n: int) -> list[dict]:
    """[{'n', 'year', 'title'}] from the latest snapshot. Titles stay in memory and private logs."""
    from . import parse
    raw, _, _ = pipeline.load_raw(n)
    rec = parse.parse(raw)
    out = []
    for r in rec.get("references", []):
        if r.get("format") != "standard" or r.get("kind") != "publication":
            continue
        out.append({"n": r["n"], "year": r.get("year"), "title": parse.text_at(raw, r["block"], r["title"])})
    return out


def resolve_title(call: Call, title: str, year: int | None) -> dict | None:
    """One work whose folded title equals the reference's, year within 1; Europe PMC then Crossref."""
    want = _fold(title)
    if len(want) < 12:
        return None
    q = 'TITLE:"' + re.sub(r'["()\[\]:]', " ", title).strip() + '"'
    try:
        hits, _ = search.epmc_search(call, q, 10)
    except ToolError:
        hits = []
    good = [h for h in hits if _fold(h.title) == want and (not year or not h.year or abs(int(h.year) - year) <= 1)]
    if len(good) >= 1 and len({h.id for h in good}) == 1:
        return {"id": good[0].id, "title": good[0].title, "via": "europepmc"}
    pre = [h for h in good if any(x.startswith("ppr:") for x in h.ids)]
    jour = [h for h in good if not any(x.startswith("ppr:") for x in h.ids)]
    if pre and len(jour) == 1 and len(good) == len(pre) + 1:
        # one work in two versions: the journal record (the pool's version sets carry the preprint's ids)
        return {"id": jour[0].id, "title": jour[0].title, "via": "europepmc_versions"}
    if len(good) > 1:
        return None
    try:
        hits = search.crossref_title(call, title, rows=5)
    except ToolError:
        return None
    good = [h for h in hits if _fold(h.title) == want and (not year or not h.year or abs(int(h.year) - year) <= 1)]
    if len({h.id for h in good}) == 1:
        return {"id": good[0].id, "title": good[0].title, "via": "crossref"}
    return None


def resolve_references(n: int, call: Call | None = None) -> tuple[list[dict], dict]:
    call = call or Call(cache_dir=private() / "cache", url_cache=True, log_path=private() / "fetch-pre.jsonl",
                        purpose=f"m2-refs:{n}")
    refs = raw_reference_titles(n)
    out, stats = [], {"references": len(refs), "resolved": 0, "unresolved": 0, "resolved_versions": 0,
                      "resolved_with_abstract": 0, "abstract_unknown": 0}
    for r in refs:
        got = resolve_title(call, r["title"], r.get("year"))
        if got:
            out.append({"id": got["id"], "title": got["title"]})
            stats["resolved"] += 1
            stats["resolved_versions"] += got["via"] == "europepmc_versions"
            try:                                   # counted only; the text is not kept or shown
                _h, text, _w = search.abstract_text(call, got["id"])
                stats["resolved_with_abstract"] += bool((text or "").strip())
            except (ToolError, TimeoutError):
                stats["abstract_unknown"] += 1
        else:
            stats["unresolved"] += 1
    seen, uniq = set(), []
    for r in out:
        if r["id"] not in seen:
            seen.add(r["id"])
            uniq.append(r)
    return uniq, stats
