"""Layer-2 checker tests on a synthetic entry (no catalog text)."""
import copy
import json
from pathlib import Path

from conjcheck import layer2

RAW = {
    "number": "7", "version": 2, "title": "Pond snails *Lymnaea stagnalis* skip a codon in shell genes",
    "blocks": [
        {"section": "Significance if true", "markdown": "If true, this would be a new kind of gene decoding."},
        {"section": "Summary", "markdown": (
            "In *Lymnaea stagnalis*, reads from shell-gland RNA skip the codon AGG at 41 of 44 sites, "
            "whereas genomic DNA reads keep it at all 44 sites [2]. The snails may thus decode shell genes "
            "with a shifted frame. A control snail, *Physa acuta*, showed no skipping at 0 of 30 sites.")},
        {"section": "Supporting evidence", "markdown": (
            "RNA-seq reads were mapped to the genome with a splice-aware aligner and counted per site. "
            "RNA-seq reads were mapped to the genome with a splice-aware aligner and counted per site.")},
    ],
}
GOOD = {
    "number": 7, "version": 2, "snapshot": "0007.v2.x.json", "biosafety_concern": False,
    "claim": {
        "ours": "The entry proposes that pond snails skip one codon in shell-gland RNA at 41 of 44 sites.",
        "taxon": {"name": "Lymnaea stagnalis",
                  "quote": {"block": 1, "text": "In Lymnaea stagnalis, reads from shell-gland RNA skip the codon AGG at 41 of 44 sites"}},
        "entity": {"text": "codon AGG in shell genes",
                   "quote": {"block": 1, "text": "reads from shell-gland RNA skip the codon AGG at 41 of 44 sites"}},
        "phenomenon": {"text": "RNA skips a codon kept in DNA",
                       "quote": {"block": 1, "text": "The snails may thus decode shell genes with a shifted frame."}},
        "direction_or_number": {"text": "41 of 44 sites skipped in RNA",
                                "quote": {"block": 1, "text": "skip the codon AGG at 41 of 44 sites, whereas genomic DNA reads keep it"}},
    },
    "organisms": [
        {"name": "Lymnaea stagnalis", "role": "focal",
         "quote": {"block": 1, "text": "In Lymnaea stagnalis, reads from shell-gland RNA skip the codon"}},
        {"name": "Physa acuta", "role": "control",
         "quote": {"block": 1, "text": "A control snail, Physa acuta, showed no skipping at 0 of 30 sites."}},
    ],
    "methods": [],
    "key_numbers": [
        {"ours": "41 of 44 sites skipped in RNA", "values": ["41", "44"], "role": "headline",
         "quote": {"block": 1, "text": "skip the codon AGG at 41 of 44 sites, whereas genomic DNA reads keep it"}},
    ],
    "uncertain": [],
}


def check(rec):
    return layer2.check_record(rec, RAW)


def test_good_record_passes():
    r = check(GOOD)
    assert r["ok"], r


def test_citation_markers_and_emphasis_are_ignored():
    rec = copy.deepcopy(GOOD)
    rec["organisms"][0]["quote"]["text"] = "In *Lymnaea stagnalis*, reads from shell-gland RNA skip the codon"
    assert check(rec)["ok"]


def test_absent_quote_fails():
    rec = copy.deepcopy(GOOD)
    rec["methods"] = [{"name": "read mapping", "kind": "sequencing_reanalysis",
                       "quote": {"block": 2, "text": "reads were mapped with a different aligner than the one used"}}]
    r = check(rec)
    assert not r["ok"] and r["failed"] == ["methods[0]"]


def test_ambiguous_quote_fails():
    rec = copy.deepcopy(GOOD)
    rec["methods"] = [{"name": "read mapping", "kind": "sequencing_reanalysis",
                       "quote": {"block": 2, "text": "RNA-seq reads were mapped to the genome with a splice-aware aligner"}}]
    r = check(rec)
    item = next(x for x in r["items"] if x["path"] == "methods[0]")
    assert r["failed"] == ["methods[0]"] and "ambiguous" in item["problems"][0]


def test_short_quote_fails_but_whole_title_is_allowed():
    rec = copy.deepcopy(GOOD)
    rec["organisms"][1]["quote"]["text"] = "A control snail, Physa acuta"
    assert check(rec)["failed"] == ["organisms[1]"]
    rec = copy.deepcopy(GOOD)
    rec["claim"]["taxon"]["quote"] = {"block": -1, "text": "Pond snails Lymnaea stagnalis skip a codon in shell genes"}
    assert check(rec)["ok"]


def test_number_not_in_quote_fails():
    rec = copy.deepcopy(GOOD)
    rec["key_numbers"][0]["ours"] = "93% of 44 sites skipped in RNA"
    r = check(rec)
    assert r["failed"] == ["key_numbers[0]"] and "number 93 not in quote" in r["items"][-1]["problems"]
    rec = copy.deepcopy(GOOD)
    rec["claim"]["ours"] = "The entry proposes that snails skip a codon at 93% of sites."
    assert check(rec)["failed"] == ["claim.ours"]


def test_name_check_accepts_abbreviation_and_rejects_wrong_name():
    assert layer2.name_in("Lymnaea stagnalis", "In L. stagnalis, reads")
    assert not layer2.name_in("Lymnaea stagnalis", "In Physa acuta, reads")
    rec = copy.deepcopy(GOOD)
    rec["organisms"][1]["name"] = "Physa fontinalis"
    assert check(rec)["failed"] == ["organisms[1]"]


def test_wrong_block_is_corrected_when_unique_elsewhere():
    rec = copy.deepcopy(GOOD)
    rec["organisms"][1]["quote"]["block"] = 2
    r = check(rec)
    item = next(x for x in r["items"] if x["path"] == "organisms[1]")
    assert r["ok"] and item["quote"]["block_corrected"] and item["quote"]["block"] == 1


def test_schema_errors():
    rec = copy.deepcopy(GOOD)
    rec["organisms"][0]["role"] = "main"
    del rec["uncertain"]
    errs = check(rec)["schema_errors"]
    assert any("role" in e for e in errs) and any("uncertain" in e for e in errs)
    rec = copy.deepcopy(GOOD)
    rec["version"] = 1
    assert not check(rec)["ok"]


def test_biosafety_stop_record_is_valid():
    rec = {**copy.deepcopy(GOOD), "biosafety_concern": True, "claim": None, "organisms": [], "methods": [],
           "key_numbers": []}
    r = check(rec)
    assert r["ok"] and r["biosafety_concern"]


def test_derived_view_has_offsets_but_no_quote_text():
    r = check(GOOD)
    dv = layer2.derived_view(GOOD, r, None)
    blob = json.dumps(dv)
    assert "whereas genomic DNA" not in blob and "shifted frame" not in blob
    q = dv["organisms"][1]["quote_at"]
    assert RAW["blocks"][q["block"]]["markdown"][q["start"]:q["end"]].startswith("A control snail")
    assert dv["organisms"][1]["agent_verdict"] == "not_verified" and dv["organisms"][1]["script_check"] == "pass"


def test_heading_quotes_have_heading_offsets():
    raw = copy.deepcopy(RAW)
    raw["blocks"].append({"section": "Data", "heading": "Shell-gland RNA runs from twelve adult pond snails in one study",
                          "markdown": "- SRR1000000"})
    rec = copy.deepcopy(GOOD)
    rec["methods"] = [{"name": "RNA data", "kind": "transcriptomics",
                       "quote": {"block": 3, "text": "Shell-gland RNA runs from twelve adult pond snails"}}]
    r = layer2.check_record(rec, raw)
    q = next(x for x in r["items"] if x["path"] == "methods[0]")["quote"]
    assert r["ok"] and q["field"] == "heading" and q["start"] == 0


def test_copied_wording_fails():
    rec = copy.deepcopy(GOOD)
    rec["key_numbers"][0]["ours"] = "Reads skip the codon AGG at 41 of 44 sites in RNA."
    r = check(rec)
    item = next(x for x in r["items"] if x["path"] == "key_numbers[0]")
    assert not item["ok"] and any("consecutive words" in p for p in item["problems"])
    rec = copy.deepcopy(GOOD)
    rec["claim"]["ours"] = "The entry proposes that the snails may thus decode shell genes with a shifted frame."
    assert check(rec)["failed"] == ["claim.ours"]


def test_six_shared_words_pass():
    rec = copy.deepcopy(GOOD)
    rec["key_numbers"][0]["ours"] = "In RNA, codon AGG at 41 of 44 positions was skipped."   # "codon agg at 41 of 44" = 6 words
    assert check(rec)["ok"]


def _setup_file(tmp_path, monkeypatch, rec, snap_name="0007.v2.aaaaaaaaaaaa.json"):
    monkeypatch.setattr(layer2, "EXTRACT", tmp_path / "extract")
    monkeypatch.setattr(layer2, "CHECK", tmp_path / "check")
    monkeypatch.setattr(layer2, "_raw_for", lambda n: (RAW, Path(snap_name)))
    (tmp_path / "extract").mkdir()
    if rec is not None:
        (tmp_path / "extract" / "0007.json").write_text(
            rec if isinstance(rec, str) else json.dumps(rec), encoding="utf-8")


def test_check_file_refuses_an_extraction_of_an_older_snapshot(tmp_path, monkeypatch):
    rec = copy.deepcopy(GOOD)
    rec["snapshot"] = "0007.v1.bbbbbbbbbbbb.json"
    _setup_file(tmp_path, monkeypatch, rec)
    res = layer2.check_file(7)
    assert res["ok"] is False and any("latest is 0007.v2" in e for e in res["schema_errors"])
    assert (tmp_path / "check" / "0007.json").exists()


def test_check_file_missing_and_not_json(tmp_path, monkeypatch):
    _setup_file(tmp_path, monkeypatch, None)
    assert layer2.check_file(7, write=False)["ok"] is False
    (tmp_path / "extract" / "0007.json").write_text("{not json", encoding="utf-8")
    res = layer2.check_file(7, write=False)
    assert res["ok"] is False and res["schema_errors"][0].startswith("not JSON")


# --- regressions from the second independent review -------------------------------------------

def _probs(rec, path):
    r = check(rec)
    return next(x["problems"] for x in r["items"] if x["path"] == path)


def test_numbers_come_from_the_entry_not_from_an_invented_marker():
    rec = copy.deepcopy(GOOD)
    k = rec["key_numbers"][0]
    k["quote"]["text"] = "skip the codon AGG at 41 of 44 sites [93], whereas genomic DNA reads keep it"
    k["ours"], k["values"] = "93 of 44 sites skipped in RNA", ["93"]
    assert any("93" in p for p in _probs(rec, "key_numbers[0]"))
    rec = copy.deepcopy(GOOD)
    rec["claim"]["direction_or_number"]["quote"]["text"] = (
        "skip the codon AGG at <x n=97.5> 41 of 44 sites, whereas genomic DNA reads keep it")
    rec["claim"]["ours"] = "The entry proposes that pond snails skip one codon in 97.5 percent of shell sites."
    assert any("97.5" in p for p in _probs(rec, "claim.ours"))


def test_every_published_field_is_copy_checked_and_length_limited():
    long = "In Lymnaea stagnalis, reads from shell-gland RNA skip the codon AGG"
    for path, setter in [
        ("claim.entity", lambda r: r["claim"]["entity"].__setitem__("text", long)),
        ("claim.direction_or_number", lambda r: r["claim"]["direction_or_number"].__setitem__("text", long)),
        ("organisms[0]", lambda r: r["organisms"][0].__setitem__("name", "Lymnaea stagnalis " + "x " * 10)),
    ]:
        rec = copy.deepcopy(GOOD)
        setter(rec)
        assert _probs(rec, path), path
    rec = copy.deepcopy(GOOD)
    rec["methods"] = [{"name": "reads were mapped to the genome with a splice-aware aligner", "kind": "transcriptomics",
                       "quote": {"block": 2, "text": "RNA-seq reads were mapped to the genome with a splice-aware aligner and counted per site. RNA-seq"}}]
    assert any("copies" in p or "limit" in p for p in _probs(rec, "methods[0]"))


def test_values_are_numbers_not_words():
    rec = copy.deepcopy(GOOD)
    rec["key_numbers"][0]["values"] = ["41 of 44 sites, whereas genomic DNA reads keep it"]
    assert any("words" in p or "not a number" in p for p in _probs(rec, "key_numbers[0]"))
    assert layer2.value_problems("41-44", "at 41 of 44 sites") == []
    assert layer2.value_problems("2.5-fold", "rose 2.5-fold here") == []
    assert layer2.value_problems("5.2 \u00d7 10\u207b\u2079\u00b3", "P = 5.2 \u00d7 10\u207b\u2079\u00b3 here") == []


def test_copy_check_sees_through_formatting():
    raw = copy.deepcopy(RAW)
    raw["blocks"].append({"section": "Supporting evidence", "markdown": (
        "Shell\u2014gland _transcripts_ from [adult snails](https://x.org/a) were sequenced<br>at "
        "two depths and showed the `same` skipped codon in every library.")})
    grams = layer2.entry_ngrams(raw)
    assert layer2.copied_run("shell gland transcripts from adult snails were sequenced at two depths", grams)
    raw["change_note"] = "Added a comparison with freshwater limpets collected in three distinct lakes."
    assert layer2.copied_run("a comparison with freshwater limpets collected in three distinct lakes",
                             layer2.entry_ngrams(raw))


def test_verifier_notes_never_reach_the_derived_view():
    rec = copy.deepcopy(GOOD)
    verdicts = {"items": [{"path": p, "verdict": "supported"} for p in layer2.item_paths(rec)],
                "entry": {"claim_faithful": True, "missing": ["x"], "notes": RAW["blocks"][1]["markdown"],
                          "anything": "else"}}
    verdicts["items"][0]["verdict"] = RAW["blocks"][1]["markdown"]
    dv = layer2.derived_view(rec, check(rec), verdicts)
    blob = json.dumps(dv)
    assert "Lymnaea stagnalis, reads from shell" not in blob and "anything" not in blob
    assert dv["entry_verdict"] == {"claim_faithful": True, "missing_count": 1}
    assert dv["claim"]["agent_verdict"] == "invalid"


def test_failing_items_publish_no_wording():
    rec = copy.deepcopy(GOOD)
    rec["claim"]["entity"]["text"] = "In Lymnaea stagnalis, reads from shell-gland RNA skip the codon AGG"
    dv = layer2.derived_view(rec, check(rec), None)
    assert dv["claim"]["slots"]["entity"]["value"] is None and dv["claim"]["slots"]["entity"]["script_check"] == "fail"


def test_stale_verdicts_are_not_attached():
    rec = copy.deepcopy(GOOD)
    old = {"items": [{"path": p, "verdict": "supported"} for p in layer2.item_paths(rec)]}
    assert layer2.verdicts_bound(rec, old, 100.0, 200.0)
    assert not layer2.verdicts_bound(rec, old, 300.0, 200.0)          # extraction changed after verification
    rec["organisms"].pop(0)
    assert not layer2.verdicts_bound(rec, old)                        # paths no longer match
    dv = layer2.derived_view(rec, check(rec), old, bound=False)
    assert all(o["agent_verdict"] == "not_verified" for o in dv["organisms"])


def test_name_boundaries_and_forms():
    assert not layer2.name_in("Lymnaea stagnalis", "In Lymnaea stagnalis2 reads")
    assert not layer2.name_in("   ", "anything at all")
    assert layer2.name_in("Candidatus Pelagibacter ubique", "cells of Ca. P. ubique grew")
    assert layer2.name_in("E. coli", "Growth of E. coli was slow")


def test_malformed_inputs_are_rejected_not_crashing():
    assert layer2.check_record([], RAW)["schema_errors"]
    dv = layer2.derived_view(GOOD, check(GOOD), {"items": [{"verdict": "supported"}, "junk"]})
    assert dv["claim"]["agent_verdict"] == "not_verified"


def test_check_file_reads_a_bom_file(tmp_path, monkeypatch):
    _setup_file(tmp_path, monkeypatch, None)
    rec = copy.deepcopy(GOOD)
    rec["snapshot"] = "0007.v2.aaaaaaaaaaaa.json"
    (tmp_path / "extract" / "0007.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(rec).encode())
    assert layer2.check_file(7, write=False)["ok"]
