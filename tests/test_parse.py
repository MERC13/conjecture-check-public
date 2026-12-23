"""Layer-1 parser tests.

Two kinds:
1. Facts about real entries 1, 2, 4 and 5 that a person can confirm in the raw text with a plain
   search (counts were checked with independent regex greps, not with the parser itself). These need
   the local snapshots (gitignored); they are skipped on a fresh clone until `conjcheck mirror` runs.
2. Synthetic edge cases written for this file (no catalog text).
"""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conjcheck import accessions as acc
from conjcheck import parse, textnorm

SNAP = Path(__file__).resolve().parents[1] / "data" / "raw" / "api" / "snapshots"
FILES = {1: "0001.v1.642d95766197.json", 2: "0002.v1.60d9a5fd7a55.json",
         4: "0004.v1.3855c4fd5e47.json", 5: "0005.v1.62fc93f61ff0.json",
         22: "0022.v1.a9e75133bbac.json", 32: "0032.v1.023f0af53f32.json", 43: "0043.v1.8dd88a43a9dd.json"}


def raw(n):
    p = SNAP / FILES[n]
    if not p.exists():
        pytest.skip("catalog snapshots not present (run conjcheck mirror)")
    return json.loads(p.read_text(encoding="utf-8"))


def ids(rec, typ=None, inferred=None):
    return {a["id"] for a in rec["accessions"]
            if (typ is None or a["type"] == typ) and (inferred is None or a["inferred"] == inferred)}


# ---------- real entries: hand-checkable facts ----------

def test_entry1_runs_and_ranges():
    r = parse.parse(raw(1))
    runs = ids(r, "sra_run")
    assert len(runs) == 29                       # 16 written out + 13 only inside two "X to Y" ranges
    assert len(ids(r, "sra_run", inferred=True)) == 13
    assert {f"SRR380640{k}" for k in range(67, 76)} <= runs       # SRR38064067 to SRR38064075
    assert {f"SRR38054{k}" for k in range(590, 605)} <= runs      # SRR38054590 to SRR38054604
    assert "10.6084/m9.figshare.32132794" in ids(r, "doi")
    assert "XP_004208646.1" in ids(r, "refseq")


def test_entry1_structure():
    r = parse.parse(raw(1))
    assert len(r["references"]) == 14
    assert len(r["followups"]["items"]) == 2
    assert len(r["evidence"]) == 4 and len(r["data_blocks"]) == 6
    assert all(set(e["fields"]) == {"data", "inputs", "method", "outputs"} for e in r["evidence"])
    assert r["number"] == 1 and r["version"] == 1 and r["being_tested"] is False
    assert not [w for w in r["warnings"] if w["code"] in ("cited_not_listed", "reference_unparsed", "unknown_section")]


def test_entry2_runs_and_seventy_run_rows():
    rw = raw(2)
    r = parse.parse(rw)
    assert len(ids(r, "sra_run")) == 139 and len(ids(r, "sra_run", inferred=True)) == 18
    assert {f"SRR416165{k}" for k in range(32, 50)} <= ids(r, "sra_run")   # "SRR41616532 to SRR41616549"
    table_db = r["data_blocks"][-1]
    md = rw["blocks"][table_db["block"]]["markdown"]
    seventy = [row for row in table_db["table"]["rows"] if "70 runs" in md[row[0][0]:row[0][1]]]
    assert len(seventy) == 2                     # one logical row split across two table rows
    import re
    n_runs = sum(len(re.findall(r"\b[SED]RR\d+", md[row[1][0]:row[1][1]])) for row in seventy)
    assert n_runs == 70
    ack = [db for db in r["data_blocks"] if db["is_acknowledgment"]]
    assert len(ack) == 1 and len(r["references"]) == 10 and len(r["followups"]["items"]) == 1


def test_entry4_identifiers():
    r = parse.parse(raw(4))
    assert len(ids(r, "pride")) == 10
    assert len(ids(r, "ena_analysis")) == 3
    dois = ids(r, "doi")
    assert len(dois) == 5 and not any(d.endswith((";", ")", ".")) for d in dois)
    assert "10.1038/s41467-018-05980-1" in dois
    assert len(r["references"]) == 14


def test_entry4_evidence_names_a_source_with_no_data_block():
    rw = raw(4)
    r = parse.parse(rw)
    unmatched = [d for d in r["evidence_data_names"] if not d["matches_data_heading"]]
    assert [parse.text_at(rw, d["block"], d["span"]) for d in unmatched] == ["Public peptide reference spectra"]
    assert {"code": "evidence_data_names_not_headings", "count": 1, "of": len(r["evidence_data_names"])} in r["notes"]
    assert not r["warnings"]                       # a fact about the entry, not a parser problem


def test_entry5_runs_strains_and_background_genera():
    r = parse.parse(raw(5))
    assert len(ids(r, "sra_run")) == 36 and len(ids(r, "sra_study")) == 5
    assert "RCC1216" in ids(r, "culture_collection")
    assert any(w.get("token") == "AWI1516" for w in r["warnings"])        # unknown strain format -> warning
    names = {o["name"]: o["sections"] for o in r["organisms"]}
    assert names["Plasmodium"] == {"Summary": 1} and names["Trypanosoma"] == {"Summary": 1}
    assert r["evidence_data_names"] and all(d["matches_data_heading"] for d in r["evidence_data_names"])
    assert len(r["references"]) == 15


def test_entry32_outcome_disclosure_and_experimental_evidence():
    # Entry 32 has status "finding": an Outcome block, a "Significance" block (not "Significance if
    # true"), two "Experimental evidence" blocks and a patent Disclosure.
    rw = raw(32)
    r = parse.parse(rw)
    assert rw["status"] == "finding" and rw["being_tested"] is False
    assert r["outcome"]["label"] == "Experimentally supported"
    assert r["outcome"]["by"] == "Anthropic" and r["outcome"]["when"] == "December 2026"
    assert r["disclosure"]["mentions_patent"] is True
    assert len(r["experimental_evidence"]) == 2 and r["significance"]["heading_form"] == "Significance"
    assert not [w for w in r["warnings"] if w["code"] == "unknown_section"]
    thesis = [x for x in r["references"] if x["n"] == 5]
    assert thesis and thesis[0]["kind"] == "thesis" and thesis[0]["year"] == 2014 and thesis[0]["format"] == "loose"


def test_entry22_being_tested_by():
    r = parse.parse(raw(22))
    assert r["being_tested"] is True and r["outcome"]["label"] == "Being tested"
    assert r["outcome"]["by"] == "the University of Chicago" and r["outcome"]["when"] is None


def test_entry43_untitled_references_are_kept():
    # refs 10-12 have no quoted title (a post on X and two GitHub repositories); they used to be
    # dropped, which made citations [10]-[12] look unlisted
    r = parse.parse(raw(43))
    kinds = {x["n"]: x["kind"] for x in r["references"]}
    assert kinds[10] == "social_post" and kinds[11] == "code_repository" and kinds[12] == "code_repository"
    assert r["citations"]["cited"] and set(r["citations"]["cited"]) <= set(r["citations"]["listed"])
    assert not [w for w in r["warnings"] if w["code"] in ("reference_unparsed", "cited_not_listed",
                                                          "reference_numbering_gap")]


def test_loose_reference_and_outcome_synthetic():
    md = ("1. Doe 2020, Journal. \u201cA title.\u201d Link\n"
          "2. Roe 2025, GitHub repository roe/tools (not peer-reviewed). Did a thing. Link\n"
          "3. Big Journal 2026. \u201cNo authors here.\u201d Link\n"
          "4. Someone, doctoral thesis, Some University. Proposed a thing. Link")
    rw = {"number": "9", "version": 1, "status": "finding", "being_tested": False, "published": "x",
          "url": "u", "title": "T",
          "blocks": [{"section": "Outcome", "markdown": "**Experimentally supported** Tested by Lab X, May 2026\n\nIt worked."},
                     {"section": "Summary", "markdown": "We saw it [1, 2] and [3\u20134]."},
                     {"section": "References", "markdown": md}]}
    r = parse.parse(rw)
    got = [(x["n"], x["format"], x["kind"], x["year"]) for x in r["references"]]
    assert got == [(1, "standard", "publication", 2020), (2, "loose", "code_repository", 2025),
                   (3, "loose", "publication", 2026), (4, "loose", "thesis", None)]
    assert r["outcome"] == {"block": 0, "label": "Experimentally supported", "by": "Lab X", "when": "May 2026",
                            "label_span": [2, 26]}
    assert not r["warnings"] or {w["code"] for w in r["warnings"]} <= {"missing_section"}


def test_claim_candidate_is_last_summary_sentence():
    rw = raw(1)
    r = parse.parse(rw)
    c = r["claim_candidates"][0]
    text = parse.text_at(rw, c["block"], c["span"])
    assert text.startswith("These ciliates may thus") and text.endswith(".")


def test_derived_view_has_no_prose():
    rw = raw(2)
    dv = parse.derived_view(parse.parse(rw), "0" * 64)
    blob = json.dumps(dv, ensure_ascii=False)
    summary = rw["blocks"][1]["markdown"]
    for sent in parse.sentences(summary):
        assert textnorm.canon(sent[0])[:60] not in blob


# ---------- canon / verbatim matching ----------

def test_canon_strips_emphasis_and_citations():
    rw = raw(1)
    quote = "which Epistylis gene models annotate as untranslated."
    status, start, folded = textnorm.find_unique(quote, rw["blocks"][1]["markdown"])
    assert status == "unique" and not folded
    assert rw["blocks"][1]["markdown"][start:start + 5] == "which"


def test_canon_folding_is_reported():
    status, _, folded = textnorm.find_unique("Depositors' sequencing reads", "Depositors\u2019 sequencing reads")
    assert status == "unique" and folded


def test_subscripts_survive_canon():
    rw = raw(4)
    md = rw["blocks"][5]["markdown"]
    assert textnorm.find_unique("Losses of H\u2082SO\u2083 and SO\u2083 were counted", md)[0] == "unique"


def test_numbers():
    assert textnorm.numbers("about 94% of 8,515 reads, 1.5% and SRR123 C4H7") == ["94", "8515", "1.5"]
    assert textnorm.numbers("seen 8 times against \u2212199") == ["8", "-199"]


def test_ambiguous_span():
    assert textnorm.find_unique("the cat", "the cat sat on the cat")[0] == "ambiguous"


def test_canon_map_offsets_point_into_raw():
    text = "A *b* c [3] d."
    c, idx = textnorm.canon_map(text)
    assert c == "A b c d."
    assert text[idx[c.index("d")]] == "d"


# ---------- accession edge cases (synthetic text) ----------

def scan_ids(text):
    return {(h.id, h.type, h.inferred) for h in acc.scan(text).hits}


def test_doi_with_parentheses_and_trailing_punctuation():
    s = scan_ids("see doi:10.1016/S0092-8674(02)00700-6. And (10.1038/nature12373).")
    assert ("10.1016/S0092-8674(02)00700-6", "doi", False) in s
    assert ("10.1038/nature12373", "doi", False) in s


def test_doi_link_counts_as_doi():
    assert ("10.5281/zenodo.123", "doi", False) in scan_ids("https://doi.org/10.5281/zenodo.123")


@pytest.mark.parametrize("sep", [" to ", "\u2013", " through ", "-SRR"])
def test_range_forms(sep):
    text = "runs SRR1000000" + (sep if sep != "-SRR" else "-SRR") + ("1000003" if sep == "-SRR" else "SRR1000003")
    if sep == "-SRR":
        text = "runs SRR1000000-SRR1000003"
    s = scan_ids(text)
    assert ("SRR1000001", "sra_run", True) in s and ("SRR1000002", "sra_run", True) in s
    assert ("SRR1000003", "sra_run", False) in s


def test_list_bullets_are_not_ranges():
    res = acc.scan("- SRR1000000\n- SRR1000005\n")
    assert not [h for h in res.hits if h.inferred] and not res.warnings


def test_huge_range_warns():
    res = acc.scan("SRR1000000 to SRR1999999")
    assert [w["code"] for w in res.warnings] == ["range_not_expanded"]


def test_other_databases():
    s = {(i, t) for i, t, _ in scan_ids(
        "MN908947.3, PDB 6VXX, P0DTC2, EMD-21375, JAAAAA010000001, GCA_000001405.29, PXD012345, "
        "SAMN01234567, PRJEB12345, ERZ1234567, GSE12345, E-MTAB-1234, PF00069, MGYS00001234")}
    assert {("MN908947.3", "genbank"), ("6VXX", "pdb"), ("P0DTC2", "uniprot"), ("EMD-21375", "emdb"),
            ("JAAAAA010000001", "wgs"), ("GCA_000001405.29", "assembly"), ("PXD012345", "pride"),
            ("SAMN01234567", "biosample"), ("PRJEB12345", "bioproject"), ("ERZ1234567", "ena_analysis"),
            ("GSE12345", "geo"), ("E-MTAB-1234", "arrayexpress"), ("PF00069", "pfam"),
            ("MGYS00001234", "mgnify")} <= s


def test_more_databases_and_retyped_ids():
    s = {(i, t) for i, t, _ in scan_ids(
        "PMC12345678, PMID: 12345678, GCST90000001, CRA000001, URS0000ABCDEF, CCDS12345.1, MMETSP0001, "
        "EP00001, ST000001, DUF1234, TIGR00001, NF000001, UBA1234, CAG-123, LINC01234, LOC123456, "
        "NCU01234, ABCD_1234, Q12345, Y12345")}
    assert {("PMC12345678", "pmc"), ("12345678", "pmid"), ("GCST90000001", "gwas_catalog"),
            ("CRA000001", "cncb_gsa"), ("URS0000ABCDEF", "rnacentral"), ("CCDS12345.1", "ccds"),
            ("MMETSP0001", "mmetsp"), ("EP00001", "eukprot"), ("ST000001", "metabolomics_workbench"),
            ("DUF1234", "pfam_duf"), ("TIGR00001", "tigrfam"), ("NF000001", "ncbifam"),
            ("UBA1234", "gtdb_placeholder"), ("CAG-123", "gtdb_placeholder"), ("LINC01234", "gene_symbol"),
            ("LOC123456", "gene_symbol"), ("NCU01234", "locus_tag"), ("ABCD_1234", "locus_tag"),
            ("Q12345", "uniprot"), ("Y12345", "genbank")} <= s


def test_pdb_lists_and_alphanumeric_ranges():
    res = acc.scan("structures (PDB 1ABC, 2DEF and 3GHI) and PDB 4JKL to 4JKN, then 5MNO.")
    assert [h.id for h in res.hits if h.type == "pdb"] == ["1ABC", "2DEF", "3GHI", "4JKL", "4JKN"]
    assert [w["code"] for w in res.warnings] == ["range_not_expanded"]


def test_genbank_and_eukprot_ranges():
    s = scan_ids("GenBank AB123450 to AB123453 and EukProt EP00010 to EP00012; PRJNA100 to PRJNA105")
    assert {("AB123451", "genbank", True), ("AB123452", "genbank", True), ("EP00011", "eukprot", True)} <= s
    assert not any(t == "bioproject" and inf for _, t, inf in s)
    w = acc.scan("GCA_000000001.1 to GCA_000000009.1 and PRJNA1000 to PRJNA1005").warnings
    # neither assembly nor bioproject numbers are a plain series: both ranges are warned about
    assert [x["code"] for x in w] == ["range_not_expanded", "range_not_expanded"]


def test_unclaimed_shape_warns():
    res = acc.scan("strain XYZ12345678 was used")
    assert [w["token"] for w in res.warnings if w["code"] == "unclaimed_accession_like"] == ["XYZ12345678"]


def test_sentence_splitter_keeps_abbreviations():
    s = [x[0] for x in parse.sentences("In C. glomerata (Fig. 1a) reads lack it. Next one, e.g. this.")]
    assert s == ["In C. glomerata (Fig. 1a) reads lack it.", "Next one, e.g. this."]


# ---------- UTF-8 through a pipe ----------

def test_cli_status_utf8_through_pipe():
    out = subprocess.run([sys.executable, "-I", "-m", "conjcheck", "status"], capture_output=True)
    assert out.returncode == 0, out.stderr.decode("utf-8", "replace")
    json.loads(out.stdout.decode("utf-8"))


def test_print_subscripts_through_pipe():
    code = "import sys; from conjcheck.__main__ import main; sys.stdout.reconfigure(encoding='utf-8'); print('C\u2084H\u2087NO\u2084S')"
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True)
    assert out.returncode == 0 and out.stdout.decode("utf-8").strip() == "C\u2084H\u2087NO\u2084S"


# --- regressions from the independent code review ---------------------------------------------

def test_bracketed_dates_and_intervals_are_not_citations():
    assert parse._cites("accessed [2024-01-15] online") == []
    assert parse._cites("sizes [10-500] bp, see [3], [5-7] and [2, 4]") == [3, 5, 6, 7, 2, 4]
    assert parse._cites("[0]") == []


def test_canon_keeps_comparisons_but_drops_tags():
    c = textnorm.canon("significant (p < 0.05) where expression was > 2 fold <sup>a</sup> here")
    assert "p < 0.05" in c and "> 2 fold" in c and "sup" not in c


def test_offsets_exact_for_decomposed_text():
    hay = "Universite\u0301 de Paris collected the twelve samples used for the main analysis here."
    q = "collected the twelve samples used for the main analysis"
    status, a, b, _ = textnorm.locate(q, hay)
    assert status == "unique" and hay[a:b] == q
    status, a, b, _ = textnorm.locate("Universit\u00e9 de Paris collected", hay)
    assert hay[a:b] == "Universite\u0301 de Paris collected"


def test_quote_must_sit_on_word_boundaries():
    hay = "Treated fish showed an insignificant change in expression of the twelve target genes."
    assert textnorm.locate("significant change in expression of the twelve target genes", hay)[0] == "absent"
    assert textnorm.locate("insignificant change in expression of the twelve target genes", hay)[0] == "unique"


def test_number_readings():
    from conjcheck import layer2
    # the quote's numbers are read as written: "1,000" never offers "1" or "000"
    assert layer2.numbers_missing("1 cell", "about 1,000 cells") == ["1"]
    assert layer2.numbers_missing("residues 245 and 248", "mutations at residues 245,248 and 273") == ["245", "248"]
    assert layer2.numbers_missing("8,515 reads", "a total of 8\u2009515 reads") == []
    assert layer2.numbers_missing("residues 245,248", "residues 245 and 248") == []   # ours may list in comma form
    assert layer2.numbers_missing("12 genes", "eleven genes") == ["12"]
    assert layer2.numbers_missing("10^9 cells", "about 10\u2079 cells") == []


def test_pdb_list_stops_at_years_and_counts():
    assert scan_ids("the spike structure (PDB 6VXX, 2020) was used") == {("6VXX", "pdb", False)}
    assert scan_ids("PDB 6VXX and 1000 other models") == {("6VXX", "pdb", False)}


def test_ids_followed_by_underscore_in_file_names():
    s = scan_ids("reads SRR12345678_1.fastq.gz and SRR12345678_2.fastq.gz; file GSE123456_RAW.tar")
    assert ("SRR12345678", "sra_run", False) in s and ("GSE123456", "geo", False) in s


def test_more_range_forms():
    s = scan_ids("GenBank MN908947.1 to MN908950.1")
    assert {("MN908948.1", "genbank", True), ("MN908949.1", "genbank", True)} <= s
    assert ("MN908948", "genbank", True) in scan_ids("MN908947-MN908950")
    assert ("SRR1000001", "sra_run", True) in scan_ids("SRR1000000\u00a0to\u00a0SRR1000003")
    w = acc.scan("XP_004208646.1 to XP_004208650.1").warnings
    assert [x["code"] for x in w] == ["range_not_expanded"]


def test_links_stop_at_curly_quotes_and_dashes():
    ids = {h.id for h in acc.scan("archived at Zenodo (\u201c10.5281/zenodo.123\u201d).").hits}
    assert ids == {"10.5281/zenodo.123"}
    ids = {h.id for h in acc.scan("deposited\u201410.5281/zenodo.123\u2014and").hits}
    assert ids == {"10.5281/zenodo.123"}


def test_doi_from_url_offset():
    t = "https://example.org/x?ref=10.5/a&u=https://doi.org/10.1038/abc"
    h = next(h for h in acc.scan(t).hits if h.type == "doi" and h.id == "10.1038/abc")
    assert t[h.start:h.end] == "10.1038/abc"


def test_sentence_split_after_single_capital_and_end_offsets():
    t = "The mutation disrupts mitochondrial complex I. Respiration then falls by 40%. Cells die."
    assert [x[0] for x in parse.sentences(t)][0] == "The mutation disrupts mitochondrial complex I."
    assert len(parse.sentences("Growth of E. coli was slow. It stopped.")) == 2
    t = "First claim here. Second claim has no period\n"
    for seg, a, b in parse.sentences(t):
        assert t[a:b] == seg


def test_escaped_pipe_in_table_cell():
    md = "| A | B | C |\n|---|---|---|\n| C | x \\| y | z |"
    row = parse.parse_data_block(md, None)["table"]["rows"][-1]
    assert len(row) == 3 and md[row[1][0]:row[1][1]] == "x \\| y"


def test_reference_followup_and_list_item_spans_resolve_exactly():
    refs = "1. Doe J, Roe K 2020, Nature Things. \u201cA careful title.\u201d A note here. Link"
    rw = {"number": "9", "version": 1, "status": "conjecture", "being_tested": False, "published": "x",
          "url": "u", "title": "T",
          "blocks": [{"section": "Summary", "markdown": "We saw it [1]."},
                     {"section": "Potential follow-ups", "markdown": "1. **Does it hold in mice?** Test it in mice."},
                     {"section": "Data", "heading": "Reads", "markdown": "- SRR1000000 reads\n- SRR1000001 reads"},
                     {"section": "References", "markdown": refs}]}
    r = parse.parse(rw)
    ref = r["references"][0]
    assert ref["format"] == "standard"
    got = {k: parse.text_at(rw, ref["block"], ref[k]) for k in ("authors", "venue", "title", "note")}
    assert got == {"authors": "Doe J, Roe K", "venue": "Nature Things", "title": "A careful title.",
                   "note": "A note here."}
    fu = r["followups"]
    assert parse.text_at(rw, fu["block"], fu["items"][0]["question"]) == "Does it hold in mice?"
    items = r["data_blocks"][0]["list_items"]
    assert [rw["blocks"][2]["markdown"][a:b] for a, b in items] == ["SRR1000000 reads", "SRR1000001 reads"]


def test_numbers_do_not_split_at_quote_edges():
    hay = "Skipping rose in the mutant line by about 2.5-fold relative to wild type, in 1,248 cells."
    assert textnorm.locate("Skipping rose in the mutant line by about 2", hay)[0] == "absent"
    assert textnorm.locate("relative to wild type, in 1", hay)[0] == "absent"
    assert textnorm.locate("Skipping rose in the mutant line by about 2.5-fold", hay)[0] == "unique"


def test_block_tags_count_as_spaces():
    hay = "The effect<br>increased sharply in the treated group of fish over two weeks."
    assert textnorm.locate("increased sharply in the treated group of fish", hay)[0] == "unique"
    assert "10 6" not in textnorm.canon("10<sup>6</sup> cells")


def test_year_range_past_the_reference_list_is_not_cited():
    rw = {"number": "9", "version": 1, "status": "conjecture", "being_tested": False, "published": "x",
          "url": "u", "title": "T",
          "blocks": [{"section": "Summary", "markdown": "Values in [2020-2024] were steady [1]; see [9999]."},
                     {"section": "References", "markdown": "1. Doe J 2020, Nature Things. \u201cA title.\u201d Link"}]}
    r = parse.parse(rw)
    assert r["citations"]["cited"] == [1]
    assert {"code": "brackets_past_reference_list", "count": 2} in r["notes"]


def test_range_inside_a_link_is_not_expanded():
    hits = acc.scan("archive https://example.org/sets/MN908947-MN908950.zip here").hits
    assert not any(h.inferred for h in hits)


def test_pdb_id_with_chain_suffix():
    assert ("6VXX", "pdb", False) in scan_ids("structure PDB 6VXX_A was used")
