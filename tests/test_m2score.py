"""Verification outcomes and scoring (protocol 7-9)."""
import pytest

from conjcheck import m2prompts, m2score

ITEM = {"claim": "Cress may lose gene X.", "slots": {"taxon": "Arabidopsis thaliana", "entity": "gene X",
                                                     "phenomenon": "gene loss", "direction_or_number": "lost"},
        "lineage": [{"taxid": 3702}]}
CLOSE = {"work": "pmid:1", "version": "pmid:1", "rating": "close", "basis": "own_result",
         "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
         "quotes": [{"text": "In cress, gene X is lost in every genome we examined here.", "slots": ["phenomenon", "direction"]},
                    {"text": "Arabidopsis thaliana genomes all lack the gene X locus entirely.", "slots": ["taxon", "entity"]}]}


def receipt(*ratings, label=None):
    rs = list(ratings)
    best = max((r["rating"] for r in rs), key=("unrelated", "related", "close").index, default="unrelated")
    return {"label": label or best, "ratings": rs}


def verify(rec, present="yes", supports="yes", applies="yes", credited="own", script="found", only=None):
    qs = m2prompts.verifier_questions(rec)
    sc = {(q["rating_index"], q["quote_index"]): {"status": script} for q in qs}
    ans = {q["id"]: {"present": present, "supports": supports, "applies_to_result": applies, "credited": credited}
           for q in qs if only is None or q["slot"] in only}
    return m2score.outcomes(qs, sc, ans)


def test_quote_outcomes():
    f = m2score.quote_outcome
    yes = {"present": "yes", "supports": "yes", "applies_to_result": "yes"}
    assert f({"status": "found"}, yes, True) == "verified"
    assert f({"status": "found"}, dict(yes, applies_to_result="no"), True) == "not_supported"
    assert f({"status": "found"}, dict(yes, applies_to_result="na"), False) == "verified"
    assert f({"status": "absent"}, yes, False) == "not_supported"
    assert f({"status": "found_ambiguous"}, yes, False) == "unverified"
    assert f({"status": "absent_from_abstract"}, yes, False) == "unverified"
    assert f({"status": "found"}, None, False) == "unverified"
    assert f({"status": "found"}, dict(yes, present="no"), False) == "not_supported"


def test_verified_rating_drops_unverified_slots_and_credited_basis():
    rec = receipt(CLOSE)
    assert m2score.verified_rating(CLOSE, verify(rec), ITEM) == "close"
    # taxon quote unanswered: taxon and entity (same quote) become not_stated -> unrelated
    outs = verify(rec, only={"phenomenon", "direction"})
    assert m2score.verified_rating(CLOSE, outs, ITEM, "primary") == "unrelated"
    assert m2score.verified_rating(CLOSE, outs, ITEM, "secondary") == "close"     # unverified is not not_supported
    outs = verify(rec, script="absent")
    assert m2score.verified_rating(CLOSE, outs, ITEM, "secondary") == "unrelated"
    assert m2score.verified_rating(CLOSE, verify(rec, credited="credited"), ITEM) == "related"


def test_adjudication_trigger():
    a = receipt(CLOSE)
    b = receipt(dict(CLOSE, rating="related", basis="attributed"))
    assert m2score.needs_adjudication(a, b, verify(a), verify(b))
    assert not m2score.needs_adjudication(a, a, verify(a), verify(a))
    assert m2score.needs_adjudication(a, a, verify(a), verify(a, script="absent"))


def _side(rec, outs, log):
    return {"receipt": rec, "outs": outs, "log": log}


LOG_LISTED = [{"route": "R1", "hits": [{"id": "pmid:1", "ids": ["pmid:1", "doi:10.1/s"]}]},
              {"cmd": "open", "opened": {"ids": ["pmid:1", "doi:10.1/s"]}}]
LOG_UNLISTED = [{"cmd": "open", "unlisted": True, "opened": {"ids": ["pmid:1", "doi:10.1/s"]}}]
KEY = {"kind": "control", "versions": {"ids": ["doi:10.1/s", "ppr:PPR9"]}}


def test_evaluate_primary_and_variants():
    a = receipt(CLOSE)
    ev = m2score.evaluate(ITEM, KEY, _side(a, verify(a), LOG_LISTED), _side(a, verify(a), LOG_LISTED))
    assert ev["primary"] and ev["secondary"] and ev["lenient"] and ev["A"] and ev["B"] and ev["hits_only"]
    assert ev["routes"] == ["R1"] and all(ev["stages"].values())
    # matched only through the log's identifiers for the hit (the receipt cites pmid:1, the key has the DOI)
    ev = m2score.evaluate(ITEM, KEY, _side(a, verify(a), LOG_UNLISTED), _side(a, verify(a), LOG_UNLISTED))
    assert not ev["primary"] and ev["unlisted_only"] and ev["lenient"]
    weak = verify(a, only={"phenomenon", "direction"})
    ev = m2score.evaluate(ITEM, KEY, _side(a, weak, LOG_LISTED), _side(a, weak, LOG_LISTED))
    assert not ev["primary"] and ev["secondary"] and ev["lenient"]


def test_evaluate_uses_adjudicator_when_present():
    a = receipt(CLOSE)
    b = receipt(dict(CLOSE, rating="unrelated"))
    j = receipt(dict(CLOSE, rating="related", basis="attributed"))
    ev = m2score.evaluate(ITEM, KEY, _side(a, verify(a), LOG_LISTED), _side(b, [], LOG_LISTED),
                          _side(j, verify(j), LOG_LISTED))
    assert ev["label"] == "related" and not ev["primary"] and ev["A"] and not ev["B"] and ev["either"]


def test_negative_exemption():
    c = {"work": "pmid:1", "taxon": "same", "direction": "same", "all_verified": True}
    assert m2score.negative_result("close", [c], {"pmid:1": True}) == {"close": True, "exempt": True}
    assert not m2score.negative_result("close", [c], {"pmid:1": False})["exempt"]
    assert not m2score.negative_result("close", [dict(c, taxon="broader_including")], {"pmid:1": True})["exempt"]
    assert not m2score.negative_result("close", [c, dict(c, work="pmid:2")], {"pmid:1": True})["exempt"]
    assert m2score.negative_result("related", [], {}) == {"close": False, "exempt": False}


def test_wilson_and_agreement():
    lo, hi = m2score.wilson(11, 15)
    assert round(lo, 2) == 0.48 and round(hi, 2) == 0.89
    lo, hi = m2score.wilson(1, 10)
    assert round(lo, 2) == 0.02 and round(hi, 2) == 0.40
    ag = m2score.agreement([("close", "close"), ("related", "close"), ("unrelated", "unrelated"), ("related", "related")])
    assert ag["raw"] == 0.75 and ag["pabak"] == 0.625 and ag["table"]["related"]["close"] == 1


def test_site_sentence_is_linted_and_filled():
    ev = [{"primary": i < 11} for i in range(15)]
    strata = ["recent"] * 8 + ["older"] * 7
    neg = [{"close": i == 0, "exempt": i == 9} for i in range(10)]
    s = m2score.site_sentence(ev, strata, neg)
    assert "11 of 15" in s and "0.48–0.89" in s and "recent 8/8, older 3/7" in s and "1 of 9" in s


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_matching_normalises_and_expands_cited_ids():
    """score-1."""
    ids = ["pmid:1", "pmcid:PMC7654321", "doi:10.1016/j.cell.2020.01.001"]
    log = [{"cmd": "open", "route": "open", "opened": {"ids": ids}, "hits": [{"ids": ids}]}]
    for spelled in ("PMID:1", "PMC7654321", "10.1016/J.CELL.2020.01.001"):
        assert "doi:10.1016/j.cell.2020.01.001" in m2score.ids_seen(spelled, [log]), spelled
    tk = m2score.title_key("Gene Loss in Algae.", "Smith J")
    assert tk == m2score.title_key("gene loss in algae", "Smith JA, Doe B") and tk.endswith("|smith")
    exp = lambda w: {"doi:10.1/x", tk} if w == "pmid:9" else set()
    assert {"doi:10.1/x", tk} <= m2score.ids_seen("pmid:9", [], exp)


def test_adjudicator_inherits_verified_tuples():
    """score-2."""
    rc = {"ratings": [{"work": "pmid:1", "version": "pmid:1", "rating": "close", "basis": "own_result",
                       "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
                       "quotes": [{"text": "q one", "slots": ["taxon", "entity", "phenomenon"]}]}]}
    qa = m2prompts.verifier_questions(rc)
    oa = m2score.outcomes(qa, {(0, 1): {"status": "found"}},
                          {q["id"]: {"present": "yes", "supports": "yes", "credited": "own"} for q in qa})
    j = {"ratings": [{"work": "pmid:2", "rating": "unrelated"}] + rc["ratings"]}
    qj = m2prompts.verifier_questions(j)
    new, got = m2score.inherit(qj, [(qa, oa)])
    assert new == [] and len(got) == len(qj)
    outs = m2score.merged_outs(qj, got, [])
    assert {o["rating_index"] for o in outs} == {1} and all(o["outcome"] == "verified" for o in outs)
    with pytest.raises(ValueError):
        m2score.merged_outs(qj, {}, [])


def test_result_quote_and_credit_questions():
    """score-4."""
    r = {"ratings": [{"work": "pmid:1", "rating": "close", "basis": "own_result",
                      "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
                      "quotes": [{"text": "q1", "slots": ["phenomenon"]},
                                 {"text": "q2", "slots": ["taxon", "entity", "phenomenon", "direction"]},
                                 {"text": "q3", "slots": ["taxon"]}]}]}
    qs = m2prompts.verifier_questions(r)
    assert all(q.get("ask_credited") for q in qs if q["slot"] in ("phenomenon", "direction"))
    assert not any(q.get("result_quote") for q in qs if q["quote"] in ("q1", "q2"))
    assert all(q.get("result_quote") == "q2" for q in qs if q["quote"] == "q3")


def test_open_is_not_a_route_and_unmatched_close_is_listed():
    """score-6; protocol 9's matching agent."""
    log = [{"cmd": "open", "route": "open", "unlisted": True, "hits": [{"ids": ["pmid:1"]}]},
           {"cmd": "template", "route": "R1", "hits": [{"ids": ["pmid:1"]}]}]
    assert m2score.routes_with({"pmid:1"}, log) == {"R1"} and m2score.routes_with({"pmid:1"}, log[:1]) == set()
    olog = [{"cmd": "open", "opened": {"ids": ["pmid:5"]}, "hits": [{"ids": ["pmid:5"]}]}]
    rc = {"ratings": [{"work": "pmid:5", "rating": "close"}, {"work": "pmid:6", "rating": "related"}]}
    assert m2score.unmatched_close([rc], {"pmid:1"}, [olog]) == ["pmid:5"]


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_routes_and_stages_use_the_expanded_key():
    """D-11."""
    a = receipt(dict(CLOSE, work="pmid:5", version="pmid:5"))
    log = [{"route": "R1", "cmd": "template", "hits": [{"ids": ["pmid:5"]}]},
           {"cmd": "open", "opened": {"ids": ["pmid:5"]}}]
    key = {"kind": "control", "versions": {"ids": ["doi:10.1016/a"]}}
    table = {"doi:10.1016/a": {"pmid:5"}, "pmid:5": {"doi:10.1016/a"}}
    ev = m2score.evaluate(ITEM, key, _side(a, verify(a), log), _side(a, verify(a), log), expand=lambda x: table.get(x, set()))
    assert ev["primary"] and ev["routes"] == ["R1"] and ev["stages"]["in_hits"] and ev["stages"]["opened"]
    ev = m2score.evaluate(ITEM, key, _side(a, verify(a), log), _side(a, verify(a), log))
    assert not ev["primary"] and ev["routes"] == []


def test_title_keys_in_the_version_set_are_read():
    """D-1."""
    a = receipt(CLOSE)
    tk = m2score.title_key("Gene loss in cress", "Smith J")
    key = {"kind": "control", "versions": {"ids": ["doi:10.9/other"], "title_keys": [tk]}}
    ev = m2score.evaluate(ITEM, key, _side(a, verify(a), LOG_LISTED), _side(a, verify(a), LOG_LISTED),
                          expand=lambda x: {tk} if x == "pmid:1" else set())
    assert ev["primary"]
