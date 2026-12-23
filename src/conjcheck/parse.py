"""Layer 1: deterministic parse of one catalog entry (the API's JSON) into a structured record.

Everything here is mechanical and tested; judgement calls (which organism is focal, which number is
the key one, what the claim says in our words) belong to layer 2 and are only *candidates* here.
Every extracted value keeps (block index, start, end) offsets into that block's markdown so a
reader can check it against the raw entry.

The record contains catalog text and lives under data/ (gitignored). derived_view() reduces it to
what may be committed: numbers, IDs, counts, scientific names, offsets and warning codes.
"""
from __future__ import annotations

import re
from collections import Counter

from . import accessions as acc

KNOWN_SECTIONS = ("Significance if true", "Summary", "Figure", "Supporting evidence", "Potential follow-ups",
                  "Data", "References",
                  # entries that have been or are being tested (status "finding" or being_tested=True)
                  "Outcome", "Significance", "Experimental evidence", "Disclosure")
TOP_KEYS = {"number", "version", "status", "being_tested", "published", "url", "title", "blocks"}
OPTIONAL_TOP_KEYS = {"change_note"}   # free text the catalog adds when an entry is revised
BLOCK_KEYS = {"section", "markdown", "heading"}

ITALIC_RE = re.compile(r"(?<![*\w])\*(?!\*)([^*\n]+?)(?<!\s)\*(?![*\w])")
SPECIES_RE = re.compile(r"^(?P<g>[A-Z][a-z]+|[A-Z]\.)(?: (?P<s>[a-z][a-z-]{2,}))?(?: (?:subsp\.|var\.|f\. sp\.|strain) [\w.-]+)?$")
REF_RE = re.compile(
    r"^(?P<n>\d+)\. (?P<authors>.+?) (?P<year>(?:19|20)\d\d[a-z]?), (?P<venue>.+?)\. "
    r"\u201c(?P<title>.+?)\u201d ?(?P<note>.*?)(?: ?Link)?$")
# References without a quoted title: repositories, posts, theses, database entries, meeting abstracts.
REF_LOOSE_RE = re.compile(r"^(?P<n>\d+)\. (?P<body>.+?)(?: ?Link)?$")
YEAR_RE = re.compile(r"(?<!\d)(?:19|20)\d\d(?!\d)")
REF_KINDS = (  # first match wins, most specific first; matched against the line, case-insensitive
    ("thesis", r"\bthesis\b|\bdissertation\b"),
    ("meeting_abstract", r"\bmeeting\b|\babstract book\b|\bconference\b"),
    ("database_entry", r"\b(?:pfam|interpro|rfam|uniprot|genbank) entry\b"),
    ("reference_work", r"\blexikon\b|\bencyclop\w+|\bhandbook\b"),
    ("code_repository", r"\bgithub\b|\bgitlab\b|\brepository\b"),
    ("social_post", r"\bpost on \w+|\(@\w+\)|\bpost\)|\bblog\b|\bsubstack\b"),
)
OUTCOME_RE = re.compile(r"^\*\*(?P<label>[^*]+)\*\*(?: \*by\* (?P<by>[^\n]+)| Tested by (?P<by2>[^,\n]+)(?:, (?P<when>[^\n]+))?)?")
FOLLOWUP_RE = re.compile(r"^(?P<n>\d+)\. \*\*(?P<q>.+?)\*\*(?P<body>.*)$")
BULLET_RE = re.compile(r"^- \*\*(?P<k>[A-Z][A-Za-z ]+?)\*\* ?(?P<v>.*)$")
CITE_RE = re.compile(r"\[(\d+(?:\s*[,\u2013-]\s*\d+)*)\]")
DIGIT_RE = re.compile(r"\d")
NON_GENUS = {"Fig", "Figs", "Data", "Inputs", "Method", "Outputs", "Limitations", "If", "In", "The", "A", "An"}


def strip_md(s: str) -> str:
    return re.sub(r"\*+", "", s)


MAX_CITE_RANGE = 50


def _cite_groups(s: str) -> list[list[int]]:
    """Reference numbers per bracket: [3] -> [3], [2, 5] -> [2, 5], [4-7] -> [4, 5, 6, 7]. A bracket that
    does not read as citations (a date like [2024-01-15], a wide interval like [10-500], a zero) is
    left out whole."""
    out: list[list[int]] = []
    for grp in CITE_RE.findall(s):
        got: list[int] = []
        for part in re.split(r"\s*,\s*", grp):
            bits = re.split(r"\s*[\u2013-]\s*", part)
            if len(bits) == 1:
                got.append(int(bits[0]))
            elif len(bits) == 2 and 1 <= int(bits[0]) <= int(bits[1]) <= int(bits[0]) + MAX_CITE_RANGE:
                got.extend(range(int(bits[0]), int(bits[1]) + 1))
            else:
                got = []
                break
        if got and min(got) >= 1:
            out.append(got)
    return out


def _cites(s: str, max_ref: int | None = None) -> list[int]:
    """Reference numbers cited in s; with max_ref, a bracket that names any number past the
    reference list (a year range like [2020-2024], say) is not a citation."""
    return [x for g in _cite_groups(s) if max_ref is None or max(g) <= max_ref for x in g]


def sentences(text: str) -> list[tuple[str, int, int]]:
    """Split on . ! ? followed by space or end, not inside parentheses, not after 'Fig.', 'e.g.' etc."""
    out = []
    start = 0
    i = 0
    depth = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "(":
            depth += 1
        elif ch == ")" and depth:
            depth -= 1
        elif ch in ".!?" and depth == 0 and (i + 1 == n or text[i + 1].isspace()):
            before = text[max(0, i - 5):i]
            # a lone capital is an initial ("E. coli") only when a lower-case word follows
            initial = re.search(r"\b[A-Z]$", before) and re.match(r"\s+[a-z]", text[i + 1:i + 4])
            if not initial and not re.search(
                    r"(?:\bFigs?|\be\.g|\bi\.e|\bet al|\bvs|\bca|\bsp|\bspp|\bcf|\bNo)$", before):
                j = i + 1
                out.append((text[start:j].strip(), start + (len(text[start:j]) - len(text[start:j].lstrip())), j))
                start = j
        i += 1
    if text[start:].strip():
        seg = text[start:]
        a = start + (len(seg) - len(seg.lstrip()))
        out.append((seg.strip(), a, a + len(seg.strip())))
    return out


def _paragraphs(md: str) -> list[tuple[str, int]]:
    out, pos = [], 0
    for part in md.split("\n\n"):
        out.append((part, pos))
        pos += len(part) + 2
    return out


def parse_evidence(md: str) -> dict:
    ev = {"body": None, "figure_captions": [], "limitations": None, "fields": {}, "other_paragraphs": [],
          "prespecified_sentences": [], "exploratory_sentences": []}
    for k, (p, off) in enumerate(_paragraphs(md)):
        span = [off, off + len(p)]
        if k == 0:
            ev["body"] = span
        elif p.startswith("**Fig"):
            ev["figure_captions"].append(span)
        elif p.startswith("**Limitations"):
            ev["limitations"] = span
        elif p.startswith("- **"):
            lpos = off
            for line in p.split("\n"):
                m = BULLET_RE.match(line)
                if m:
                    key = m.group("k").strip().lower()
                    v0 = lpos + m.start("v")
                    ev["fields"][key] = [v0, lpos + len(line)]
                lpos += len(line) + 1
        else:
            ev["other_paragraphs"].append(span)
    meth = ev["fields"].get("method")
    if meth:
        text = md[meth[0]:meth[1]]
        for s, a, b in sentences(text):
            low = s.lower()
            if "in advance" in low or "prespecified" in low or "pre-specified" in low:
                ev["prespecified_sentences"].append([meth[0] + a, meth[0] + b])
            if "exploratory" in low or "post hoc" in low:
                ev["exploratory_sentences"].append([meth[0] + a, meth[0] + b])
    return ev


def parse_data_block(md: str, heading: str | None) -> dict:
    out = {"description": None, "list_items": [], "table": None, "is_acknowledgment": False}
    lines = md.split("\n")
    pos = 0
    desc = []
    table_rows = []
    for line in lines:
        span = [pos, pos + len(line)]
        if line.startswith("- "):
            out["list_items"].append([pos + 2, pos + len(line)])
        elif line.startswith("|"):
            cells = []
            seps = [m.start() for m in re.finditer(r"(?<!\\)\|", line)]   # GFM: "\|" is a literal pipe
            if line.rstrip().endswith("|") and not line.rstrip().endswith("\\|"):
                bounds = list(zip(seps, seps[1:]))
            else:
                bounds = list(zip(seps, seps[1:] + [len(line)]))
            for sa, sb in bounds:
                raw = line[sa + 1:sb]
                start = pos + sa + 1
                lead = len(raw) - len(raw.lstrip())
                cells.append([start + lead, start + lead + len(raw.strip())])
            texts = [md[a:b] for a, b in cells]
            if texts and all(set(t) <= set("-: ") for t in texts):
                pass  # separator row
            else:
                table_rows.append(cells)
        elif line.strip():
            desc.append(span)
        pos += len(line) + 1
    if desc:
        out["description"] = [desc[0][0], desc[-1][1]]
    if table_rows:
        out["table"] = {"header": table_rows[0], "rows": table_rows[1:]}
    h = (heading or "").lower()
    out["is_acknowledgment"] = "acknowledg" in h
    return out


def organism_candidates(raw: dict) -> list[dict]:
    """Italic spans shaped like a genus or binomial, with where they occur. Abbreviations ("C. sinica")
    are resolved to a full binomial in the same entry when exactly one matches."""
    places: dict[str, dict] = {}
    sources = [("title", None, raw["title"])] + [(b.get("section"), i, b.get("markdown") or "")
                                                 for i, b in enumerate(raw["blocks"])]
    found = []
    for sec, bi, md in sources:
        for m in ITALIC_RE.finditer(md):
            name = m.group(1).strip()
            sm = SPECIES_RE.match(name)
            if not sm or sm.group("g").rstrip(".") in NON_GENUS:
                continue
            found.append((name, sec, bi, m.start(1), m.end(1)))
        if sec == "Data" or sec == "title":
            # data headings and descriptions name organisms without italics too; leave to layer 2
            pass
    binomials = {n for n, *_ in found if re.match(r"^[A-Z][a-z]+ [a-z]", n)}
    for name, sec, bi, a, b in found:
        norm = name
        m = re.match(r"^([A-Z])\. ([a-z][a-z-]+)(.*)$", name)
        if m:
            cands = sorted({x for x in binomials if x[0] == m.group(1) and x.split(" ")[1] == m.group(2)})
            if len(cands) == 1:
                norm = cands[0]
        e = places.setdefault(norm, {"name": norm, "surface_forms": [], "sections": Counter(), "spans": []})
        if name not in e["surface_forms"]:
            e["surface_forms"].append(name)
        e["sections"][sec] += 1
        e["spans"].append([bi, a, b])
    out = []
    for e in places.values():
        e["sections"] = dict(e["sections"])
        e["rank_guess"] = "species_or_below" if " " in e["name"] else "genus"
        out.append(e)
    # genus-only names that also occur as the genus of a binomial are kept (they may be a different taxon level)
    return sorted(out, key=lambda e: (-sum(e["sections"].values()), e["name"]))


def parse(raw: dict) -> dict:
    blocks = raw["blocks"]
    warnings: list[dict] = []
    for k in sorted(set(raw) - TOP_KEYS - OPTIONAL_TOP_KEYS):
        warnings.append({"code": "unknown_top_key", "key": k})
    for k in sorted(TOP_KEYS - set(raw)):
        warnings.append({"code": "missing_top_key", "key": k})
    notes: list[dict] = []   # facts about the entry (not parser problems)
    rec = {
        "number": int(raw["number"]),
        "version": raw["version"],
        "status": raw.get("status"),
        "being_tested": raw.get("being_tested"),
        "published": raw.get("published"),
        "url": raw.get("url"),
        "title": strip_md(raw["title"]),
        "title_markdown": raw["title"],
        "blocks": [],
        "has_change_note": "change_note" in raw,
        "outcome": None, "disclosure": None,
        "significance": None, "summary": None, "figure": None,
        "evidence": [], "experimental_evidence": [], "followups": None, "data_blocks": [], "references": [],
        "evidence_data_names": [],
        "accessions": [],
        "organisms": organism_candidates(raw),
        "key_number_candidates": [],
        "claim_candidates": [],
        "citations": {},
        "warnings": warnings,
        "notes": notes,
    }
    all_hits = []
    cite_groups: list[list[int]] = []
    for i, b in enumerate(blocks):
        sec = b.get("section")
        md = b.get("markdown") or ""
        heading = b.get("heading")
        rec["blocks"].append({"index": i, "section": sec, "heading": heading, "chars": len(md)})
        if sec not in KNOWN_SECTIONS:
            warnings.append({"code": "unknown_section", "block": i, "section": sec})
        extra = set(b) - BLOCK_KEYS
        if extra:
            warnings.append({"code": "unknown_block_keys", "block": i, "keys": sorted(extra)})
        if sec != "References":
            cite_groups.extend(_cite_groups(md))
            sc = acc.scan(md)
            for h in sc.hits:
                all_hits.append((h, i, sec))
            for w in sc.warnings:
                warnings.append(dict(w, block=i))
        if sec in ("Significance if true", "Significance"):
            rec["significance"] = {"block": i, "heading_form": sec}
        elif sec == "Outcome":
            m = OUTCOME_RE.match(md)
            if m:
                by = m.group("by") or m.group("by2")
                rec["outcome"] = {"block": i, "label": m.group("label").strip(),
                                  "by": strip_md(by).strip() if by else None,
                                  "when": (m.group("when") or "").strip() or None,
                                  "label_span": [m.start("label"), m.end("label")]}
            else:
                rec["outcome"] = {"block": i, "label": None, "by": None, "when": None}
                warnings.append({"code": "outcome_unparsed", "block": i})
        elif sec == "Disclosure":
            rec["disclosure"] = {"block": i, "mentions_patent": "patent" in md.lower()}
        elif sec == "Experimental evidence":
            ev = parse_evidence(md)
            ev["block"] = i
            rec["experimental_evidence"].append(ev)
        elif sec == "Summary":
            rec["summary"] = {"block": i}
            sents = sentences(md)
            if sents:
                s, a, e = sents[-1]
                rec["claim_candidates"].append({"block": i, "span": [a, e], "rule": "last sentence of Summary"})
            for s, a, e in sents:
                core = CITE_RE.sub("", re.sub(r"\(Figs?\.[^)]*\)", "", s))
                if DIGIT_RE.search(core):
                    rec["key_number_candidates"].append({"block": i, "span": [a, e]})
        elif sec == "Figure":
            rec["figure"] = {"block": i}
        elif sec == "Supporting evidence":
            ev = parse_evidence(md)
            ev["block"] = i
            rec["evidence"].append(ev)
        elif sec == "Potential follow-ups":
            items = []
            pos = 0
            for line in md.split("\n"):
                m = FOLLOWUP_RE.match(line)
                if m:
                    items.append({"n": int(m.group("n")), "question": [pos + m.start("q"), pos + m.end("q")]})
                pos += len(line) + 1
            rec["followups"] = {"block": i, "items": items}
            if not items:
                warnings.append({"code": "followups_unparsed", "block": i})
        elif sec == "Data":
            db = parse_data_block(md, heading)
            db["block"] = i
            db["heading"] = heading
            rec["data_blocks"].append(db)
        elif sec == "References":
            pos = 0
            for line in md.split("\n"):
                if line.strip():
                    m = REF_RE.match(line)
                    if m:
                        rec["references"].append({
                            "n": int(m.group("n")), "year": int(m.group("year")[:4]), "block": i,
                            "authors": [pos + m.start("authors"), pos + m.end("authors")],
                            "venue": [pos + m.start("venue"), pos + m.end("venue")],
                            "title": [pos + m.start("title"), pos + m.end("title")],
                            "note": [pos + m.start("note"), pos + m.end("note")],
                            "has_link_word": line.rstrip().endswith("Link"),
                            "format": "standard", "kind": "publication",
                        })
                    elif (m := REF_LOOSE_RE.match(line)):
                        body = m.group("body")
                        y = YEAR_RE.search(body)
                        kind = next((k for k, rx in REF_KINDS if re.search(rx, line, re.I)),
                                    "publication" if "\u201c" in body else "other")
                        rec["references"].append({
                            "n": int(m.group("n")), "year": int(y.group(0)) if y else None, "block": i,
                            "body": [pos + m.start("body"), pos + m.end("body")],
                            "has_link_word": line.rstrip().endswith("Link"),
                            "format": "loose", "kind": kind,
                        })
                    else:
                        warnings.append({"code": "reference_unparsed", "block": i, "start": pos, "end": pos + len(line)})
                pos += len(line) + 1

    # accessions: one record per ID, every place it was seen; inferred only if never seen literally
    by_id: dict[str, dict] = {}
    for h, i, sec in all_hits:
        e = by_id.setdefault(h.id, {"id": h.id, "type": h.type, "category": h.category, "seen_in": [],
                                    "literal": False, "inferred_from_ranges": []})
        if h.inferred:
            if h.range_text not in e["inferred_from_ranges"]:
                e["inferred_from_ranges"].append(h.range_text)
        else:
            e["literal"] = True
        e["seen_in"].append({"block": i, "section": sec, "span": [h.start, h.end]})
    for e in by_id.values():
        e["inferred"] = not e["literal"]
        e["sections"] = sorted({s["section"] for s in e["seen_in"]})
    rec["accessions"] = sorted(by_id.values(), key=lambda e: (e["category"], e["type"], e["id"]))

    listed = {r["n"] for r in rec["references"]}
    # a bracket naming a number past the reference list is not a citation ([2020-2024], [9999])
    max_ref = max(listed) if listed else None
    cited = {x for g in cite_groups if max_ref is None or max(g) <= max_ref for x in g}
    not_cites = sum(1 for g in cite_groups if max_ref is not None and max(g) > max_ref)
    if not_cites:
        notes.append({"code": "brackets_past_reference_list", "count": not_cites})
    rec["citations"] = {"cited": sorted(cited), "listed": sorted(listed)}
    if cited - listed:
        warnings.append({"code": "cited_not_listed", "refs": sorted(cited - listed)})
    if listed - cited:
        warnings.append({"code": "listed_not_cited", "refs": sorted(listed - cited)})
    nums = sorted(listed)
    if nums and nums != list(range(1, len(nums) + 1)):
        warnings.append({"code": "reference_numbering_gap", "refs": nums})

    # Facts, not parser problems: the evidence "Data" bullet names its inputs in free text that only
    # sometimes repeats a Data block heading; some Data blocks describe data without any identifier.
    headings = {strip_md(db["heading"] or "").strip().lower() for db in rec["data_blocks"]}
    for ev in rec["evidence"] + rec["experimental_evidence"]:
        span = ev["fields"].get("data")
        if span:
            md = blocks[ev["block"]]["markdown"]
            seg = md[span[0]:span[1]]
            cur = 0
            for part in seg.split(";"):
                name = part.strip()
                if name:
                    a = span[0] + cur + part.index(name)
                    rec["evidence_data_names"].append({
                        "block": ev["block"], "span": [a, a + len(name)],
                        "matches_data_heading": strip_md(name).lower() in headings})
                cur += len(part) + 1
    ids_by_block = Counter(s["block"] for e in rec["accessions"] for s in e["seen_in"]
                           if e["category"] in ("data", "link"))
    for db in rec["data_blocks"]:
        db["identifiers"] = ids_by_block.get(db["block"], 0)
        if db["identifiers"] == 0 and not db["is_acknowledgment"]:
            notes.append({"code": "data_block_without_identifiers", "block": db["block"]})
    unmatched = sum(1 for d in rec["evidence_data_names"] if not d["matches_data_heading"])
    if unmatched:
        notes.append({"code": "evidence_data_names_not_headings", "count": unmatched,
                      "of": len(rec["evidence_data_names"])})
    for sec in ("Summary", "Supporting evidence", "Data", "References"):
        if not any(b.get("section") == sec for b in blocks):
            warnings.append({"code": "missing_section", "section": sec})
    return rec


def text_at(raw: dict, block: int | None, span: list[int]) -> str:
    md = raw["title"] if block is None else raw["blocks"][block]["markdown"]
    return md[span[0]:span[1]]


def derived_view(rec: dict, sha256: str) -> dict:
    """The committable reduction: no catalog prose beyond the title."""
    counts = Counter(a["type"] for a in rec["accessions"])
    return {
        "number": rec["number"], "version": rec["version"], "sha256": sha256, "url": rec["url"],
        "title": rec["title"], "status": rec["status"], "being_tested": rec["being_tested"],
        "published": rec["published"],
        "has_change_note": rec["has_change_note"],
        "outcome": ({k: rec["outcome"][k] for k in ("label", "by", "when")} if rec["outcome"] else None),
        "disclosure_mentions_patent": (rec["disclosure"]["mentions_patent"] if rec["disclosure"] else None),
        "sections": [b["section"] for b in rec["blocks"]],
        "counts": {
            "evidence": len(rec["evidence"]),
            "experimental_evidence": len(rec["experimental_evidence"]),
            "followups": len(rec["followups"]["items"]) if rec["followups"] else 0,
            "data_blocks": len(rec["data_blocks"]),
            "references": len(rec["references"]),
            "accessions_data": sum(1 for a in rec["accessions"] if a["category"] == "data"),
            "accessions_inferred": sum(1 for a in rec["accessions"] if a["inferred"]),
        },
        "accession_types": dict(sorted(counts.items())),
        "accessions": [{"id": a["id"], "type": a["type"], "category": a["category"], "inferred": a["inferred"],
                        "sections": a["sections"]} for a in rec["accessions"]],
        "references": [{"n": r["n"], "year": r["year"], "format": r["format"], "kind": r["kind"]}
                       for r in rec["references"]],
        "organism_candidates": [{"name": o["name"], "sections": o["sections"]} for o in rec["organisms"]],
        "warnings": [{k: v for k, v in w.items() if k in ("code", "block", "section", "key", "keys", "refs", "token", "why")}
                     for w in rec["warnings"]],
        "notes": [{k: v for k, v in w.items() if k in ("code", "block", "count", "of")} for w in rec["notes"]],
    }
