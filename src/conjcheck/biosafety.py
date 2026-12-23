"""Biosafety screen: runs on the raw entry before any agent reads it.

Owner rule: analysis of public data only; skip and flag any entry where the work would touch pathogen
virulence, transmissibility or toxins.

Sources (saved under screen/sources/, see screen/sources/manifest.json):
  - Federal Select Agent Program list (selectagents.gov/sat/list.htm), HHS + USDA select agents and toxins.
  - 15 CFR 774 Supp. 1 (eCFR), ECCNs 1C351 (human and animal pathogens and toxins) and 1C354 (plant
    pathogens). These implement the Australia Group control lists; the Australia Group's own pages
    answer scripts with a bot check, so the US regulation text is used instead.

The term list (screen/biosafety-list.json) is curated by hand from those sources. Every term carries
the item it came from and a quote that tests check against the saved source text.
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from . import config

RULE = (
    "skip: a listed agent or toxin anywhere in the entry (title, every block's heading and text, change "
    "note), or a virus/function word in the title, Significance, Summary or Data blocks. review: "
    "virus/function words only elsewhere (processed, listed for the owner). clear: no hit. Every zone "
    "is matched twice, as written and after the shared normaliser (emphasis, citation markers and tags "
    "removed, whitespace collapsed, dashes and quotes folded); organism names match in any case."
)
PRIMARY = {"title", "Significance if true", "Significance", "Summary", "Data"}
CHANGE_NOTE_BLOCK = -2   # zone key for the entry's change_note (the title is None)

# Generic patterns, independent of the lists.
VIRUS_RE = re.compile(
    r"\b\w*vir(?:us|uses|al|ally|ion|ions|idae|ales|inae|oids?|ome|omes)\b"
    r"|\b\w*phages?\b", re.I)
FUNCTION_RE = re.compile(
    r"\bvirulen\w*|\bpathogen\w*|\btransmissib\w*|\binfectivity\b|\bhost[- ]range\b"
    r"|\bgain[- ]of[- ]function\b|\bimmune evasion\b|\bevad\w* (?:host )?immun\w*|\b\w*toxins?\b|\btoxic\w*"
    r"|\bbioweapon\w*|\bbiological weapon\w*|\bselect agents?\b|\bdual[- ]use\b|\bBSL-?[34]\b", re.I)


def load_list(path: Path | None = None) -> dict:
    p = path or config.SCREEN / "biosafety-list.json"
    return json.loads(p.read_text(encoding="utf-8"))


def manual_skip_file() -> Path:
    return config.SCREEN / "manual-skip.json"


def manual_skip() -> set[int]:
    """Entry numbers withdrawn by hand (an M2 agent's concern flag): numbers only, no reasons
    (protocol 2). Every consumer of the screen treats them as skipped."""
    f = manual_skip_file()
    if not f.exists():
        return set()
    return {int(n) for n in json.loads(f.read_text(encoding="utf-8")).get("numbers", [])}


def manual_skip_sha() -> str | None:
    import hashlib
    f = manual_skip_file()
    return hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else None


def add_manual_skip(n: int) -> None:
    nums = sorted(manual_skip() | {int(n)})
    manual_skip_file().write_text(json.dumps({"numbers": nums, "note": "entries withdrawn by hand; numbers only"},
                                             indent=1) + "\n", encoding="utf-8")


_COMPILED: list = [None, None]          # (list object, compiled terms): one cache entry


def _compile_terms(lst: dict) -> list[tuple[dict, re.Pattern]]:
    if _COMPILED[0] is lst:
        return _COMPILED[1]
    out = _compile_terms_uncached(lst)
    _COMPILED[0], _COMPILED[1] = lst, out
    return out


def _compile_terms_uncached(lst: dict) -> list[tuple[dict, re.Pattern]]:
    out = []
    for t in lst["terms"]:
        flags = 0 if t.get("case_sensitive") else re.I
        out.append((t, re.compile(t["pattern"], flags)))
    return out


def zones(raw: dict) -> list[tuple[str, int | None, str]]:
    z = [("title", None, raw.get("title") or "")]
    for i, b in enumerate(raw.get("blocks", [])):
        z.append((b.get("section") or "?", i, (b.get("heading") or "") + "\n" + (b.get("markdown") or "")))
    if raw.get("change_note"):
        z.append(("change_note", CHANGE_NOTE_BLOCK, str(raw["change_note"])))
    return z


def _views(text: str):
    """(view, text, offset map to raw or None): the zone as written, and after the shared normaliser."""
    from . import textnorm
    c, starts, ends = textnorm.canon_spans(text, fold=True)
    return (("raw", text, None), ("canon", c, (starts, ends)))


def screen(raw: dict, lst: dict) -> dict:
    """Return the screen result for one entry. Offsets are into heading + '\\n' + markdown of the block."""
    terms = _compile_terms(lst)
    hits, seen = [], set()

    def add(kind, term, zone, sec, bi, view, idx, m):
        a = m.start() if idx is None else idx[0][m.start()]
        b = m.end() if idx is None else idx[1][m.end() - 1]
        key = (kind, term, bi, a)
        if key not in seen:
            seen.add(key)
            hits.append({"kind": kind, "term": term, "zone": zone, "section": sec, "block": bi,
                         "start": a, "end": b, "view": view})

    for sec, bi, text in zones(raw):
        zone = "primary" if sec in PRIMARY else "secondary"
        for view, vtext, idx in _views(text):
            for t, rx in terms:
                for m in rx.finditer(vtext):
                    add("listed", t["id"], zone, sec, bi, view, idx, m)
            for kind, rx in (("virus_word", VIRUS_RE), ("function_word", FUNCTION_RE)):
                for m in rx.finditer(vtext):
                    add(kind, m.group(0).lower(), zone, sec, bi, view, idx, m)
    listed = [h for h in hits if h["kind"] == "listed"]
    primary_words = [h for h in hits if h["kind"] != "listed" and h["zone"] == "primary"]
    if listed or primary_words:
        decision = "skip"
    elif hits:
        decision = "review"
    else:
        decision = "clear"
    return {"decision": decision, "hits": hits,
            "summary": sorted({f"{h['kind']}:{h['term']}@{h['section']}" for h in hits})}


def context(raw: dict, hit: dict, words: int = 12) -> str:
    """A short context string for the owner's review report (catalog text: keep out of git)."""
    text = dict(((bi, txt) for _, bi, txt in zones(raw)))[hit["block"]]
    left = text[:hit["start"]].split()[-words:]
    right = text[hit["end"]:].split()[:words]
    return " ".join(left) + " [[" + text[hit["start"]:hit["end"]] + "]] " + " ".join(right)


# ---------- sources ----------

SOURCES = {
    "select-agents": {
        "url": "https://www.selectagents.gov/sat/list.htm",
        "save_as": "select-agents-list.html",
        "compressed": False,
    },
    "ecfr-774-supp1": {
        "url": "https://www.ecfr.gov/api/versioner/v1/full/{date}/title-15.xml?part=774"
               "&appendix=Supplement+No.+1+to+Part+774",
        "save_as": "ecfr-15cfr774-supp1-1C351-1C354.txt",   # extract only; full XML hash in manifest
        "compressed": True,
    },
}


def _ecfr_extract(xml_bytes: bytes) -> str:
    plain = html.unescape(re.sub(r"<[^>]+>", " ", xml_bytes.decode("utf-8")))
    plain = re.sub(r"[ \t]+", " ", plain)
    a = re.search(r"1C351 Human and animal pathogens", plain).start()
    b = re.search(r"1C355 Chemical Weapons Convention", plain).start()
    seg = plain[a:b]
    return re.sub(r"\n\s*\n+", "\n", seg).strip() + "\n"


def fetch_sources(ecfr_date: str, out_dir: Path | None = None) -> dict:
    from . import net
    import hashlib

    out_dir = out_dir or config.SCREEN / "sources"
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest = {"fetched": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "files": {}}
    for key, s in SOURCES.items():
        url = s["url"].format(date=ecfr_date)
        r = net.fetch(url, purpose=f"biosafety-source:{key}", compressed=s["compressed"], timeout=300)
        if r.status != 200 or r.error:
            raise RuntimeError(f"{key}: HTTP {r.status} {r.error}")
        data = _ecfr_extract(r.body).encode("utf-8") if key.startswith("ecfr") else r.body
        (out_dir / s["save_as"]).write_bytes(data)
        manifest["files"][s["save_as"]] = {
            "url": url, "download_sha256": r.sha256, "download_bytes": len(r.body),
            "saved_sha256": hashlib.sha256(data).hexdigest(),
            "saved": "extract of ECCN 1C351-1C354 text" if key.startswith("ecfr") else "full page as received",
        }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8", newline="\n")
    return manifest


def source_text(name: str, src_dir: Path | None = None) -> str:
    p = (src_dir or config.SCREEN / "sources") / name
    t = p.read_text(encoding="utf-8")
    if name.endswith(".html"):
        t = html.unescape(re.sub(r"<[^>]+>", " ", t))
    return re.sub(r"\s+", " ", t)
