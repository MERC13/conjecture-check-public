"""M2 search functions and the entry point of the token tool (protocol section 6).

Run: .venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token <TOKEN> <command> [args]

The commands, roles, caps, logs and receipts live in m2tool; this module holds the routes it uses:
Europe PMC (R1, R5, R6, R7, abstracts and open full text), PubMed (R2), OpenAlex (R3, behind the shared
keyless budget), Semantic Scholar (R4, best effort) and Crossref title lookup.

WORK is doi:10.x/y, pmid:N, pmcid:PMCN, ppr:PPRN or openalex:WN (bare forms are recognised too).

Date rule: every record first public on or after 2026-12-17 (the catalog's launch) is dropped from
every list and cannot be opened; a record with no usable date is dropped too. Every fetch goes through
a Call that names its own log file; response bodies are cached by SHA-256 (gitignored).
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from . import config, net

CUTOFF = "2026-12-17"            # first public on or after this date: dropped
LAST_OK = "2026-12-16"
MAX_ROWS = 50
OPENALEX_RESERVE_USD = 0.02
CACHE: Path | None = None        # the run-wide cache; None means config.DATA/m2/cache, resolved per call
EPMC = "https://www.ebi.ac.uk/europepmc/webservices/rest/"
EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
ROUTE_OF = {"epmc": "R1", "pubmed": "R2", "openalex": "R3", "s2": "R4", "ref": "R5", "accession": "R6",
            "citations": "R7", "references": "R7", "open": "open", "fulltext": "open", "quote-check": "open"}


class ToolError(Exception):
    pass


# ---------------------------------------------------------------- IDs

ID_PREFIXES = ("doi", "pmid", "pmcid", "ppr", "openalex", "s2")


def norm_id(s: str) -> str:
    """Canonical 'kind:value' form for a work ID given in any common spelling."""
    s = (s or "").strip()
    low = s.lower()
    for p in ("https://doi.org/", "http://doi.org/", "https://dx.doi.org/", "doi.org/"):
        if low.startswith(p):
            return "doi:" + s[len(p):].strip().lower()
    if ":" in s:
        kind, val = s.split(":", 1)
        kind, val = kind.strip().lower(), val.strip()
        if kind == "doi":
            return "doi:" + val.lower()
        if kind == "pmid" and val.isdigit():
            return "pmid:" + val
        if kind in ("pmcid", "pmc") and re.fullmatch(r"(?i)(?:PMC)?\d+", val):
            return "pmcid:PMC" + re.sub(r"(?i)^pmc", "", val)
        if kind == "ppr" and re.fullmatch(r"(?i)(?:PPR)?\d+", val):
            return "ppr:PPR" + re.sub(r"(?i)^ppr", "", val)
        if kind == "openalex" and re.fullmatch(r"(?i)W?\d+", val):
            return "openalex:W" + re.sub(r"(?i)^w", "", val)
        if kind == "s2" and re.fullmatch(r"[A-Za-z0-9]{6,64}", val):
            return "s2:" + val
    if re.fullmatch(r"10\.\d{4,9}/\S+", s):
        return "doi:" + s.lower()
    if re.fullmatch(r"(?i)PMC\d+", s):
        return "pmcid:PMC" + s[3:]
    if re.fullmatch(r"(?i)PPR\d+", s):
        return "ppr:PPR" + s[3:]
    if re.fullmatch(r"\d{1,10}", s):
        return "pmid:" + s
    if re.fullmatch(r"(?i)W\d+", s):
        return "openalex:W" + s[1:]
    raise ToolError(f"not a work ID: {s!r} (use doi:, pmid:, pmcid:, ppr: or openalex:)")


@dataclass
class Hit:
    ids: list[str]                      # canonical IDs, primary first
    title: str = ""
    first_public: str | None = None     # YYYY-MM-DD
    year: int | None = None
    authors: str = ""
    venue: str = ""
    flags: list[str] = field(default_factory=list)

    @property
    def id(self) -> str:
        return self.ids[0]


def _ids(**kw) -> list[str]:
    out = []
    for kind in ("doi", "pmid", "pmcid", "ppr", "openalex", "s2"):
        v = kw.get(kind)
        if v:
            try:
                out.append(norm_id(f"{kind}:{v}"))
            except ToolError:
                pass
    return list(dict.fromkeys(out))


def date_status(h: Hit) -> str | None:
    """None if the hit may be shown; otherwise the reason it is dropped."""
    if h.first_public:
        return "after_cutoff" if h.first_public >= CUTOFF else None
    if h.year is not None and h.year < int(CUTOFF[:4]):
        return None
    return "undated"


# ---------------------------------------------------------------- query log









# ---------------------------------------------------------------- fetching

@dataclass
class Call:
    """One tool call's requests. `cache_dir` is the response cache (bodies by SHA-256); with
    `url_cache` on, a URL fetched before with status 200 is served from it and logged as a cache hit
    with the original SHA-256 (protocol 6.1). `log_path` and `purpose` go to net.fetch."""
    requests: list[dict] = field(default_factory=list)
    error: str | None = None
    cache_dir: Path | None = None
    url_cache: bool = False
    log_path: Path | None = None
    purpose: str = "m2-search"
    lock_wait: float | None = None
    deadline: float | None = None          # time.monotonic() after which no new request starts
    epmc_attempts: int | None = None       # cap on attempts for www.ebi.ac.uk (M2: 2)
    cache_statuses: tuple = (200,)         # statuses stored in the URL cache (the pool also stores 404s)
    last_headers: dict = field(default_factory=dict)

    def _cdir(self) -> Path:
        return self.cache_dir or CACHE or (config.DATA / "m2" / "cache")

    def get(self, url: str, *, max_attempts: int = 4) -> tuple[int, bytes]:
        key = hashlib.sha256(url.encode("utf-8")).hexdigest()
        uc = self._cdir() / "urls" / f"{key}.json"
        if self.url_cache and uc.exists():
            try:
                meta = json.loads(uc.read_text(encoding="utf-8"))
                body = (self._cdir() / "bodies" / meta["sha256"]).read_bytes()
                status = int(meta.get("status", 200))
                self.requests.append({"url": net.scrub_url(url), "status": status, "sha256": meta["sha256"], "cache": True})
                self.last_headers = {}
                return status, body
            except (OSError, ValueError, KeyError):
                pass
        if self.log_path is None:
            raise ToolError("no log path: every M2 fetch names its own log (protocol 3.0)")
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise TimeoutError("time budget for this call used up")
        if self.epmc_attempts and url.startswith("https://www.ebi.ac.uk/"):
            max_attempts = min(max_attempts, self.epmc_attempts)
        kw = {"purpose": self.purpose, "max_attempts": max_attempts}
        if self.log_path is not None:
            kw["log_path"] = self.log_path
        if self.lock_wait is not None:
            kw["lock_wait"] = self.lock_wait
        r = net.fetch(url, **kw)
        self.requests.append({"url": r.url, "status": r.status, "sha256": r.sha256})
        if (r.body or r.status != 200) and r.status in self.cache_statuses:
            d = self._cdir() / "bodies"
            d.mkdir(parents=True, exist_ok=True)
            (d / r.sha256).write_bytes(r.body or b"")
            if self.url_cache:
                uc.parent.mkdir(parents=True, exist_ok=True)
                uc.write_text(json.dumps({"sha256": r.sha256, "status": r.status, "t": round(time.time())}),
                              encoding="utf-8")
        if r.error:
            self.error = r.error
        self.last_headers = r.headers
        return r.status, r.body

    def json(self, url: str, **kw) -> dict:
        status, body = self.get(url, **kw)
        if status != 200:
            raise ToolError(f"HTTP {status}")
        try:
            return json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            if self.url_cache:              # an error page is not an answer: never serve it from the cache
                key = hashlib.sha256(url.encode("utf-8")).hexdigest()
                (self._cdir() / "urls" / f"{key}.json").unlink(missing_ok=True)
            raise ToolError("response is not JSON") from None


def _q(params: dict) -> str:
    return urllib.parse.urlencode(params, quote_via=urllib.parse.quote)


# ---------------------------------------------------------------- Europe PMC

def _epmc_hit(r: dict) -> Hit:
    src = r.get("source")
    ids = _ids(doi=r.get("doi"), pmid=r.get("pmid") or (r.get("id") if src == "MED" else None),
               pmcid=r.get("pmcid"), ppr=r.get("id") if src == "PPR" else None)
    if not ids and r.get("id"):
        ids = [f"epmc:{src}:{r['id']}"]
    pt = r.get("pubTypeList", {}).get("pubType", []) if isinstance(r.get("pubTypeList"), dict) else []
    ptype = r.get("pubType") or ""
    types = [t.lower() for t in (pt if isinstance(pt, list) else [pt])] + [ptype.lower()]
    flags = []
    if src == "PPR" or any("preprint" in t for t in types):
        flags.append("preprint")
    if any("review" in t for t in types):
        flags.append("review")
    year = r.get("pubYear")
    venue = r.get("journalTitle") or ""
    ji = r.get("journalInfo")
    if not venue and isinstance(ji, dict):
        venue = (ji.get("journal") or {}).get("title") or ""
    bd = r.get("bookOrReportDetails")
    if not venue and isinstance(bd, dict):
        venue = bd.get("publisher") or ""
    return Hit(ids=ids or ["?"], title=clean_title(r.get("title")),
               first_public=r.get("firstPublicationDate"), year=int(year) if str(year or "").isdigit() else None,
               authors=(r.get("authorString") or "")[:80], venue=venue[:60], flags=flags)


def clean_title(t: str | None) -> str:
    """Decode entities first, then drop tags (Europe PMC sends &lt;i&gt; in titles)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(t or ""))).strip()


def epmc_search(call: Call, query: str, rows: int, core: bool = False) -> tuple[list[Hit], int]:
    q = f"({query}) AND FIRST_PDATE:[1800-01-01 TO {LAST_OK}]"
    d = call.json(EPMC + "search?" + _q({"query": q, "format": "json", "pageSize": rows,
                                         "resultType": "core" if core else "lite"}))
    res = d.get("resultList", {}).get("result", []) or []
    return [_epmc_hit(r) for r in res], int(d.get("hitCount") or 0)


def epmc_record(call: Call, work: str) -> dict | None:
    """The Europe PMC core record for a canonical work ID, or None."""
    kind, val = work.split(":", 1)
    q = {"doi": f'DOI:"{val}"', "pmid": f"EXT_ID:{val} AND SRC:MED", "pmcid": f"PMCID:{val}",
         "ppr": f"EXT_ID:{val} AND SRC:PPR"}.get(kind)
    if q is None:
        return None
    d = call.json(EPMC + "search?" + _q({"query": q, "format": "json", "pageSize": 1, "resultType": "core"}))
    res = d.get("resultList", {}).get("result", []) or []
    return res[0] if res else None


def resolve_dates(call: Call, hits: list[Hit]) -> None:
    """Fill first_public for hits that only have a year in the cutoff year (citation lists)."""
    need = [h for h in hits if not h.first_public and h.year == int(CUTOFF[:4])]
    for i in range(0, len(need), 40):
        chunk = need[i:i + 40]
        parts = []
        for h in chunk:
            for x in h.ids:                   # any id with a lookup form (an s2: hit may carry a DOI)
                k, _, v = x.partition(":")
                if not v or '"' in v:
                    continue
                form = {"pmid": f"(EXT_ID:{v} AND SRC:MED)", "ppr": f"(EXT_ID:{v} AND SRC:PPR)",
                        "doi": f'DOI:"{v}"', "pmcid": f"PMCID:{v}"}.get(k)
                if form:
                    parts.append(form)
                    break
        if not parts:
            continue
        d = call.json(EPMC + "search?" + _q({"query": " OR ".join(parts), "format": "json",
                                             "pageSize": 100, "resultType": "lite"}))
        found = {}
        for r in d.get("resultList", {}).get("result", []) or []:
            hh = _epmc_hit(r)
            for x in hh.ids:
                found[x] = hh.first_public
        for h in chunk:
            for x in h.ids:
                if found.get(x):
                    h.first_public = found[x]
                    break


# ---------------------------------------------------------------- other engines

def pubmed_search(call: Call, query: str, rows: int) -> tuple[list[Hit], int]:
    d = call.json(EUTILS + "esearch.fcgi?" + _q({
        "db": "pubmed", "term": query, "retmode": "json", "retmax": rows, "sort": "relevance",
        "datetype": "edat", "mindate": "1800/01/01", "maxdate": LAST_OK.replace("-", "/")}))
    er = d.get("esearchresult", {})
    ids = er.get("idlist", []) or []
    if not ids:
        return [], int(er.get("count") or 0)
    s = call.json(EUTILS + "esummary.fcgi?" + _q({"db": "pubmed", "id": ",".join(ids), "retmode": "json"}))
    res = s.get("result", {})
    hits = []
    for uid in ids:
        r = res.get(uid) or {}
        aid = {a.get("idtype"): a.get("value") for a in r.get("articleids", []) if isinstance(a, dict)}
        entrez = next((h.get("date") for h in r.get("history", []) if h.get("pubstatus") == "entrez"), None)
        fp = None
        for cand in (entrez, r.get("sortpubdate")):
            m = re.match(r"(\d{4})/(\d{2})/(\d{2})", cand or "")
            if m:
                fp = "-".join(m.groups())
                break
        types = [t.lower() for t in r.get("pubtype", [])]
        hits.append(Hit(ids=_ids(doi=aid.get("doi"), pmid=uid, pmcid=aid.get("pmc")),
                        title=clean_title(r.get("title")), first_public=fp,
                        year=int(fp[:4]) if fp else None,
                        authors=", ".join(a.get("name", "") for a in r.get("authors", [])[:3])[:80],
                        venue=(r.get("source") or "")[:60],
                        flags=["review"] if any("review" in t for t in types) else []))
    return hits, int(er.get("count") or 0)


def _budget_file() -> Path:
    return config.STATE / "m2" / "openalex-budget.json"


def openalex_budget_ok() -> tuple[bool, str]:
    p = _budget_file()
    if not p.exists():
        return True, "unknown"
    try:
        b = json.loads(p.read_text(encoding="utf-8"))
        remaining, reset_at = float(b["remaining_usd"]), float(b["reset_at"])
    except (ValueError, KeyError, json.JSONDecodeError):
        return True, "unreadable"
    if time.time() >= reset_at:
        return True, "reset"
    return remaining > OPENALEX_RESERVE_USD, f"remaining ${remaining:.4f}"


def _save_budget(headers: dict) -> None:
    try:
        rem = float(headers.get("x-ratelimit-remaining-usd"))
        reset_s = float(headers.get("x-ratelimit-reset") or 86400)
    except (TypeError, ValueError):
        return
    p = _budget_file()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps({"remaining_usd": rem, "reset_at": time.time() + reset_s}), encoding="utf-8")


def openalex_search(call: Call, query: str, rows: int) -> tuple[list[Hit], int]:
    ok, why = openalex_budget_ok()
    if not ok:
        raise ToolError(f"budget_reserve: OpenAlex keyless budget at or below ${OPENALEX_RESERVE_USD} ({why})")
    d = call.json("https://api.openalex.org/works?" + _q({
        "search": query, "per-page": rows, "filter": f"to_publication_date:{LAST_OK}",
        "select": "id,doi,display_name,publication_date,publication_year,authorships,primary_location,type,ids"}))
    _save_budget(getattr(call, "last_headers", {}) or {})
    hits = []
    for w in d.get("results", []) or []:
        ids = w.get("ids") or {}
        pmid = str(ids.get("pmid") or "").rsplit("/", 1)[-1] or None
        pmcid = str(ids.get("pmcid") or "").rsplit("/", 1)[-1] or None
        doi = (w.get("doi") or "").replace("https://doi.org/", "") or None
        oa = str(w.get("id") or "").rsplit("/", 1)[-1] or None
        src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
        hits.append(Hit(ids=_ids(doi=doi, pmid=pmid, pmcid=pmcid, openalex=oa), title=w.get("display_name") or "",
                        first_public=w.get("publication_date"), year=w.get("publication_year"),
                        authors=", ".join((a.get("author") or {}).get("display_name", "") for a in (w.get("authorships") or [])[:3])[:80],
                        venue=src[:60], flags=["preprint"] if w.get("type") == "preprint" else []))
    return hits, int((d.get("meta") or {}).get("count") or 0)


def s2_search(call: Call, query: str, rows: int) -> tuple[list[Hit], int]:
    d = call.json("https://api.semanticscholar.org/graph/v1/paper/search?" + _q({
        "query": query, "limit": rows, "fields": "title,year,publicationDate,externalIds,venue,authors"}),
        max_attempts=2)
    hits = []
    for p in d.get("data", []) or []:
        x = p.get("externalIds") or {}
        hits.append(Hit(ids=_ids(doi=x.get("DOI"), pmid=x.get("PubMed"), pmcid=x.get("PubMedCentral"), s2=p.get("paperId")),
                        title=p.get("title") or "", first_public=p.get("publicationDate"), year=p.get("year"),
                        authors=", ".join(a.get("name", "") for a in (p.get("authors") or [])[:3])[:80],
                        venue=(p.get("venue") or "")[:60]))
    return hits, int(d.get("total") or 0)


def crossref_title(call: Call, title: str, rows: int = 3) -> list[Hit]:
    d = call.json("https://api.crossref.org/works?" + _q({
        "query.bibliographic": title, "rows": rows, "select": "DOI,title,issued,published,type,container-title,author"}))
    hits = []
    for it in d.get("message", {}).get("items", []) or []:
        parts = ((it.get("published") or it.get("issued") or {}).get("date-parts") or [[None]])[0]
        fp = None
        if parts and parts[0]:
            fp = "-".join(f"{int(p):02d}" if i else str(int(p)) for i, p in enumerate((parts + [1, 1])[:3]))
        hits.append(Hit(ids=_ids(doi=it.get("DOI")), title=" ".join(it.get("title") or []), first_public=fp,
                        year=int(parts[0]) if parts and parts[0] else None,
                        authors=", ".join(a.get("family", "") for a in (it.get("author") or [])[:3])[:80],
                        venue=" ".join(it.get("container-title") or [])[:60],
                        flags=["preprint"] if it.get("type") == "posted-content" else []))
    return hits


def epmc_links(call: Call, work: str, which: str, page: int = 1) -> tuple[list[Hit], int]:
    rec = epmc_record(call, work)
    if not rec:
        raise ToolError("work not found in Europe PMC")
    src, rid = rec.get("source"), rec.get("id")
    d = call.json(EPMC + f"{src}/{rid}/{which}?" + _q({"format": "json", "page": page, "pageSize": 100}))
    key = "citationList" if which == "citations" else "referenceList"
    items = (d.get(key) or {}).get("citation" if which == "citations" else "reference") or []
    hits = []
    for c in items:
        s, i = c.get("source"), c.get("id")
        ids = _ids(pmid=i if s == "MED" else None, ppr=i if s == "PPR" else None)
        if not ids:
            ids = [f"epmc:{s}:{i}"] if i else ["?"]
        y = c.get("pubYear")
        hits.append(Hit(ids=ids, title=clean_title(c.get("title")),
                        year=int(y) if str(y or "").isdigit() else None,
                        authors=(c.get("authorString") or "")[:80], venue=(c.get("journalAbbreviation") or "")[:60]))
    resolve_dates(call, hits)                     # citations and references alike (protocol 6.4)
    return hits, int(d.get("hitCount") or 0)


def accession_query(acc: str) -> str:
    """The one Europe PMC query for a data identifier: R6 and the 4.3 data-input filter both use it."""
    return f'ACCESSION_ID:"{acc}" OR "{acc}"'


# ---------------------------------------------------------------- texts of one work

def abstract_text(call: Call, work: str) -> tuple[Hit | None, str, str]:
    """(hit, abstract, where_from). Abstract from Europe PMC, else PubMed. Raises on the date rule."""
    rec = epmc_record(call, work) if not work.startswith(("openalex:", "s2:")) else None
    if rec is None and work.startswith("openalex:"):
        w = call.json("https://api.openalex.org/works/" + work.split(":", 1)[1])
        doi = (w.get("doi") or "").replace("https://doi.org/", "")
        if doi:
            rec = epmc_record(call, "doi:" + doi.lower())
    if rec is None:
        return None, "", ""
    h = _epmc_hit(rec)
    why = date_status(h)
    if why:
        raise ToolError(f"dropped by the date rule ({why}): first public {h.first_public or 'unknown'}")
    text, where = rec.get("abstractText") or "", "europepmc_abstract"
    if not text and rec.get("pmid"):
        status, body = call.get(EUTILS + "efetch.fcgi?" + _q({"db": "pubmed", "id": rec["pmid"],
                                                             "rettype": "abstract", "retmode": "xml"}))
        if status == 200:
            text = " ".join(_xml_text(e) for e in _safe_xml(body).iter("AbstractText"))
            where = "pubmed_abstract"
    return h, text, where


_DOCTYPE = re.compile(r"<!DOCTYPE[^\[>]*(?:\[[\s\S]*?\]\s*)?>", re.I)


def _safe_xml(body: bytes) -> ET.Element:
    """Parse untrusted XML with no entity expansion: the DOCTYPE (the only place entities can be
    declared) is removed first, and a document that still declares an entity is refused. ElementTree
    never fetches external resources. (defusedxml is not used: the package is standard-library only.)"""
    s = body.decode("utf-8", "replace")
    s = _DOCTYPE.sub("", s, count=1)
    if re.search(r"<!ENTITY|<!DOCTYPE", s, re.I):
        raise ToolError("XML with entity declarations refused")
    try:
        return ET.fromstring(s)
    except ET.ParseError as e:
        raise ToolError(f"unreadable XML: {e}") from None


def _xml_text(e: ET.Element) -> str:
    return re.sub(r"\s+", " ", "".join(e.itertext())).strip()


def fulltext(call: Call, work: str) -> tuple[Hit, list[dict]]:
    """Paragraphs of the open-access full text: [{'label', 'section', 'text'}]. Cached per work."""
    rec = epmc_record(call, work)
    if not rec:
        raise ToolError("work not found in Europe PMC")
    h = _epmc_hit(rec)
    why = date_status(h)
    if why:
        raise ToolError(f"dropped by the date rule ({why})")
    ftid = rec.get("pmcid") or (rec.get("id") if rec.get("source") == "PPR" else None)
    if not ftid or rec.get("inEPMC") != "Y" and rec.get("source") != "PPR":
        raise ToolError("no open-access full text in Europe PMC")
    cache = call._cdir() / "fulltext" / f"{ftid}.json"
    if cache.exists():
        return h, json.loads(cache.read_text(encoding="utf-8"))
    status, body = call.get(EPMC + f"{ftid}/fullTextXML")
    if (status >= 500 or status == 0) and re.fullmatch(r"PMC\d+", str(ftid)):
        # Europe PMC's full-text service failing (the smoke test met HTTP 500 on every article): the same
        # open-access article from PMC through E-utilities, used only if it carries the body text
        s2, b2 = call.get(EUTILS + "efetch.fcgi?" + _q({"db": "pmc", "id": str(ftid)[3:], "retmode": "xml"}))
        if s2 == 200 and b2 and b"<body" in b2:
            status, body = s2, b2
    if status != 200 or not body:
        raise ToolError(f"no open-access full text (HTTP {status})")
    root = _safe_xml(body)
    paras: list[dict] = []
    for i, p in enumerate(root.iter("abstract"), 1):
        paras.append({"label": f"abstract.{i}", "section": "Abstract", "text": _xml_text(p)})
    body_el = root.find(".//body")
    if body_el is not None:
        def walk(el, path):
            n = 0
            for child in el:
                if child.tag == "sec":
                    t = child.find("title")
                    walk(child, path + [_xml_text(t) if t is not None else "?"])
                elif child.tag == "p":
                    n += 1
                    paras.append({"label": f"{'/'.join(path) or 'body'}#p{n}", "section": " > ".join(path) or "body",
                                  "text": _xml_text(child)})
        walk(body_el, [])
    for fig in root.iter("caption"):
        paras.append({"label": f"caption#{len(paras)}", "section": "Captions", "text": _xml_text(fig)})
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(paras, ensure_ascii=False), encoding="utf-8")
    return h, paras




# ---------------------------------------------------------------- CLI





# ---------------------------------------------------------------- token mode (protocol 5.2)

TOKEN_RE = re.compile(r"^[0-9a-f]{32}$")


def private_dir() -> Path:
    p = config.load_env().get("M2_PRIVATE_DIR")
    if not p:
        raise ToolError("M2_PRIVATE_DIR is not set in .env")
    return Path(p) / "m2"


def resolve_token(tok: str) -> dict:
    if not TOKEN_RE.match(tok or ""):
        raise ToolError("not a token")
    f = private_dir() / "tokens.json"
    m = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    t = m.get(tok)
    if not t:
        raise ToolError("unknown token")
    return t


def work_dir(tok: str) -> Path:
    return config.DATA / "m2" / "work" / tok


def main(argv: list[str] | None = None) -> int:
    """Token mode only (protocol 5.2): `--token T COMMAND [ARGS]`. The earlier --audit mode is gone, so
    there is no way to search without a token, a role and a private log."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) >= 2 and argv[0] == "--token":
        from . import m2tool
        return m2tool.main(argv)
    print("usage: python -m conjcheck.search --token TOKEN COMMAND [ARGS]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
