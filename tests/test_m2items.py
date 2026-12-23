"""Written-item scripts (protocol 4.1, 4.3, 4.4) and token issuance (5.2)."""
import hashlib
import json
import re
import urllib.parse
from collections import Counter

import pytest

from conjcheck import config, m2draw, m2items, net, search


@pytest.fixture
def env(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    monkeypatch.setattr(config, "load_env", lambda path=None: {"CONTACT_EMAIL": "someone@example.org",
                                                               "M2_PRIVATE_DIR": str(priv)})
    db = {"acc": {}, "core": {}, "refs": {}, "cites": {}, "bioproject": [], "bp_mentions": {}}

    def fake_fetch(url, *, purpose, max_attempts=4, log_path=None, lock_wait=None):
        net.check_allowed(url)
        u = urllib.parse.unquote(url)
        if "esearch.fcgi" in u:
            body = {"esearchresult": {"idlist": [str(i) for i in range(len(db["bioproject"]))]}}
        elif "esummary.fcgi" in u:
            body = {"result": {str(i): {"project_acc": a} for i, a in enumerate(db["bioproject"])}}
        elif "ACCESSION_ID" in u:
            acc = re.search(r'ACCESSION_ID:"([^"]+)"', u).group(1)
            recs = db["acc"].get(acc, [])
            if acc in db["bp_mentions"]:
                recs = db["bp_mentions"][acc]
            body = {"hitCount": len(recs), "resultList": {"result": recs}}
        elif "/references?" in u or "/citations?" in u:
            pmid = re.search(r"MED/(\d+)/", u).group(1)
            which = "references" if "/references?" in u else "citations"
            lst = db["refs" if which == "references" else "cites"].get(pmid, [])
            body = {"hitCount": len(lst), ("referenceList" if which == "references" else "citationList"):
                    {("reference" if which == "references" else "citation"): [
                        {"id": x, "source": "MED", "title": "t", "pubYear": "2019"} for x in lst]}}
        elif "europepmc" in u:
            m = re.search(r"EXT_ID:(\w+)", u)
            r = db["core"].get(m.group(1)) if m else None
            body = {"hitCount": 1 if r else 0, "resultList": {"result": [r] if r else []}}
        else:
            raise AssertionError(url)
        raw = json.dumps(body).encode()
        return net.Response(url=url, status=200, headers={}, body=raw, sha256=hashlib.sha256(raw).hexdigest(), attempts=1)

    monkeypatch.setattr(search.net, "fetch", fake_fetch)
    m2draw.make_secret()
    return {"db": db, "call": search.Call(cache_dir=tmp_path / "c", log_path=tmp_path / "f.jsonl"), "priv": priv / "m2"}


def med(i, date):
    return {"id": str(i), "source": "MED", "pmid": str(i), "title": "t", "firstPublicationDate": date, "pubYear": date[:4]}


def test_tokens_are_issued_with_attempt_keys_and_retired(env):
    t1 = m2items.issue_token("auditor", "P01-A", item="P01")
    t2 = m2items.issue_token("auditor", "P01-A", item="P01", attempt=2)
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    assert toks[t1]["key"] != toks[t2]["key"] and toks[t2]["key"].startswith("P01-A.2.")
    assert search.resolve_token(t1)["role"] == "auditor"
    assert m2items.retire_tokens([t1, "f" * 32]) == 1
    with pytest.raises(search.ToolError):
        search.resolve_token(t1)


def test_targets_come_from_real_counts(env):
    real = [{"organisms": ["a"] * k, "data_inputs": ["x"] * (k % 3), "references": ["r"] * (20 if k == 1 else k)}
            for k in (1, 2, 3)]
    t = m2items.draw_targets("doi:10.1/s", real)
    assert t == m2items.draw_targets("doi:10.1/s", real)
    assert 1 <= t["organisms"] <= 3 and t["references"] <= 15 and t["key_numbers"] == 2 and t["methods"] in (2, 3)


def test_data_input_filter(env):
    db, call = env["db"], env["call"]
    db["acc"]["PRJNA100001"] = [med(5, "2015-01-01"), med(6, "2020-01-01")]   # older work mentions it: keep
    db["acc"]["PRJNA100002"] = [med(7, "2021-03-01")]                          # the source itself: drop
    db["acc"]["PRJNA100003"] = [med(8, "2021-05-01")]                          # only later work: drop
    item = {"data_inputs": ["PRJNA100001", "PRJNA100002", "PRJNA100003", "PRJNA100004", "GCA_000001405.15"]}
    errs, st = m2items.data_input_problems(call, item, {"pmid:7"}, "2021-03-01")
    assert st == {"PRJNA100001": "keep", "PRJNA100002": "drop", "PRJNA100003": "drop", "PRJNA100004": "no_match"}
    assert len(errs) == 3 and "GCA_000001405.15 is not a study-level identifier" in errs[-1]


def test_study_types():
    for acc, t in [("PRJNA100001", "bioproject"), ("SRP012345", "sra_study"), ("ERP012345", "sra_study"),
                   ("GSE12345", "geo"), ("PXD012345", "pride"), ("MSV000012345", "massive")]:
        assert m2items.study_type(acc) == t, acc
    for acc in ("GCA_000001405.15", "NC_045512.2", "P12345", "1ABC", "PRJNA1"):
        assert m2items.study_type(acc) is None, acc


def test_reference_checks_use_every_version(env):
    db, call = env["db"], env["call"]
    db["core"]["10"] = med(10, "2021-03-01")                                  # the source's journal version
    db["refs"]["10"] = ["20", "21"]
    db["cites"]["10"] = ["30"]
    for i in (20, 21, 30, 40):
        db["core"][str(i)] = med(i, "2019-01-01")
    src = {"pmid:10", "doi:10.1101/2020.01.01.1"}
    ok = {"references": [{"id": "pmid:20", "title": "a"}, {"id": "pmid:40", "title": "b"}]}
    assert m2items.reference_problems(call, ok, src, True)[0] == []
    errs, info = m2items.reference_problems(call, ok, src, False)
    assert info["shared"] == 1 and "asks for 0" in errs[0]
    bad = {"references": [{"id": "pmid:30", "title": "c"}, {"id": "pmid:10", "title": "d"},
                          {"id": "pmid:20", "title": "a"}, {"id": "pmid:21", "title": "e"}]}
    errs, info = m2items.reference_problems(call, bad, src, True)
    text = " | ".join(errs)
    assert "pmid:30 cites the source" in text and "pmid:10 is a version" in text and "has 2" in text


def test_negative_inputs_drawn_and_unmentioned(env):
    db, call = env["db"], env["call"]
    db["bioproject"] = [f"PRJNA{i}" for i in range(1, 9)]
    db["bp_mentions"] = {"PRJNA3": [med(9, "2019-01-01")], "PRJNA5": [med(9, "2019-01-01")]}
    got = m2items.negative_inputs(call, "doi:10.1/s", "Ulva lactuca", 3)
    assert len(got) == 3 and not {"PRJNA3", "PRJNA5"} & set(got)
    assert got == m2items.negative_inputs(call, "doi:10.1/s", "Ulva lactuca", 3)


def test_feature_report_and_lineage_nulling(env):
    real = [{"claim": "may x", "slots": {"direction_or_number": d}, "lineage": lin, "organisms": ["a"], "methods": ["m", "n"],
             "key_numbers": ["About 50% of 1,200 genes.", "3 of 4"], "data_inputs": ["PRJNA1", "GSE2"], "references": []}
            for d, lin in (("higher", None), (None, None), ("lost", [{"taxid": 1}]), (None, [{"taxid": 1}]))]
    rep = m2items.feature_report({"real": real})["real"]
    assert rep["null_lineage_share"] == 0.5 and rep["direction_null_share"] == 0.5
    assert rep["identifier_types"] == {"PRJNA": 4, "GSE": 4} and rep["number_formats"]["percent"] == 4
    written = {f"s{i}": {"lineage": [{"taxid": 1}]} for i in range(200)}
    changed = m2items.null_lineages(written, 0.5)
    assert 70 < len(changed) < 130 and all(written[s]["lineage"] is None for s in changed)
    assert m2items.null_lineages({"s": {"lineage": None}}, 0.3) == []


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_reference_check_fails_closed(env, monkeypatch):
    """draw-8."""
    def boom(call, work, which, page=1):
        raise search.ToolError("HTTP 503")
    monkeypatch.setattr(search, "epmc_links", boom)
    errs, info = m2items.reference_problems(env["call"], {"references": [{"id": "pmid:20", "title": "a"}]},
                                            {"pmid:10"}, False)
    assert errs and "could not check" in errs[0] and info["shared"] is None


def test_seeded_draws_are_reproducible(env):
    """draw-13."""
    assert m2items.change_slot("s1", has_direction=False, has_lineage=True) == "taxon"
    assert m2items.change_slot("s1", has_direction=False, has_lineage=False) is None
    assert {m2items.change_slot(f"s{i}", True, True) for i in range(40)} == {"taxon", "direction"}
    assert all(m2items.change_slot(f"s{i}", True, False) == "direction" for i in range(10))
    assert [m2items.shared_coin(f"s{i}") for i in range(20)] == [m2items.shared_coin(f"s{i}") for i in range(20)]
    names = m2items.item_names([f"k{i}" for i in range(40)])
    assert sorted(names.values()) == [f"P{i:02d}" for i in range(1, 41)]
    assert names == m2items.item_names([f"k{i}" for i in reversed(range(40))])
    order = m2items.audit_order(["P02", "P01", "P03"])
    assert len(order) == 6 and all(order[i][0] == order[i + 1][0] for i in range(0, 6, 2))
    assert {x for _, x in order} == {"A", "B"} and order == m2items.audit_order(["P01", "P02", "P03"])


def test_overlap_share():
    """draw-13."""
    it = {"claim": "Cress genes may carry microexons spliced between flanking introns.",
          "key_numbers": ["Microexons appear in 3 of 4 tissues."],
          "slots": {"taxon": "Arabidopsis thaliana", "entity": "microexons"}, "organisms": [], "methods": []}
    assert m2items.overlap_share(it, "Flanking introns surround spliced exons.") == round(3 / 7, 3)


def test_feature_report_shows_the_direction_slot_form():
    """draw-3, draw-12."""
    rep = m2items.feature_report({"real": [{"slots": {"direction_or_number": "12 of 14 genomes"}},
                                           {"slots": {"direction_or_number": None}}],
                                  "written": [{"slots": {"direction_or_number": "higher in roots"}}]})
    assert rep["real"]["direction_slot_forms"] == {"null": 1, "direction_word": 0, "number_text_only": 1, "other_text": 0}
    assert rep["written"]["direction_slot_forms"]["direction_word"] == 1 and "slot_entity_words" in rep["real"]


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_geo_series_only():
    """C-2."""
    assert m2items.study_type("GSE12345") == "geo"
    for bad in ("GSM123456", "GPL1234", "GDS1234"):
        assert m2items.study_type(bad) is None, bad
    from conjcheck import m2draw
    assert m2draw.study_level("geo", "GSE1") and not m2draw.study_level("geo", "GSM1")


def test_reference_ids_must_be_checkable(env):
    """C-5."""
    errs, _ = m2items.reference_problems(env["call"], {"references": [{"id": "openalex:W123456789", "title": "a"}]},
                                         {"pmid:10"}, False)
    assert errs and "cannot be checked" in errs[0]


def test_shared_reference_coin_falls_back_when_the_source_cites_nothing_listed(env):
    """C-7."""
    errs, info = m2items.reference_problems(env["call"], {"references": []}, {"pmid:10"}, True)
    assert errs == [] and info == {"shared": 0, "coin_unavailable": True}
    env["db"]["core"]["10"] = med(10, "2021-03-01")
    env["db"]["refs"]["10"] = ["30"]
    errs, info = m2items.reference_problems(env["call"], {"references": []}, {"pmid:10"}, True)
    assert errs and not info["coin_unavailable"]
