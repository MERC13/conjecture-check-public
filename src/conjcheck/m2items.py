"""Scripts for written items (protocol 4.1, 4.3, 4.4) and token issuance (5.2).

- `issue_token`: a random token mapped, in the private tokens file, to a role, an audit id, an item,
  and an attempt key the agent never sees.
- `draw_targets`: writer target counts drawn with the secret seed from the real items' counts.
- `data_input_problems`, `reference_problems`: the 4.3 script checks run by `item-check`.
- `negative_inputs`: data inputs for a taxon-change item, drawn with the secret seed from NCBI
  BioProject records of the new taxon.
- `feature_report`, `null_lineages`: the 4.1 report on all items, and lineage nulling for written items.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import Counter

from . import config, m2, m2draw, net, search
from .search import EUTILS, Call, ToolError, _q

# ---------------------------------------------------------------- tokens (5.2)


def issue_token(role: str, audit: str, *, item: str | None = None, source: str | None = None,
                reads: list[str] | None = None, attempt: int = 1, **extra) -> str:
    """A new token for one agent. The attempt key keeps reruns apart (protocol 6.1)."""
    tok = secrets.token_hex(16)
    f = search.private_dir() / "tokens.json"
    with net._FileLock(config.STATE / "locks" / "m2-tokens.lock", timeout=60):
        m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        rec = {"role": role, "audit": audit, "item": item, "attempt": attempt,
               "key": f"{audit}.{attempt}.{secrets.token_hex(4)}"}
        from .m2tool import item_path
        ip = item_path(role, item)
        if ip is not None and ip.exists():
            rec["item_sha256"] = hashlib.sha256(ip.read_bytes()).hexdigest()   # withdrawal follows this hash
        if source:
            rec["source"] = source
        if reads:
            rec["reads"] = list(reads)
        rec.update(extra)
        m[tok] = rec
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8")
    return tok


def retire_tokens(tokens: list[str]) -> int:
    f = search.private_dir() / "tokens.json"
    with net._FileLock(config.STATE / "locks" / "m2-tokens.lock", timeout=60):
        m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        n = sum(1 for t in tokens if m.pop(t, None) is not None)
        f.write_text(json.dumps(m, indent=1, sort_keys=True), encoding="utf-8")
    return n


def write_item(item_id: str, item: dict) -> str:
    """data/m2/items/<id>.json, written once in the canonical key order; returns its SHA-256."""
    if not re.fullmatch(r"[PXS]\d{2}", item_id or ""):
        raise ValueError("item ids are P01-P40, X01-X03 or S01-S09")
    d = config.DATA / "m2" / "items"
    d.mkdir(parents=True, exist_ok=True)
    b = json.dumps(item, ensure_ascii=False, indent=1).encode("utf-8")
    (d / f"{item_id}.json").write_bytes(b)
    return hashlib.sha256(b).hexdigest()


# ---------------------------------------------------------------- targets (4.1, 4.3)

TARGET_FIELDS = ("organisms", "data_inputs", "references")


def draw_targets(source_id: str, real_items: list[dict]) -> dict:
    """organisms, data_inputs and references: one real item's count each, drawn with the secret seed,
    capped at the format limits; methods 2 or 3 (drawn); key numbers 2."""
    r = m2draw.rng(f"targets|{source_id}")
    out = {}
    for f in TARGET_FIELDS:
        counts = sorted(len(it.get(f) or []) for it in real_items) or [m2.LIMITS[f][0]]
        lo, hi = m2.LIMITS[f]
        out[f] = max(lo, min(hi, r.choice(counts)))
    out["methods"] = m2draw.method_count(f"written-{source_id}")
    out["key_numbers"] = m2.KEY_NUMBERS
    return out


# ---------------------------------------------------------------- restyling (amendment A7)

def keep_of(item: dict) -> dict:
    """What a restyled draft must keep, as the script can check it."""
    s = item.get("slots") or {}
    return {"taxon": s.get("taxon"), "direction": m2.has_direction(s.get("direction_or_number"))}


def keep_problems(item: dict, keep: dict) -> list[str]:
    now, errs = keep_of(item), []
    if str(now["taxon"] or "").strip().casefold() != str(keep["taxon"] or "").strip().casefold():
        errs.append(f"slots.taxon: keep it exactly as in the checked item: {keep['taxon']}")
    if now["direction"] != keep["direction"]:
        errs.append("slots.direction_or_number: " + ("keep a comparison word (higher, lower, more, fewer and the like)"
                                                     if keep["direction"] else "the checked item has no comparison word, "
                                                     "so add none"))
    if item.get("data_inputs"):
        errs.append("data_inputs: leave the list empty; a script fills it")
    return errs


def style_goals(source_id: str, real_items: list[dict]) -> dict:
    """Word counts to aim for: those of one real item, drawn with the secret seed."""
    it = m2draw.rng(f"style|{source_id}").choice(real_items)
    n = lambda x: len(str(x or "").split())  # noqa: E731
    s = it["slots"]
    return {"claim": n(it["claim"]), "phenomenon": n(s.get("phenomenon")),
            "direction_or_number": n(s.get("direction_or_number")),
            "methods": round(sum(map(n, it["methods"])) / len(it["methods"])),
            "key_numbers": [n(k) for k in it["key_numbers"]]}


def doi_references(call: Call, refs: list[dict]) -> tuple[list[dict], int]:
    """Written references in the form real items have: the record's DOI and its own title. One whose
    record has no DOI is dropped and counted. A failed lookup raises, so a rerun can finish it."""
    out, dropped, seen = [], 0, set()
    for r in refs:
        rid = search.norm_id(str(r["id"]))
        rec = search.epmc_record(call, rid)
        h = search._epmc_hit(rec) if rec else None
        doi = next((i for i in (h.ids if h else [rid]) if i.startswith("doi:")), None)
        if not doi:
            dropped += 1
        elif doi not in seen:
            seen.add(doi)
            out.append({"id": doi, "title": (h.title if h and h.title else r["title"])})
    return out, dropped


# ---------------------------------------------------------------- data inputs (4.3)

def accession_records(call: Call, acc: str) -> tuple[list[search.Hit], int]:
    if not re.fullmatch(r"[A-Za-z0-9._:-]{3,40}", acc or ""):
        raise ToolError("not a data identifier")
    return search.epmc_search(call, search.accession_query(acc), 1000)


def data_input_status(call: Call, acc: str, source_ids: set[str], source_first_public: str) -> str:
    """keep / drop / no_match / many_records. Drop when the earliest dated record mentioning the
    identifier is the source (any version) or is not earlier than the source's first public date."""
    hits, total = accession_records(call, acc)
    if not hits:
        return "no_match"
    if total > len(hits):
        return "many_records"
    dated = sorted((h for h in hits if h.first_public), key=lambda h: h.first_public)
    if not dated:
        return "no_match"
    first = dated[0]
    if set(first.ids) & source_ids or first.first_public >= source_first_public:
        return "drop"
    return "keep"


def study_type(acc: str) -> str | None:
    """The study-level type of an identifier (m2draw.STUDY_TYPES, by the accession patterns real items
    use), or None."""
    from . import accessions
    a = (acc or "").strip()
    for t, _cat, rx in accessions._COMPILED:
        if t in m2draw.STUDY_TYPES:
            m = rx.search(a)
            if m and m.group(0) == a and m2draw.study_level(t, a):
                return t
    return None


def data_input_problems(call: Call, item: dict, source_ids: set[str], source_first_public: str) -> tuple[list[str], dict]:
    errs, status = [], {}
    for acc in item.get("data_inputs") or []:
        if not study_type(acc):
            errs.append(f"data_inputs: {acc} is not a study-level identifier (BioProject, SRA or ENA study, "
                        "GEO series, PRIDE or MassIVE)")
            continue
        try:
            st = data_input_status(call, acc, source_ids, source_first_public)
        except ToolError as e:
            errs.append(f"data_inputs: {acc}: {e}")
            continue
        status[acc] = st
        if st == "drop":
            errs.append(f"data_inputs: {acc} is first mentioned by the source or later work; use another "
                        "identifier the source analysed, or fewer")
    return errs, status


# ---------------------------------------------------------------- seeded draws (3.0, 4.3, 4.4, 5.1, 6.1)

def change_slot(source_id: str, has_direction: bool, has_lineage: bool) -> str | None:
    """The slot a negative changes (4.4), drawn with `slot|<source id>`: taxon or direction when the
    item has a direction, else taxon. A taxon change needs the source taxon's exact lineage; without
    it a direction change is used, or, with no direction either, None: the source is replaced."""
    pick = m2draw.rng(f"slot|{source_id}").choice(("taxon", "direction")) if has_direction else "taxon"
    if pick == "taxon" and not has_lineage:
        pick = "direction" if has_direction else None
    return pick


def shared_coin(source_id: str) -> bool:
    """Whether a control includes the one reference its source cites (4.3): `coin|<source id>`."""
    return m2draw.rng(f"coin|{source_id}").random() < 0.5


def item_names(item_keys: list[str]) -> dict[str, str]:
    """The 40 scored items shuffled with `shuffle|items` and named P01..P40 (5.1). Keys are build ids."""
    order = sorted(item_keys)
    m2draw.rng("shuffle|items").shuffle(order)
    return {k: f"P{i:02d}" for i, k in enumerate(order, 1)}


def audit_order(items: list[str]) -> list[tuple[str, str]]:
    """Audit order (6.1), drawn with `order|audits`: items in a seeded order, each item's A and B next to
    each other (which goes first is drawn too), so a wave of even size holds both. Kinds interleave
    because the item names are themselves a seeded shuffle."""
    r = m2draw.rng("order|audits")
    order = sorted(items)
    r.shuffle(order)
    out = []
    for it in order:
        ab = ["A", "B"]
        r.shuffle(ab)
        out += [(it, ab[0]), (it, ab[1])]
    return out


_COMMON = set("""about above after again against also among analysis analyses based because before being
below between both could data during each either found from further genes genome genomes have having
here however into large many more most much other over present results same several show shown since
some such than that their them then there these they this those through thus under using were what
when where which while with within would across along among another approach associated compared
level levels number numbers observed overall possible related relative report reported role sample
samples sequence sequences showed significant significantly similar specific study suggest suggests
total type types used whereas whether whole""".split())


def overlap_share(item: dict, source_abstract: str) -> float | None:
    """Share of the item's rare content words that also occur in the source abstract (4.3). Words: the
    claim and key numbers, alphabetic, at least 5 letters, not common, and not taxon, gene or method
    names (the item's taxon and entity slots, organisms and methods). None if the item has none."""
    def words(t):
        return {w for w in re.findall(r"[a-z]{5,}", (t or "").lower()) if w not in _COMMON}
    names = words(" ".join([str((item.get("slots") or {}).get(k) or "") for k in ("taxon", "entity")]
                           + list(item.get("organisms") or []) + list(item.get("methods") or [])))
    mine = words(" ".join([item.get("claim") or ""] + list(item.get("key_numbers") or []))) - names
    if not mine:
        return None
    return round(len(mine & words(source_abstract)) / len(mine), 3)


# ---------------------------------------------------------------- references (4.3)

def link_ids(call: Call, work: str, which: str, max_pages: int = 20) -> set[str]:
    """Every id of the works citing or cited by `work`. A work Europe PMC does not hold has none; any
    other failure raises, so a check built on this fails closed."""
    out: set[str] = set()
    for page in range(1, max_pages + 1):
        try:
            hits, total = search.epmc_links(call, work, which, page)
        except ToolError as e:
            if str(e) == "work not found in Europe PMC":
                break
            raise
        for h in hits:
            out |= set(h.ids)
        if not hits or page * 100 >= total:
            break
    return out


def reference_problems(call: Call, item: dict, source_ids: set[str], shared_allowed: bool) -> tuple[list[str], dict]:
    """Reject a reference that is a version of the source or cites it; count references the source
    cites (exactly one when the coin says so, else none). Checked against every version id."""
    cited, citing = set(), set()
    try:
        for w in sorted(i for i in source_ids if i.startswith(("pmid:", "ppr:", "pmcid:", "doi:"))):
            cited |= link_ids(call, w, "references")
            citing |= link_ids(call, w, "citations")
    except (ToolError, TimeoutError) as e:
        return [f"references: could not check the source's citations ({e}); run item-check again"], {"shared": None}
    errs, shared = [], []
    for r in item.get("references") or []:
        try:
            rid = search.norm_id(str(r.get("id") or "")) if r.get("id") else ""
        except ToolError:
            errs.append(f"references: {r.get('id')!r} is not an identifier")
            continue
        ids = {rid}
        if not rid.startswith(("pmid:", "pmcid:", "doi:", "ppr:")):
            errs.append(f"references: {rid} cannot be checked; give its DOI, PMID, PMCID or PPR id")
            continue
        try:
            rec = search.epmc_record(call, rid) if rid else None
        except (ToolError, TimeoutError) as e:
            errs.append(f"references: could not look up {rid} ({e}); run item-check again")
            continue
        if rec:
            ids |= set(search._epmc_hit(rec).ids)
        if ids & source_ids:
            errs.append(f"references: {rid} is a version of the source")
        elif ids & citing:
            errs.append(f"references: {rid} cites the source")
        elif ids & cited:
            shared.append(rid)
    # the coin can ask for one shared reference only if Europe PMC lists any work the source cites;
    # otherwise the coin is overridden to 0 and the key records that (protocol 4.3)
    coin_unavailable = bool(shared_allowed) and not cited
    want = 1 if shared_allowed and not coin_unavailable else 0
    if len(shared) != want:
        why = ("Europe PMC lists no work the source cites, so include none" if coin_unavailable else
               f"your task asks for {want} work(s) the source cites")
        errs.append(f"references: {why}; this draft has {len(shared)}")
    return errs, {"shared": len(shared), "coin_unavailable": coin_unavailable}


# ---------------------------------------------------------------- negative data inputs (4.4)

def bioprojects_for(call: Call, taxon: str, retmax: int = 200) -> list[str]:
    clean = re.sub(r'["\[\]]', " ", taxon).strip()
    d = call.json(EUTILS + "esearch.fcgi?" + _q({"db": "bioproject", "term": f'"{clean}"[Organism]',
                                                  "retmax": retmax, "retmode": "json"}))
    uids = (d.get("esearchresult") or {}).get("idlist") or []
    if not uids:
        return []
    s = call.json(EUTILS + "esummary.fcgi?" + _q({"db": "bioproject", "id": ",".join(uids), "retmode": "json"}))
    res = s.get("result") or {}
    return sorted({res[u]["project_acc"] for u in uids if isinstance(res.get(u), dict) and res[u].get("project_acc")})


def negative_inputs(call: Call, source_id: str, taxon: str, n: int) -> list[str]:
    """n BioProject accessions for the new taxon, drawn with the secret seed, keeping only those no
    Europe PMC record mentions (so none can lead to a work reporting the changed claim)."""
    pool = bioprojects_for(call, taxon)
    m2draw.rng(f"negative-inputs|{source_id}").shuffle(pool)
    out = []
    for acc in pool:
        if len(out) >= n:
            break
        hits, total = accession_records(call, acc)
        if total == 0:
            out.append(acc)
    return out


# ---------------------------------------------------------------- feature report and lineage (4.1)

NUM_FORMATS = {"percent": re.compile(r"\d\s?%"), "decimal": re.compile(r"\d\.\d"), "comma": re.compile(r"\d,\d{3}"),
               "ratio": re.compile(r"\b\d+\s+of\s+\d+\b"), "fold": re.compile(r"\d\s?-?fold", re.I)}


def id_type(acc: str) -> str:
    m = re.match(r"[A-Za-z]+", acc or "")
    return m.group(0).upper() if m else "other"


def feature_report(items_by_kind: dict[str, list[dict]]) -> dict:
    """Per kind: count and length distributions of every field, number formats, null-lineage share and
    identifier-type mix (private until scoring)."""
    out = {}
    for kind, items in items_by_kind.items():
        rep = {"n": len(items)}
        for f in ("organisms", "methods", "key_numbers", "data_inputs", "references"):
            rep[f + "_count"] = dict(sorted(Counter(len(it.get(f) or []) for it in items).items()))
        rep["claim_words"] = sorted(len((it.get("claim") or "").split()) for it in items)
        for s in ("taxon", "entity", "phenomenon", "direction_or_number"):
            rep[f"slot_{s}_words"] = sorted(len(str((it.get("slots") or {}).get(s) or "").split()) for it in items)
        for f in ("organisms", "methods"):
            rep[f"{f}_name_words"] = sorted(len(str(x).split()) for it in items for x in it.get(f) or [])
        rep["reference_title_words"] = sorted(len(str(r.get("title") or "").split())
                                              for it in items for r in it.get("references") or [])
        dno = [(it.get("slots") or {}).get("direction_or_number") for it in items]
        rep["direction_slot_forms"] = {
            "null": sum(1 for v in dno if v in (None, "")),
            "direction_word": sum(1 for v in dno if v and m2.has_direction(v)),
            "number_text_only": sum(1 for v in dno if v and not m2.has_direction(v) and re.search(r"\d", v)),
            "other_text": sum(1 for v in dno if v and not m2.has_direction(v) and not re.search(r"\d", v))}
        rep["key_number_words"] = sorted(len(k.split()) for it in items for k in it.get("key_numbers") or [])
        text = [k for it in items for k in (it.get("key_numbers") or []) + [it.get("claim") or ""]]
        rep["number_formats"] = {k: sum(1 for t in text if rx.search(t)) for k, rx in NUM_FORMATS.items()}
        rep["null_lineage_share"] = round(sum(1 for it in items if it.get("lineage") is None) / len(items), 3) if items else None
        rep["direction_null_share"] = round(sum(1 for it in items if not m2.has_direction(
            (it.get("slots") or {}).get("direction_or_number"))) / len(items), 3) if items else None
        rep["identifier_types"] = dict(Counter(id_type(a) for it in items for a in it.get("data_inputs") or []))
        out[kind] = rep
    return out


def null_lineages(written: dict[str, dict], real_null_share: float) -> list[str]:
    """Set written items' lineage to null so their null share matches the real items' (each with
    probability q, drawn with the secret seed per source). Returns the source ids changed."""
    have = [s for s, it in written.items() if it.get("lineage") is not None]
    if not written:
        return []
    w = 1 - len(have) / len(written)
    if real_null_share <= w or not have:
        return []
    q = (real_null_share - w) / (1 - w)
    changed = []
    for s in sorted(have):
        if m2draw.rng(f"lineage-null|{s}").random() < q:
            written[s]["lineage"] = None
            changed.append(s)
    return changed
