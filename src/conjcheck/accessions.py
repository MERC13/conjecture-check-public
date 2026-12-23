"""Find database identifiers in catalog markdown.

Every identifier is typed and keeps its character offsets. Patterns run in priority order and a
later pattern never claims characters an earlier one claimed. Run ranges ("SRR1 to SRR9") are
expanded into the IDs between the endpoints, marked inferred=True, because the catalog does not list
them and numbering may not be contiguous. Accession-shaped tokens that no pattern claims, and ranges
that are not expanded, become warnings so new formats get noticed instead of silently dropped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# (type, category, regex). Category "data" = a dataset or record someone could download;
# "annotation" = a family/term identifier; "link" = DOI or URL.
PATTERNS: list[tuple[str, str, str]] = [
    ("url", "link", r"https?://[^\s<>\"'`\u2018\u2019\u201c\u201d\u2013\u2014\u3001\u3002\uff0c]+"),
    ("doi", "link", r"(?<![\w/.])10\.\d{4,9}/[^\s<>\"'`\u2018\u2019\u201c\u201d\u2013\u2014\u3001\u3002\uff0c]+"),
    ("pmc", "link", r"\bPMC\d{5,8}\b"),
    ("pmid", "link", r"(?:(?<=PMID )|(?<=PMID: )|(?<=PMID:))\d{6,9}\b"),
    ("sra_run", "data", r"\b[SED]RR\d{6,}\b"),
    ("sra_experiment", "data", r"\b[SED]RX\d{6,}\b"),
    ("sra_study", "data", r"\b[SED]RP\d{6,}\b"),
    ("sra_sample", "data", r"\b[SED]RS\d{6,}\b"),
    ("sra_submission", "data", r"\b[SED]RA\d{6,}\b"),
    ("biosample", "data", r"\bSAM[NED][A-Z]?\d{5,}\b"),
    ("bioproject", "data", r"\bPRJ[NED][A-Z]\d{3,}\b"),
    ("ena_analysis", "data", r"\bERZ\d{6,}\b"),
    ("assembly", "data", r"\bGC[AF]_\d{9}(?:\.\d+)?\b"),
    ("refseq", "data", r"\b(?:A[CP]|N[CGTWMRP]|X[MRP]|YP|WP)_\d{5,}(?:\.\d+)?\b|\bNZ_[A-Z]{2,6}\d{5,}(?:\.\d+)?\b"),
    ("pride", "data", r"\bPXD\d{6}\b"),
    ("massive", "data", r"\bMSV\d{9}\b"),
    ("jpost", "data", r"\bJPST\d{6}\b"),
    ("iprox", "data", r"\bIPX\d{7}\b"),
    ("metabolights", "data", r"\bMTBLS\d+\b"),
    ("geo", "data", r"\bG(?:SE|SM|PL|DS)\d{3,}\b"),
    ("arrayexpress", "data", r"\bE-[A-Z]{4}-\d+\b"),
    ("mgnify", "data", r"\bMGY[SA]\d{8}\b"),
    ("emdb", "data", r"\bEMD-\d{4,5}\b"),
    ("alphafold", "data", r"\bAF-[A-Z0-9]{6,10}-F\d+\b"),
    # a list after "PDB": "PDB 3LDY, 3M7K", "PDB 4HKR, 4HKS, 6BBF to 6BBI"; split into IDs in scan()
    # every PDB ID has a letter, so a year or a count after the list ("PDB 6VXX, 2020") is not one
    ("pdb", "data", r"\bPDB(?: IDs?| entries| entry| codes?)?:? [1-9](?=[A-Za-z0-9]{0,2}[A-Za-z])[A-Za-z0-9]{3}(?![A-Za-z0-9])"
                    r"(?:(?:, (?:and )?| and | to |/)[1-9](?=[A-Za-z0-9]{0,2}[A-Za-z])[A-Za-z0-9]{3}\b)*"),
    ("ensembl", "data", r"\bENS[A-Z]{0,6}[GTPE]\d{11}(?:\.\d+)?\b"),
    ("gwas_catalog", "data", r"\bGCST\d{6,}\b"),
    ("cncb_gsa", "data", r"\b(?:CRA|PRJCA|SAMC|HRA|CRR|CRX|OMIX)\d{6,}\b"),
    ("rnacentral", "data", r"\bURS[0-9A-F]{10}(?:_\d+)?\b"),
    ("ccds", "data", r"\bCCDS\d+(?:\.\d+)?\b"),
    ("mmetsp", "data", r"\bMMETSP\d{4}\b"),
    ("eukprot", "data", r"\bEP\d{5}\b"),
    ("metabolomics_workbench", "data", r"\b(?:ST|PR)\d{6}\b"),
    ("pfam", "annotation", r"\bPF\d{5}\b"),
    ("interpro", "annotation", r"\bIPR\d{6}\b"),
    ("rfam", "annotation", r"\bRF\d{5}\b"),
    ("pfam_duf", "annotation", r"\bDUF\d{2,4}\b"),
    ("tigrfam", "annotation", r"\bTIGR\d{5}\b"),
    ("ncbifam", "annotation", r"\bNF\d{6}(?:\.\d+)?\b"),
    ("go", "annotation", r"\bGO:\d{7}\b"),
    ("kegg_ko", "annotation", r"\bK\d{5}\b"),
    ("ec", "annotation", r"\bEC \d+\.\d+\.\d+\.\d+\b"),
    ("culture_collection", "strain", r"\b(?:RCC|CCMP|NIES-?|CCAP ?|UTEX ?|SAG ?|ATCC ?|DSM ?|JCM ?|NBRC ?|CBS ?|KCTC ?|LMG ?|NCIMB ?|NCTC ?|CECT ?|CIP ?|PCC ?)\d{2,6}(?:/\d+)?\b"),
    ("taxid", "annotation", r"(?<=taxid )\d+\b|(?<=txid)\d+\b|(?<=TaxID )\d+\b"),
    ("gtdb_placeholder", "taxon", r"\b(?:UBA|UMGS|RGIG)\d{3,}\b|\bCAG-\d{2,}\b"),
    ("gene_symbol", "gene", r"\b(?:LINC|LOC)\d{4,}\b"),
    ("locus_tag", "gene", r"\bNCU\d{5}\b|\b[A-Z][A-Za-z0-9]{2,7}_\d[A-Z0-9]*\d{3,}\b"),
    ("wgs", "data", r"\b[A-Z]{4}\d{8,10}(?:\.\d+)?\b|\b[A-Z]{6}\d{9,11}(?:\.\d+)?\b"),
    ("genbank_protein", "data", r"\b[A-Z]{3}\d{5}(?:\.\d+)?\b|\b[A-Z]{3}\d{7}(?:\.\d+)?\b"),
    ("genbank", "data", r"\b[A-NR-Z]\d{5}(?:\.\d+)?\b|\b[A-Z]{2}\d{6}(?:\.\d+)?\b|\b[A-Z]{2}\d{8}(?:\.\d+)?\b"),
    ("uniprot", "data", r"\b(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})(?:-\d+)?\b"),
]
# A fixed-format ID may be followed by "_" in file names (SRR12345678_1.fastq.gz, GSE123456_RAW.tar),
# where \b fails; so the trailing \b of every non-link pattern is "no letter or digit follows".
_END = r"(?![A-Za-z0-9])"
PATTERNS = [(t, c, p if c == "link" else re.sub(r"\\b(?=\||\)|$)", lambda _m: _END, p)) for t, c, p in PATTERNS]
_COMPILED = [(t, c, re.compile(p)) for t, c, p in PATTERNS]
CATEGORY = {t: c for t, c, _ in PATTERNS}

# Ranges between two IDs of the same prefix and width, on one line. A plain hyphen counts only
# when the prefix is written twice ("SRR1-SRR9"); a list bullet on the next line never does.
_SP = r"[ \t\u00a0\u2009\u202f]*"        # spaces, including no-break and thin spaces
RANGE_RE = re.compile(
    r"\b(?P<p>[SED]R[RXSP]|SAM[NED][A-Z]?|ERZ|PXD)(?P<a>\d{5,})"
    r"(?:" + _SP + r"(?:to|through|thru|\u2013|\u2014|\.\.)" + _SP + r"|-(?=[A-Z]))"
    r"(?P<p2>[SED]R[RXSP]|SAM[NED][A-Z]?|ERZ|PXD)?(?P<b>\d{5,})(?![A-Za-z0-9])")
# Other prefixes: only with the prefix written on both ends, and only for types whose numbering is
# a plain counter (GenBank, EukProt, GEO). Other typed ranges are warned about, not expanded.
# Endpoints may carry a version (MN908947.1) and an underscore prefix (GCA_, XP_); a plain hyphen
# counts when both endpoints carry the prefix ("MN908947-MN908950").
GENERIC_RANGE_RE = re.compile(
    r"\b(?P<p>[A-Z]{1,6}_?)(?P<a>\d{4,})(?P<va>\.\d+)?"
    r"(?:" + _SP + r"(?:to|through|thru|\u2013|\u2014)" + _SP + r"|-(?=[A-Z]))"
    r"(?P<p2>[A-Z]{1,6}_?)(?P<b>\d{4,})(?P<vb>\.\d+)?(?![A-Za-z0-9])")
EXPANDABLE = {"genbank", "genbank_protein", "eukprot", "geo"}
PDB_ID_RE = re.compile(r"(?<=[ ,/])[1-9](?=[A-Za-z0-9]{0,2}[A-Za-z])[A-Za-z0-9]{3}(?![A-Za-z0-9])")
MAX_RANGE = 5000

# Accession-shaped tokens: 1-6 capitals, optional underscore, 4+ digits, optional version.
SHAPE_RE = re.compile(r"\b[A-Z]{1,6}_?\d{4,}(?:\.\d+)?(?![A-Za-z0-9])")
_TRIM_TAIL = ".,;:*'\"`\u2018\u2019\u201c\u201d\u2013\u2014\u3001\u3002\uff0c"


@dataclass
class Hit:
    id: str
    type: str
    category: str
    start: int
    end: int
    inferred: bool = False
    range_text: str | None = None


@dataclass
class ScanResult:
    hits: list[Hit] = field(default_factory=list)
    warnings: list[dict] = field(default_factory=list)


def _trim_link(s: str) -> str:
    """Drop trailing punctuation and unbalanced closing brackets (keeps DOIs such as ...(02)00700-6)."""
    while s:
        last = s[-1]
        if last in _TRIM_TAIL:
            s = s[:-1]
            continue
        if last in ")]}":
            opener = {")": "(", "]": "[", "}": "{"}[last]
            if s.count(last) > s.count(opener):
                s = s[:-1]
                continue
        break
    return s


def scan(text: str) -> ScanResult:
    res = ScanResult()
    claimed = [False] * (len(text) + 1)

    link = [False] * (len(text) + 1)      # characters inside a URL or DOI: no range is read there

    def free(a: int, b: int) -> bool:
        return not any(claimed[a:b])

    for typ, cat, rx in _COMPILED:
        for m in rx.finditer(text):
            s, a = m.group(0), m.start()
            if cat == "link":
                s = _trim_link(s)
                if typ == "url" and "doi.org/" in s:
                    # keep a DOI link as a DOI too, so references and data links dedupe
                    doi = s.split("doi.org/", 1)[1]
                    if doi.startswith("10."):
                        res.hits.append(Hit(doi, "doi", "link", a + s.index("doi.org/") + len("doi.org/"),
                                            a + len(s)))
            b = a + len(s)
            if not s or not free(a, b):
                continue
            if typ == "pdb":
                ids = list(PDB_ID_RE.finditer(s))
                for k, im in enumerate(ids):
                    ia, ib = a + im.start(), a + im.end()
                    for i in range(ia, ib):
                        claimed[i] = True
                    res.hits.append(Hit(im.group(0).upper(), "pdb", cat, ia, ib))
                    if k and s[ids[k - 1].end():im.start()] == " to ":
                        res.warnings.append({"code": "range_not_expanded", "start": a + ids[k - 1].start(),
                                             "end": ib, "why": "PDB IDs are not a numeric series"})
                continue
            if typ == "uniprot" and not re.search(r"[A-Z].*\d.*[A-Z]|\d[A-Z]", s) and s[0] not in "OPQ":
                continue  # all-digit tails are more likely something else (O/P/Q + 5 digits is Swiss-Prot)
            for i in range(a, b):
                claimed[i] = True
                if cat == "link":
                    link[i] = True
            res.hits.append(Hit(s, typ, cat, a, b))

    for m in RANGE_RE.finditer(text):
        if any(link[m.start():m.end()]):
            continue
        p, p2, a_s, b_s = m.group("p"), m.group("p2"), m.group("a"), m.group("b")
        raw = m.group(0)
        if p2 and p2 != p:
            res.warnings.append({"code": "range_prefix_mismatch", "start": m.start(), "end": m.end()})
            continue
        if not p2 and len(b_s) != len(a_s):
            continue  # "SRR123456 to 9" style abbreviations are not trusted
        a, b = int(a_s), int(b_s)
        if b <= a or b - a > MAX_RANGE:
            res.warnings.append({"code": "range_not_expanded", "start": m.start(), "end": m.end(),
                                 "why": "end before start" if b <= a else f"span {b - a} > {MAX_RANGE}"})
            continue
        typ = next((t for t, _, rx in _COMPILED if rx.fullmatch(f"{p}{a_s}")), "unknown")
        width = len(a_s)
        if not p2:  # "SRR1 to 9..." with prefix dropped: endpoint b is not claimed yet
            res.hits.append(Hit(f"{p}{b_s}", typ, CATEGORY.get(typ, "data"), m.start("b"), m.end("b"),
                                inferred=False, range_text=raw))
        for k in range(a + 1, b):
            res.hits.append(Hit(f"{p}{k:0{width}d}", typ, CATEGORY.get(typ, "data"), m.start(), m.end(),
                                inferred=True, range_text=raw))

    for m in GENERIC_RANGE_RE.finditer(text):
        if any(link[m.start():m.end()]):
            continue
        p, p2, a_s, b_s = m.group("p"), m.group("p2"), m.group("a"), m.group("b")
        va, vb = m.group("va") or "", m.group("vb") or ""
        if RANGE_RE.match(text, m.start()):
            continue  # handled above
        typ = next((t for t, _, rx in _COMPILED if rx.fullmatch(f"{p}{a_s}{va}")), None)
        if typ is None or p2 != p or len(a_s) != len(b_s):
            continue
        a, b = int(a_s), int(b_s)
        if typ not in EXPANDABLE or b <= a or b - a > MAX_RANGE:
            res.warnings.append({"code": "range_not_expanded", "start": m.start(), "end": m.end(),
                                 "why": f"{typ} numbering is not a plain series" if typ not in EXPANDABLE
                                 else ("end before start" if b <= a else f"span {b - a} > {MAX_RANGE}")})
            continue
        for k in range(a + 1, b):
            # the endpoints' version goes on the IDs between them only when both endpoints agree
            res.hits.append(Hit(f"{p}{k:0{len(a_s)}d}{va if va == vb else ''}", typ, CATEGORY[typ], m.start(),
                                m.end(), inferred=True, range_text=m.group(0)))

    for m in SHAPE_RE.finditer(text):
        if free(m.start(), m.end()) and not re.fullmatch(r"[A-Z]{1,2}\d{4}", m.group(0)):
            res.warnings.append({"code": "unclaimed_accession_like", "token": m.group(0),
                                 "start": m.start(), "end": m.end()})
    return res
