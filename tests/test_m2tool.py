"""Token mode of the M2 tool: roles, order, caps, screening, date rule, withdrawal, logs, receipts."""
import hashlib
import json
import re

import pytest

from conjcheck import config, m2, m2tool, net, search

T_AUD = "a" * 32
T_VER = "b" * 32
T_JUDGE = "c" * 32
T_AUD2 = "d" * 32
T_WRITER = "e" * 32
T_ADJ = "9" * 32


def rec(i, title, date="2019-05-01", src="MED", pmcid=None, abstract="An abstract sentence about things.", doi=None):
    r = {"id": str(i), "source": src, "pmid": str(i) if src == "MED" else None, "title": title,
         "firstPublicationDate": date, "pubYear": date[:4], "authorString": "A B.", "journalTitle": "J",
         "abstractText": abstract}
    if doi:
        r["doi"] = doi
    if pmcid:
        r["pmcid"], r["inEPMC"] = pmcid, "Y"
    return r


ITEM = {"claim": "Some cress plants may carry an exon one nucleotide long.",
        "slots": {"taxon": "Arabidopsis thaliana", "entity": "single-nucleotide exon", "phenomenon": "exon splicing",
                  "direction_or_number": None, "secondary": []},
        "lineage": None, "organisms": [], "methods": [], "key_numbers": ["One exon of one nucleotide."],
        "data_inputs": [], "references": [{"id": "pmid:500", "title": "A reference"}], "nonce": "f" * 32}


@pytest.fixture
def env(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    monkeypatch.setattr(config, "load_env", lambda path=None: {"CONTACT_EMAIL": "someone@example.org",
                                                               "M2_PRIVATE_DIR": str(priv)})
    (priv / "m2").mkdir(parents=True)
    (priv / "m2" / "tokens.json").write_text(json.dumps({
        T_AUD: {"role": "auditor", "audit": "P01-A", "item": "P01"},
        T_AUD2: {"role": "auditor", "audit": "P02-A", "item": "P02"},
        T_VER: {"role": "verifier", "audit": "P01-V", "item": "P01"},
        T_JUDGE: {"role": "judge", "audit": "J1", "item": None},
        T_WRITER: {"role": "writer", "audit": "W1", "item": "C01"},
        T_ADJ: {"role": "adjudicator", "audit": "P01-J", "item": "P01", "reads": ["P01-A"]},
    }))
    items = tmp_path / "data" / "m2" / "items"
    items.mkdir(parents=True)
    (items / "P01.json").write_text(json.dumps(ITEM))
    (items / "P02.json").write_text(json.dumps(dict(ITEM, nonce="0" * 32)))
    monkeypatch.setattr(m2tool, "screen_decision",
                        lambda t, b="": "review" if "WITHHOLDME" in (t or "") + (b or "") else "clear")
    db = {"search": [rec(101, "Micro-exons in plants"), rec(102, "WITHHOLDME title"),
                     rec(103, "Late work", date="2026-12-18"), rec(104, "Contact someone@example.org here")],
          "core": {"500": rec(500, "A reference", pmcid="PMC500",
                              abstract="Here we report a constitutive single-nucleotide exon in Arabidopsis thaliana genes."),
                   "101": rec(101, "Micro-exons in plants", abstract="Plants carry micro-exons spliced between introns."),
                   "102": rec(102, "WITHHOLDME title"),
                   "106": rec(106, "Clean title", abstract="WITHHOLDME abstract."),
                   "PPR107": rec("PPR107", "Preprint", src="PPR", doi="10.1101/2026.01.01.000001"),
                   "PPR108": rec("PPR108", "Preprint ok", src="PPR", doi="10.1101/2025.01.01.000002",
                              abstract="Plants carry micro-exons spliced between introns in many genes.")},
          "fulltext": b"<article><front><abstract><p>Abstract para.</p></abstract></front><body>"
                      b"<sec><title>Results</title><p>We found that APC11 carries a constitutive single-nucleotide exon "
                      b"in Arabidopsis.</p><p>WITHHOLDME paragraph.</p></sec>"
                      b"<sec><title>Materials and methods</title><p>Seeds of Arabidopsis thaliana were grown on soil "
                      b"for three weeks.</p></sec></body></article>",
          "biorxiv": {"10.1101/2026.01.01.000001": [{"version": "1", "date": "2026-01-01"}, {"version": "2", "date": "2026-12-18"}],
                      "10.1101/2025.01.01.000002": [{"version": "1", "date": "2025-01-01"}]}}
    calls = []

    def fake_fetch(url, *, purpose, max_attempts=4, log_path=None, lock_wait=None):
        net.check_allowed(url)
        calls.append({"url": url, "purpose": purpose, "log_path": log_path})
        if db.get("raise_timeout"):
            raise TimeoutError("lock")
        body, status = None, 200
        if "fullTextXML" in url:
            body = db["fulltext"]
        elif "api.biorxiv.org/details" in url:
            doi = re.search(r"details/\w+/(.+)$", url).group(1)
            body = {"collection": db["biorxiv"].get(doi, [])}
        elif "europepmc/webservices/rest/search" in url and "resultType=core" in url:
            m = re.search(r"EXT_ID%3A(\w+)", url) or re.search(r"DOI%3A%22([^%]+(?:%2F[^%]+)*)%22", url)
            key = m.group(1) if m else ""
            r = db["core"].get(key)
            if r is None and "DOI" in url:
                doi = re.search(r"DOI%3A%22(.+?)%22", url).group(1).replace("%2F", "/")
                r = next((x for x in db["core"].values() if (x.get("doi") or "").lower() == doi.lower()), None)
            body = {"hitCount": 1 if r else 0, "resultList": {"result": [r] if r else []}}
        elif "europepmc/webservices/rest/search" in url:
            body = {"hitCount": len(db["search"]), "resultList": {"result": db["search"]}}
        elif re.search(r"rest/MED/\d+/(citations|references)", url):
            body = {"hitCount": 1, "citationList": {"citation": [{"id": "101", "source": "MED", "title": "Micro-exons in plants", "pubYear": "2019"}]},
                    "referenceList": {"reference": [{"id": "101", "source": "MED", "title": "Micro-exons in plants", "pubYear": "2019"}]}}
        elif "esearch.fcgi" in url:
            body = {"esearchresult": {"count": "0", "idlist": []}}
        elif "api.openalex.org/works" in url:
            body = {"meta": {"count": 0}, "results": []}
        elif "api.semanticscholar.org" in url:
            status, body = 429, b""
        else:
            raise AssertionError(f"unexpected URL {url}")
        raw = body if isinstance(body, bytes) else json.dumps(body).encode()
        return net.Response(url=url, status=status, headers={}, body=raw, sha256=hashlib.sha256(raw).hexdigest(),
                            attempts=1, error=None if status == 200 else f"HTTP {status}")

    monkeypatch.setattr(search.net, "fetch", fake_fetch)
    return {"db": db, "calls": calls, "priv": priv / "m2", "data": tmp_path / "data" / "m2"}


def run(tok, *argv):
    rc, lines = m2tool.run(tok, list(argv))
    return rc, "\n".join(lines)


def log_of(env, audit="P01-A", private=False):
    f = (env["priv"] if private else env["data"]) / "queries" / f"{audit}.jsonl"
    return [json.loads(x) for x in f.read_text().splitlines()] if f.exists() else []


def finish_plan(tok):
    rc, out = run(tok, "recognise", "no")
    assert rc == 0 or "already recorded" in out
    for route, tids in (("R1", ["T1", "T2", "T7"]), ("R2", ["T1", "T2"]), ("R3", ["T1"]), ("R4", ["T1"])):
        for t in tids:
            run(tok, "template", route, t)
    assert run(tok, "ref", "1")[0] == 0


# ---------------------------------------------------------------- roles and tokens

def test_bad_and_unknown_tokens(env):
    assert run("zz", "whoami")[1].startswith("error: not a token")
    assert run("0" * 32, "whoami")[1].startswith("error: unknown token")


def test_role_command_sets(env):
    assert run(T_AUD, "whoami")[0] == 0
    rc, out = run(T_VER, "epmc", "x")
    assert rc == 1 and "not available to your role" in out
    rc, out = run(T_JUDGE, "open", "pmid:101")
    assert rc == 1 and "not available" in out
    assert "not available" in run(T_AUD, "item-submit")[1]


def test_verifier_item_view_is_reduced(env):
    out = run(T_VER, "item")[1]
    assert "claim:" in out and "references:" not in out and "methods:" not in out


# ---------------------------------------------------------------- order, templates, caps

def test_recognition_first_and_not_counted(env):
    rc, out = run(T_AUD, "template", "R1", "T1")
    assert rc == 1 and "recognition" in out
    (line,) = log_of(env)
    assert line["refused"] is True
    assert m2tool.counts(log_of(env))["search"] == 0


def test_recognise_once_and_pointer_limit(env):
    assert run(T_AUD, "recognise", "maybe")[0] == 1
    assert "at most 30 words" in run(T_AUD, "recognise", "yes", *["w"] * 31)[1]
    assert run(T_AUD, "recognise", "yes", "a", "lab", "group")[0] == 0
    assert "already recorded" in run(T_AUD, "recognise", "no")[1]


def test_template_queries_and_duplicates(env):
    run(T_AUD, "recognise", "no")
    run(T_AUD, "synonyms", "entity", "micro-exon", "microexon")
    rc, out = run(T_AUD, "template", "R1", "T1")
    assert rc == 0
    assert 'query: TITLE_ABS:("Arabidopsis thaliana") AND TITLE_ABS:("single-nucleotide exon" OR "micro-exon" OR microexon)' in out
    assert "already run" in run(T_AUD, "template", "R1", "T1")[1]
    assert "not a template of R2" in run(T_AUD, "template", "R2", "T7")[1]
    assert "null lineage" in run(T_AUD, "template", "R1", "T3")[1]
    out = run(T_AUD, "template", "R2", "T1")[1]
    assert '"Arabidopsis thaliana"[tiab]' in out


def test_synonyms_frozen_after_first_search(env):
    run(T_AUD, "recognise", "no")
    assert run(T_AUD, "synonyms", "taxon", "a", "b", "c", "d")[0] == 1      # at most 3
    assert run(T_AUD, "synonyms", "taxon", "thale cress")[0] == 0
    run(T_AUD, "template", "R1", "T1")
    assert "frozen" in run(T_AUD, "synonyms", "taxon", "x")[1]


def test_free_form_only_after_plan_and_not_after_chaining(env):
    run(T_AUD, "recognise", "no")
    assert "planned steps first" in run(T_AUD, "epmc", "micro exon")[1]
    assert "comes after" in run(T_AUD, "citations", "pmid:500")[1]
    finish_plan(T_AUD)
    assert run(T_AUD, "epmc", "micro exon")[0] == 0
    assert run(T_AUD, "references", "pmid:500")[0] == 0          # backward chaining keeps free-form open
    assert run(T_AUD, "epmc", "still allowed")[0] == 0
    assert run(T_AUD, "citations", "pmid:500")[0] == 0
    assert "after forward citation chaining" in run(T_AUD, "epmc", "again")[1]


def test_caps(env, monkeypatch):
    monkeypatch.setitem(m2tool.CAPS, "auditor", {"search": 2, "lookup": 15, "open": 1, "r7": 10, "quote": 5})
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    run(T_AUD, "template", "R1", "T2")
    assert "cap reached: search" in run(T_AUD, "template", "R1", "T7")[1]
    assert run(T_AUD, "open", "pmid:101")[0] == 0
    assert "cap reached: open" in run(T_AUD, "open", "pmid:500")[1]


def test_plan_lists_steps(env):
    out = run(T_AUD, "plan")[1]
    assert "R1 T1: to do" in out and "R1 T3: not applicable (null lineage)" in out and "R5 ref 1: to do" in out


# ---------------------------------------------------------------- lists: date rule and screen

def test_lists_drop_late_and_withhold_screened(env):
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "template", "R1", "T1")
    assert "WITHHOLDME" not in out and "Late work" not in out
    assert "dropped_by_date_rule=1 withheld_by_screen=1" in out
    assert "Micro-exons in plants" in out
    line = log_of(env)[-1]
    assert {"reason": "withheld_screen"} in line["dropped"]
    assert "WITHHOLDME" not in json.dumps(line) and "pmid:102" not in json.dumps(line)   # counts only
    st = json.loads((env["data"] / "state" / "P01-A.json").read_text())
    assert "pmid:102" in st["withheld"]                                                # the tool still refuses it


def test_withheld_work_cannot_be_opened(env):
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    assert "withheld" in run(T_AUD, "open", "pmid:102")[1]


def test_open_withholds_screened_abstract(env):
    finish_plan(T_AUD)
    rc, out = run(T_AUD, "open", "pmid:106")
    assert "[withheld by screen]" in out and "WITHHOLDME" not in out and "pmid:106" not in out
    assert "pmid:106" not in json.dumps(log_of(env)) and log_of(env)[-1]["withheld"] is True
    out = run(T_AUD, "quote-check", "pmid:106", "WITHHOLDME abstract")[1]
    assert "withheld" in out
    assert "withheld" in run(T_AUD, "references", "pmid:106")[1]


def test_skip_work_logs_no_identifier(env):
    run(T_AUD, "recognise", "no")
    assert run(T_AUD, "skip-work", "pmid:101")[0] == 0
    assert "pmid:101" not in json.dumps(log_of(env)[-1])
    assert "withheld" in run(T_AUD, "open", "pmid:101")[1]


def test_fulltext_withholds_paragraphs(env):
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "fulltext", "pmid:500", "--grep", "single")
    assert rc == 0 and "constitutive single-nucleotide exon" in out
    rc, out = run(T_AUD, "fulltext", "pmid:500", "--grep", "paragraph")
    assert "WITHHOLDME" not in out and "0 of" in out
    assert "1 withheld by screen" in run(T_AUD, "fulltext", "pmid:500")[1]


def test_preprint_version_rule(env):
    run(T_AUD, "recognise", "no")
    assert "a version of this preprint was posted on or after" in run(T_AUD, "open", "ppr:PPR107")[1]
    out = run(T_AUD, "open", "ppr:PPR108")[1]
    assert "preprint version 1" in out


def test_quote_check_sections(env):
    run(T_AUD, "recognise", "no")
    q = run(T_AUD, "quote-check", "pmid:500", "APC11 carries a constitutive single-nucleotide exon in Arabidopsis")[1]
    assert '"status": "found"' in q and "fulltext:" in q
    q = run(T_AUD, "quote-check", "pmid:500", "Seeds of Arabidopsis thaliana were grown on soil")[1]
    assert "Materials and methods" in q


# ---------------------------------------------------------------- withdrawal, isolation, logs

def test_concern_withdraws_item_for_every_token(env):
    assert run(T_AUD, "concern")[0] == 0
    sha = hashlib.sha256((env["data"] / "items" / "P01.json").read_bytes()).hexdigest()
    assert (env["priv"] / "flags" / sha).exists()
    assert "item_withdrawn" in run(T_AUD, "item")[1]
    assert "item_withdrawn" in run(T_VER, "open", "pmid:101")[1]
    assert run(T_AUD2, "item")[0] == 0                   # other items unaffected


def test_private_roles_log_privately(env):
    (env["priv"] / "tasks").mkdir()
    (env["priv"] / "tasks" / f"{T_JUDGE}.json").write_text(json.dumps({"text": "judge this"}))
    assert "judge this" in run(T_JUDGE, "task")[1]
    assert Path_exists_none(env["data"] / "queries" / "J1.jsonl")


def Path_exists_none(p):
    return not p.exists()


def test_fetch_log_and_purpose(env):
    run(T_AUD, "recognise", "no")
    run(T_AUD, "open", "pmid:101")
    c = env["calls"][-1]
    assert c["purpose"] == "m2:auditor:P01-A"
    assert str(c["log_path"]).replace("\\", "/").endswith("data/m2/logs/fetch-audit.jsonl")


def test_url_cache_serves_repeats(env):
    run(T_AUD, "recognise", "no")
    run(T_AUD, "open", "pmid:101")
    n = len(env["calls"])
    run(T_AUD, "open", "pmid:101")
    assert len(env["calls"]) == n
    assert log_of(env)[-1]["requests"][0]["cache"] is True


def test_busy_on_lock_timeout(env):
    run(T_AUD, "recognise", "no")
    env["db"]["raise_timeout"] = True
    rc, out = run(T_AUD, "open", "pmid:101")
    assert rc == 1 and out.splitlines()[-1].startswith("busy:")
    assert log_of(env)[-1]["busy"] is True


def test_email_scrubbed_from_output_and_log(env, capsys):
    run(T_AUD, "recognise", "no")
    m2tool.main(["--token", T_AUD, "template", "R1", "T1"])
    out = capsys.readouterr().out
    assert "someone@example.org" not in out and "[redacted" in out
    assert "someone@example.org" not in (env["data"] / "queries" / "P01-A.jsonl").read_text()


def test_internal_error_is_logged_not_shown(env, capsys, monkeypatch):
    monkeypatch.setattr(m2tool, "run", lambda t, a: 1 / 0)
    assert m2tool.main(["--token", T_AUD, "whoami"]) == 1
    out = capsys.readouterr().out
    assert "ZeroDivisionError" in out and "Traceback" not in out
    assert "Traceback" in (config.STATE / "m2" / "tool-errors.log").read_text()


def test_search_main_dispatches_token(env, capsys):
    assert search.main(["--token", T_AUD, "whoami"]) == 0
    assert "role: auditor" in capsys.readouterr().out


# ---------------------------------------------------------------- receipts

def good_receipt():
    return {"label": "close", "stopped_by": "rule", "would_change_label": ["public_dataset"],
            "ratings": [
                {"work": "pmid:500", "version": "pmid:500", "rating": "close", "basis": "own_result",
                 "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
                 "quotes": [{"text": "Here we report a constitutive single-nucleotide exon in Arabidopsis thaliana genes.",
                             "slots": ["taxon", "entity", "phenomenon"]}]},
                {"work": "pmid:101", "rating": "unrelated"}]}


def five_free_searches(tok, chain=True):
    for q in ("a", "b", "c", "d", "e"):
        run(tok, "epmc", q)
    if chain:                                   # R7 on the work rated close (pmid:500), both ways
        assert run(tok, "references", "pmid:500")[0] == 0
        assert run(tok, "citations", "pmid:500")[0] == 0


def write_receipt(r, tok=T_AUD):
    d = m2tool.search.work_dir(tok)
    d.mkdir(parents=True, exist_ok=True)
    (d / "receipt.json").write_text(json.dumps(r))


def test_receipt_check_passes_and_submits(env):
    finish_plan(T_AUD)
    run(T_AUD, "open", "pmid:101")
    five_free_searches(T_AUD)
    write_receipt(good_receipt())
    rc, out = run(T_AUD, "receipt-check")
    assert rc == 0 and "passes every check" in out, out
    rc, out = run(T_AUD, "receipt-submit")
    assert rc == 0 and "submitted" in out
    final = json.loads((env["data"] / "receipts" / "P01-A.json").read_text())
    assert final["route_status"]["R4"]["status"] == "rate_limited"
    assert final["route_status"]["R1"]["status"] == "ok"
    assert final["effort"]["opens"] == 1 and final["effort"]["lookups"] == 1 and final["effort"]["works_opened"] == 2 and final["sentence"] == m2.FIXED_SENTENCE
    assert final["recognition"]["recognised"] is False
    assert run(T_AUD, "whoami")[0] == 0
    assert "already submitted" in run(T_AUD, "epmc", "x")[1]


def test_receipt_errors(env):
    finish_plan(T_AUD)
    run(T_AUD, "open", "pmid:101")
    five_free_searches(T_AUD)
    r = good_receipt()
    r["ratings"] = r["ratings"][:1]                                  # opened 101 not rated
    r["label"] = "related"                                           # wrong label
    r["ratings"][0]["quotes"][0]["text"] = "This sentence is not in the abstract at all, no."
    r["would_change_label"] = ["something else"]
    write_receipt(r)
    out = run(T_AUD, "receipt-check")[1]
    assert "pmid:101" in out and "not rated" in out
    assert "label must be close" in out
    assert "quote-check" in out and "absent" in out
    assert "would_change_label" in out


def test_receipt_stop_rule(env):
    finish_plan(T_AUD)
    run(T_AUD, "open", "pmid:101")
    for q in ("a", "b", "c"):
        run(T_AUD, "epmc", q)
    write_receipt(good_receipt())
    out = run(T_AUD, "receipt-check")[1]
    assert "last 5 counted free-form searches" in out and "open again" in out
    assert run(T_AUD, "epmc", "more")[0] == 0                   # free-form reopened


def test_receipt_rating_must_match_table(env):
    finish_plan(T_AUD)
    run(T_AUD, "open", "pmid:101")
    five_free_searches(T_AUD)
    r = good_receipt()
    r["ratings"][0]["basis"] = "attributed"                          # close pattern but cited: related
    write_receipt(r)
    assert "give related, not close" in run(T_AUD, "receipt-check")[1]


def test_receipt_methods_quote_refused(env):
    finish_plan(T_AUD)
    run(T_AUD, "open", "pmid:101")
    five_free_searches(T_AUD)
    r = good_receipt()
    r["ratings"][0]["quotes"].append({"text": "Seeds of Arabidopsis thaliana were grown on soil for three weeks.",
                                      "slots": ["taxon"]})
    write_receipt(r)
    assert "methods, materials or supplementary" in run(T_AUD, "receipt-check")[1]


def test_open_before_recognition_refused(env):
    assert "recognition" in run(T_AUD, "open", "pmid:101")[1]
    assert env["calls"] == []


def test_adjudicator_receipt(env):
    finish_plan(T_AUD)                                   # A opens pmid:500 (ref 1)
    run(T_AUD, "open", "pmid:101")
    five_free_searches(T_AUD)
    write_receipt(good_receipt())
    assert run(T_AUD, "receipt-submit")[0] == 0
    out = run(T_ADJ, "receipts")[1]
    assert "== auditor 1" in out and "P01-A" not in out and '"label": "close"' in out
    assert "recognition" not in out
    r = {"label": "close", "stopped_by": "adjudication", "would_change_label": [], "ratings": [good_receipt()["ratings"][0]]}
    write_receipt(r, T_ADJ)
    out = run(T_ADJ, "receipt-check")[1]
    assert "was not opened in this audit" in out                  # it must open what it rates
    run(T_ADJ, "open", "pmid:500")
    rc, out = run(T_ADJ, "receipt-check")
    assert rc == 0 and "passes every check" in out, out           # no plan, stop rule or R7 for adjudicators
    run(T_ADJ, "open", "pmid:101")
    assert "pmid:101" in run(T_ADJ, "receipt-check")[1]          # its own open must be rated
    r["stopped_by"] = "rule"
    write_receipt(r, T_ADJ)
    assert "stopped_by must be adjudication" in run(T_ADJ, "receipt-check")[1]


def test_failed_template_may_be_rerun_twice(env):
    run(T_AUD, "recognise", "no")
    for _ in range(3):
        rc, out = run(T_AUD, "template", "R4", "T1")              # S2 answers 429 in the fake
        assert rc == 1 and "HTTP 429" in out
    assert "failed 3 times" in run(T_AUD, "template", "R4", "T1")[1]
    assert m2tool.counts(log_of(env))["search"] == 3              # failed calls still count toward caps
    assert m2tool.step_done({"route": "R4", "template": "T1"}, log_of(env))


def test_busy_calls_count_toward_nothing(env):
    run(T_AUD, "recognise", "no")
    env["db"]["raise_timeout"] = True
    run(T_AUD, "template", "R1", "T1")
    run(T_AUD, "open", "pmid:101")
    log = log_of(env)
    assert m2tool.counts(log) == {"search": 0, "lookup": 0, "open": 0, "r7": 0, "quote": 0}
    assert not m2tool.step_done({"route": "R1", "template": "T1"}, log)
    env["db"]["raise_timeout"] = False
    assert run(T_AUD, "template", "R1", "T1")[0] == 0               # a busy step is simply run again


def test_open_counts_once_per_work(env):
    finish_plan(T_AUD)                                             # ref 1 opens pmid:500
    assert m2tool.counts(log_of(env))["open"] == 0
    run(T_AUD, "open", "pmid:500")                                 # already opened by R5: free
    run(T_AUD, "fulltext", "pmid:500", "--grep", "exon")
    assert m2tool.counts(log_of(env))["open"] == 0
    run(T_AUD, "open", "pmid:101")
    run(T_AUD, "fulltext", "pmid:101")
    run(T_AUD, "open", "pmid:101")
    assert m2tool.counts(log_of(env))["open"] == 1


def test_text_files_carry_special_text(env):
    run(T_AUD, "recognise", "no")
    d = m2tool.search.work_dir(T_AUD)
    assert "write the text to quote.txt" in run(T_AUD, "quote-check", "pmid:500")[1]
    (d / "quote.txt").write_text("APC11 carries a constitutive single-nucleotide exon in Arabidopsis", encoding="utf-8")
    assert '"status": "found"' in run(T_AUD, "quote-check", "pmid:500")[1]
    (d / "grep.txt").write_text("single.nucleotide|APC11 > x", encoding="utf-8")
    assert "1 of" in run(T_AUD, "fulltext", "pmid:500", "--grep")[1]
    (d / "note.txt").write_text("a note; with < odd > characters & more", encoding="utf-8")
    assert run(T_AUD, "note", "add")[0] == 0
    assert "odd" in run(T_AUD, "note", "show")[1]


def test_attempt_key_separates_reruns(env):
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    t3 = "7" * 32
    toks[t3] = {"role": "auditor", "audit": "P01-A", "item": "P01", "attempt": 2, "key": "k" + "0" * 15}
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    run(T_AUD, "recognise", "no")
    rc, out = run(t3, "recognise", "yes", "a pointer")
    assert rc == 0 and out.startswith("[P01-A q1]")                 # the agent sees the audit id only
    assert (env["data"] / "queries" / ("k" + "0" * 15 + ".jsonl")).exists()
    assert len(log_of(env)) == 1                                     # attempt 1's log untouched


def test_recognition_pointer_never_in_log_or_receipt(env):
    run(T_AUD, "recognise", "yes", "a remembered pointer text")
    line = log_of(env)[-1]
    assert "remembered" not in json.dumps(line) and line["recognised"] is True and len(line["pointer_sha256"]) == 64


def test_lineage_command(env, monkeypatch):
    from conjcheck import m2draw
    monkeypatch.setattr(m2draw, "taxon_id", lambda name, call=None: 3702 if name == "Arabidopsis thaliana" else None)
    monkeypatch.setattr(m2draw, "fetch_lineage", lambda call, tid: [
        {"taxid": 3701, "name": "Arabidopsis", "rank": "genus"}, {"taxid": 3702, "name": "Arabidopsis thaliana", "rank": "species"}])
    rc, out = run(T_AUD, "lineage", "Arabidopsis thaliana")
    assert rc == 0 and "Arabidopsis (genus)" in out
    assert log_of(env)[-1]["lineage_taxids"] == [3701, 3702]
    assert "no single exact" in run(T_AUD, "lineage", "Nothing here")[1]
    assert m2tool.counts(log_of(env)) == {"search": 0, "lookup": 0, "open": 0, "r7": 0, "quote": 0}


def test_checker_gate(env, monkeypatch):
    monkeypatch.setattr(m2tool, "draft_lineage", lambda item, call: None)
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    tc = "6" * 32
    toks[tc] = {"role": "checker", "audit": "K1", "item": "W1", "source": "pmid:500"}
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    (env["priv"] / "written").mkdir()
    (env["priv"] / "written" / "W1.json").write_text(json.dumps(ITEM))
    d = m2tool.search.work_dir(tc)
    d.mkdir(parents=True, exist_ok=True)
    gate = {"verdict": "close", "work": "pmid:500", "version": "pmid:500", "basis": "own_result",
            "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
            "quotes": [{"text": "Here we report a constitutive single-nucleotide exon in Arabidopsis thaliana genes.",
                        "slots": ["taxon", "entity", "phenomenon"]}]}
    (d / "gate.json").write_text(json.dumps(gate))
    assert "open the source first" in run(tc, "gate-check")[1]
    run(tc, "open", "pmid:500")
    rc, out = run(tc, "gate-check")
    assert rc == 0 and "passes every check" in out, out
    gate["slots"]["phenomenon"] = "different"
    (d / "gate.json").write_text(json.dumps(gate))
    assert "give related, not close" in run(tc, "gate-check")[1]
    (d / "gate.json").write_text(json.dumps({"verdict": "not_close", "work": "pmid:500",
                                              "reason": "The source reports the exon in another gene family."}))
    rc, out = run(tc, "gate-submit")
    assert rc == 0 and (env["priv"] / "gates" / "K1.json").exists()


def test_checker_gate_takes_a_common_name_when_the_taxon_has_a_lineage(env, monkeypatch):
    """Amendment A3: a draft has no lineage yet, so the gate looks it up. Without it, a source that says
    "human" could never support an item that says Homo sapiens."""
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    tc = "6" * 32
    toks[tc] = {"role": "checker", "audit": "K1", "item": "W1", "source": "pmid:500"}
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    (env["priv"] / "written").mkdir()
    (env["priv"] / "written" / "W1.json").write_text(json.dumps(
        dict(ITEM, lineage=None, slots=dict(ITEM["slots"], taxon="Homo sapiens"))))
    d = m2tool.search.work_dir(tc)
    d.mkdir(parents=True, exist_ok=True)
    (d / "gate.json").write_text(json.dumps(
        {"verdict": "close", "work": "pmid:500", "version": "pmid:500", "basis": "own_result",
         "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
         "quotes": [{"text": "Here we report a constitutive single-nucleotide exon in Arabidopsis thaliana genes.",
                     "slots": ["taxon", "entity", "phenomenon"]}]}))
    run(tc, "open", "pmid:500")
    monkeypatch.setattr(m2tool, "draft_lineage", lambda item, call: None)
    assert "the item has no lineage" in run(tc, "gate-check")[1]
    monkeypatch.setattr(m2tool, "draft_lineage", lambda item, call: [{"taxid": 9606, "name": "Homo sapiens",
                                                                      "rank": "species"}])
    rc, out = run(tc, "gate-check")
    assert rc == 0 and "passes every check" in out, out


def test_checker_synonyms_only_for_the_taxon_and_only_before_reading(env, monkeypatch):
    """Amendment A4: for a taxon with no lineage a checker gets the auditors' synonym rule."""
    monkeypatch.setattr(m2tool, "draft_lineage", lambda item, call: None)
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    tc, tl = "6" * 32, "7" * 32
    for t, k in ((tc, "K1"), (tl, "K2")):
        toks[t] = {"role": "checker", "audit": k, "item": "W1", "source": "pmid:500"}
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    (env["priv"] / "written").mkdir()
    (env["priv"] / "written" / "W1.json").write_text(json.dumps(
        dict(ITEM, lineage=None, slots=dict(ITEM["slots"], taxon="roadside plant communities"))))
    gate = {"verdict": "close", "work": "pmid:500", "version": "pmid:500", "basis": "own_result",
            "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
            "quotes": [{"text": "Here we report a constitutive single-nucleotide exon in Arabidopsis thaliana genes.",
                        "slots": ["taxon", "entity", "phenomenon"]}]}
    for t in (tc, tl):
        d = m2tool.search.work_dir(t)
        d.mkdir(parents=True, exist_ok=True)
        (d / "gate.json").write_text(json.dumps(gate))
    rc, out = run(tc, "synonyms", "entity", "microexon")
    assert rc == 1 and "taxon only" in out
    assert run(tc, "synonyms", "taxon", "a", "b", "c", "d")[0] == 1
    assert run(tc, "synonyms", "taxon", "Arabidopsis thaliana")[0] == 0
    run(tc, "open", "pmid:500")
    assert "frozen" in run(tc, "synonyms", "taxon", "thale cress")[1]
    rc, out = run(tc, "gate-check")
    assert rc == 0 and "passes every check" in out, out
    run(tl, "open", "pmid:500")                                   # read first: too late to add a name
    assert "frozen" in run(tl, "synonyms", "taxon", "Arabidopsis thaliana")[1]
    assert "the item has no lineage" in run(tl, "gate-check")[1]


def test_r7_has_its_own_cap_and_pages(env):
    finish_plan(T_AUD)
    opens = m2tool.counts(log_of(env))["open"]
    assert run(T_AUD, "references", "pmid:500", "--page", "2")[0] == 0
    c = m2tool.counts(log_of(env))
    assert c["r7"] == 1 and c["open"] == opens
    assert log_of(env)[-1]["page"] == 2
    assert "--page takes" in run(T_AUD, "references", "pmid:500", "--page", "x")[1]


def test_unlisted_opens_are_flagged(env):
    run(T_AUD, "recognise", "no")
    run(T_AUD, "open", "ppr:PPR108")                              # never listed
    assert log_of(env)[-1].get("unlisted") is True
    run(T_AUD, "template", "R1", "T1")                            # lists pmid:101
    run(T_AUD, "open", "pmid:101")
    assert not log_of(env)[-1].get("unlisted")
    run(T_AUD, "ref", "1")                                        # the item's own reference
    assert not log_of(env)[-1].get("unlisted")
    assert "ppr:PPR108" not in m2tool.listed_ids(log_of(env))


def test_r3_for_auditors_only(env):
    assert "for auditors only" in run(T_ADJ, "template", "R3", "T1")[1]


def test_writer_item_check_uses_task_and_texts_read(env):
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    toks[T_WRITER]["source"] = "pmid:500"
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    (env["priv"] / "tasks").mkdir()
    (env["priv"] / "tasks" / f"{T_WRITER}.json").write_text(json.dumps(
        {"role": "writer", "text": "Source: pmid:500", "targets": {"organisms": 1, "methods": 2, "key_numbers": 2}}))
    work = env["data"] / "work" / T_WRITER
    work.mkdir(parents=True)
    draft = {"claim": "Cress genes may carry an exon a single nucleotide long, spliced between two introns.",
             "slots": {"taxon": "Arabidopsis thaliana", "entity": "single-nucleotide exon", "phenomenon": "exon splicing",
                       "direction_or_number": None, "secondary": []},
             "lineage": None, "organisms": ["Arabidopsis thaliana"], "methods": ["RNA-seq alignment", "splice junction calls"],
             "key_numbers": ["One exon of one nucleotide in about 27,000 genes.", "Spliced in 3 of 4 tissues."],
             "data_inputs": [], "references": []}
    (work / "item.json").write_text(json.dumps(draft))
    rc, out = run(T_WRITER, "item-check")
    assert rc == 0 and "ok: the item passes" in out, out
    # a 7-word run copied from the source's abstract is caught, though the writer never opened it
    draft["claim"] = "Cress may carry a constitutive single-nucleotide exon in Arabidopsis thaliana genes."
    (work / "item.json").write_text(json.dumps(draft))
    rc, out = run(T_WRITER, "item-check")
    assert "7 or more consecutive words" in out
    # the task's targets apply
    draft["claim"] = "Cress genes may carry an exon a single nucleotide long, spliced between two introns."
    draft["methods"] = ["RNA-seq alignment", "splice junction calls", "manual curation"]
    (work / "item.json").write_text(json.dumps(draft))
    rc, out = run(T_WRITER, "item-check")
    assert "methods: exactly 2 (the drawn count)" in out
    # a restyled draft keeps its taxon and direction, and copies no example (amendment A7)
    draft["methods"] = ["RNA-seq alignment", "splice junction calls"]
    draft["references"] = []
    (work / "item.json").write_text(json.dumps(draft))
    f = env["priv"] / "tasks" / f"{T_WRITER}.json"
    task = dict(json.loads(f.read_text()), keep={"taxon": "arabidopsis thaliana", "direction": False}, style_texts=["short"])
    f.write_text(json.dumps(task))
    assert "ok: the item passes" in run(T_WRITER, "item-check")[1]
    f.write_text(json.dumps(dict(task, keep={"taxon": "Zea mays", "direction": True}, style_texts=[draft["claim"]])))
    out = run(T_WRITER, "item-check")[1]
    assert "keep it exactly" in out and "keep a comparison word" in out and "7 or more consecutive words" in out


def test_a_long_task_comes_in_pages_and_loses_nothing(env):
    """Amendment A6."""
    (env["priv"] / "tasks").mkdir(exist_ok=True)
    f = env["priv"] / "tasks" / f"{T_JUDGE}.json"
    f.write_text(json.dumps({"text": "short"}))
    assert run(T_JUDGE, "task")[1].strip().endswith("short") and m2tool.unread_task_pages(T_JUDGE) == 0
    text = "Intro.\n" + "".join(f"--- P{i:02d} ---\nclaim: {'x' * 2500}\n" for i in range(1, 41)) + "y" * 45000 + "\nend"
    f.write_text(json.dumps({"text": text}))
    pages = m2tool.task_pages(text)
    assert "".join(pages) == text and max(map(len, pages)) <= m2tool.TASK_PAGE_CHARS and pages[1].startswith("--- P")
    assert m2tool.unread_task_pages(T_JUDGE) == len(pages) - 1
    for i in range(2, len(pages) + 1):
        assert run(T_JUDGE, "task", str(i))[0] == 0
    assert m2tool.unread_task_pages(T_JUDGE) == 0
    for bad in ("0", str(len(pages) + 1), "P01", "--help"):
        assert run(T_JUDGE, "task", bad)[0] == 1


def test_item_check_asks_once_for_a_full_text_that_cannot_be_fetched(env, monkeypatch):
    """Amendment A5."""
    toks = json.loads((env["priv"] / "tokens.json").read_text())
    toks[T_WRITER]["source"] = "pmid:500"
    (env["priv"] / "tokens.json").write_text(json.dumps(toks))
    work = env["data"] / "work" / T_WRITER
    work.mkdir(parents=True)
    (work / "item.json").write_text("{}")
    asked, up = [], [False]

    def ft(call, w):
        asked.append(w)
        if not up[0]:
            raise search.ToolError("no open-access full text (HTTP 500)")
        return None, [{"label": "body#p1", "section": "body", "text": "Leaves were grown in soil."}]
    monkeypatch.setattr(search, "fulltext", ft)
    run(T_WRITER, "item-check")
    run(T_WRITER, "item-check")
    assert asked == ["pmid:500"]
    st = m2tool.read_state(m2tool.load_ctx(T_WRITER))
    assert "pmid:500" in st["fulltext_missing"]
    up[0] = True                                    # one that can be fetched is still compared
    st["fulltext_missing"] = []
    m2tool.write_state(m2tool.load_ctx(T_WRITER), st)
    run(T_WRITER, "item-check")
    run(T_WRITER, "item-check")
    assert len(asked) == 3


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def _qtext(env, audit="P01-A"):
    return (env["data"] / "queries" / f"{audit}.jsonl").read_text()


def test_withheld_open_keeps_no_identifier_or_url(env):
    """tool-1."""
    run(T_AUD, "recognise", "no")
    assert "[withheld by screen]" in run(T_AUD, "open", "pmid:106")[1]
    text = _qtext(env)
    assert "pmid:106" not in text and "EXT_ID%3A106" not in text and '"url"' not in text
    line = log_of(env)[-1]
    assert line["withheld"] and line["work"] is None and line["requests"] and "url" not in line["requests"][0]


def test_quote_check_on_withheld_work_names_nothing(env):
    """tool-2."""
    run(T_AUD, "recognise", "no")
    run(T_AUD, "open", "pmid:106")
    run(T_AUD, "quote-check", "pmid:106", "some words of the abstract here")
    line = log_of(env)[-1]
    assert line["cmd"] == "quote-check" and line.get("work") is None and not line.get("unlisted") and line["withheld"]
    assert "pmid:106" not in _qtext(env)


def test_section_headings_are_screened(env):
    """tool-3."""
    env["db"]["fulltext"] = (b"<article><front><abstract><p>Abstract para.</p></abstract></front><body>"
                             b"<sec><title>WITHHOLDME heading</title><p>A clear paragraph about exons.</p></sec>"
                             b"<sec><title>Results</title><p>Another clear paragraph.</p></sec></body></article>")
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "fulltext", "pmid:500")
    assert "WITHHOLDME" not in out and "[withheld by screen]" in out and "Results" in out
    rc, out = run(T_AUD, "fulltext", "pmid:500", "--grep", "clear")
    assert "WITHHOLDME" not in out and "1 of 3 paragraphs match" in out


def test_chaining_screens_the_chained_work(env):
    """tool-4."""
    finish_plan(T_AUD)
    rc, out = run(T_AUD, "citations", "pmid:106")
    assert "[withheld by screen]" in out and "Micro-exons" not in out
    line = log_of(env)[-1]
    assert line["cmd"] == "citations" and line.get("work") is None and line["withheld"]
    assert "withheld" in run(T_AUD, "references", "pmid:106")[1]


def test_moved_or_replaced_item_withdraws_its_tokens(env):
    """tool-5."""
    from conjcheck import m2items
    tok = m2items.issue_token("auditor", "P01-B", item="P01")
    assert run(tok, "item")[0] == 0
    items = env["data"] / "items"
    (items / "P01.json").rename(env["priv"] / "P01.json")
    assert "withdrawn" in run(tok, "item")[1]
    (items / "P01.json").write_text(json.dumps(dict(ITEM, nonce="1" * 32)))          # a replacement
    assert "withdrawn" in run(tok, "item")[1]


def test_preprint_check_fails_closed_when_biorxiv_is_down(env, monkeypatch):
    """tool-6."""
    inner = search.net.fetch

    def flaky(url, **kw):
        if "api.biorxiv.org" in url:
            return net.Response(url=url, status=503, headers={}, body=b"", sha256=hashlib.sha256(b"").hexdigest(),
                                attempts=1, error="HTTP 503")
        return inner(url, **kw)
    monkeypatch.setattr(search.net, "fetch", flaky)
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "open", "ppr:PPR108")
    assert rc == 1 and "version check unavailable" in out and "micro-exons" not in out


def test_resolve_dates_skips_hits_without_a_lookup_form(tmp_path):
    """tool-7."""
    hits = [search.Hit(ids=["?"], title="t", year=2026), search.Hit(ids=["epmc:AGR:1"], title="u", year=2026)]
    search.resolve_dates(search.Call(cache_dir=tmp_path, log_path=tmp_path / "f.jsonl"), hits)
    assert all(h.first_public is None for h in hits)


def test_every_engine_resolves_year_only_hits(env, monkeypatch):
    """tool-8."""
    seen = []
    monkeypatch.setattr(search, "resolve_dates", lambda call, hits: seen.append(len(hits)))
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    assert seen


def test_fulltext_without_open_text_counts_one_open(env):
    """tool-9."""
    run(T_AUD, "recognise", "no")
    for argv in (("fulltext", "pmid:101"), ("fulltext", "pmid:101", "--grep", "x"), ("open", "pmid:101")):
        run(T_AUD, *argv)
    assert m2tool.counts(log_of(env))["open"] == 1


def test_withheld_reference_completes_its_step_without_naming_it(env):
    """tool-10."""
    env["db"]["core"]["500"] = rec(500, "A reference", pmcid="PMC500", abstract="WITHHOLDME abstract.")
    run(T_AUD, "recognise", "no")
    assert "[withheld by screen]" in run(T_AUD, "ref", "1")[1]
    line = log_of(env)[-1]
    assert line["cmd"] == "ref" and "ref" not in line and line.get("work") is None
    assert "R5 ref 1: done" in run(T_AUD, "plan")[1]
    assert "withheld; the step is done" in run(T_AUD, "ref", "1")[1]


def test_busy_citations_call_does_not_close_free_form(env):
    """tool-11."""
    finish_plan(T_AUD)
    env["db"]["raise_timeout"] = True
    assert "busy" in run(T_AUD, "citations", "pmid:101")[1]
    env["db"]["raise_timeout"] = False
    assert "no free-form" not in run(T_AUD, "epmc", "micro exon")[1]


def test_inapplicable_template_is_refused_and_freezes_nothing(env):
    """tool-12."""
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "template", "R1", "T3")
    assert rc == 1 and "refused: template not applicable" in out
    assert m2tool.counts(log_of(env))["search"] == 0
    assert run(T_AUD, "synonyms", "entity", "microexon")[0] == 0


def test_timeout_after_a_request_is_a_failed_attempt(env, monkeypatch):
    """tool-13."""
    inner = search.net.fetch

    def late_timeout(url, **kw):
        if "fullTextXML" in url:
            raise TimeoutError("lock")
        return inner(url, **kw)
    monkeypatch.setattr(search.net, "fetch", late_timeout)
    run(T_AUD, "recognise", "no")
    run(T_AUD, "fulltext", "pmid:500")
    line = log_of(env)[-1]
    assert not line.get("busy") and "time budget" in line["error"] and line["requests"]


def test_planned_accession_runs_once(env):
    """tool-14."""
    (env["data"] / "items" / "P01.json").write_text(json.dumps(dict(ITEM, data_inputs=["PRJNA100001"])))
    run(T_AUD, "recognise", "no")
    assert run(T_AUD, "accession", "PRJNA100001")[0] == 0
    assert "already run" in run(T_AUD, "accession", "PRJNA100001")[1]


def test_skip_work_redacts_earlier_lines(env):
    """rcpt-2 (tool side): skip-work is recorded as a count only."""
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    run(T_AUD, "open", "pmid:101")
    rc, out = run(T_AUD, "skip-work", "pmid:101")
    assert rc == 0 and "pmid:101" not in out
    assert "pmid:101" not in _qtext(env)
    assert "withheld" in run(T_AUD, "open", "pmid:101")[1]


def test_writer_can_look_up_lineages():
    """draw-7."""
    assert "lineage" in m2tool.COMMANDS["writer"]


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_work_withheld_later_is_redacted_from_earlier_lists(env):
    """B-1."""
    env["db"]["search"].append(rec(106, "Clean title"))
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    assert '"pmid:106"' in _qtext(env)
    assert "[withheld by screen]" in run(T_AUD, "open", "pmid:106")[1]
    assert '"pmid:106"' not in _qtext(env)


def test_cache_only_call_that_times_out_is_busy(env, monkeypatch):
    """B-2."""
    run(T_AUD, "recognise", "no")
    run(T_AUD, "open", "pmid:500")                     # caches the core record run-wide
    inner = search.net.fetch

    def late_timeout(url, **kw):
        if "fullTextXML" in url:
            raise TimeoutError("lock")
        return inner(url, **kw)
    monkeypatch.setattr(search.net, "fetch", late_timeout)
    run(T_AUD2, "recognise", "no")
    run(T_AUD2, "fulltext", "pmid:500")
    line = log_of(env, "P02-A")[-1]
    assert line.get("busy") and all(q.get("cache") for q in line["requests"])
    assert m2tool.counts(log_of(env, "P02-A"))["open"] == 0


def test_alias_of_a_withheld_work_is_withheld_too(env):
    """B-3."""
    env["db"]["core"]["106"] = dict(env["db"]["core"]["106"], doi="10.5555/abc.def")
    run(T_AUD, "recognise", "no")
    run(T_AUD, "skip-work", "pmid:106")
    rc, out = run(T_AUD, "open", "doi:10.5555/abc.def")
    assert "withheld" in out
    st = json.loads(next((env["data"] / "state").glob("*.json")).read_text())
    assert "doi:10.5555/abc.def" in st["withheld"]


def test_fulltext_without_open_text_records_the_counted_open(env):
    """B-5."""
    run(T_AUD, "recognise", "no")
    run(T_AUD, "fulltext", "pmid:101")
    line = log_of(env)[-1]
    assert line["error"] and line["opened"]["ids"] == ["pmid:101"] and line["unlisted"] and line["new_open"]


def test_unanswered_version_check_is_refused_and_not_counted(env, monkeypatch):
    """B-6."""
    inner = search.net.fetch

    def down(url, **kw):
        if "api.biorxiv.org" in url:
            return net.Response(url=url, status=503, headers={}, body=b"", sha256=hashlib.sha256(b"").hexdigest(),
                                attempts=1, error="HTTP 503")
        return inner(url, **kw)
    monkeypatch.setattr(search.net, "fetch", down)
    run(T_AUD, "recognise", "no")
    for _ in range(3):
        assert "refused: preprint version check unavailable" in run(T_AUD, "open", "ppr:PPR108")[1]
    assert m2tool.counts(log_of(env))["open"] == 0


def test_reference_withheld_before_its_step(env):
    """B-7: the review's tool-10 scenario."""
    env["db"]["core"]["500"] = rec(500, "A reference", pmcid="PMC500", abstract="WITHHOLDME abstract.")
    run(T_AUD, "recognise", "no")
    assert "[withheld by screen]" in run(T_AUD, "open", "pmid:500")[1]
    rc, out = run(T_AUD, "ref", "1")
    assert "[withheld by screen]" in out
    line = log_of(env)[-1]
    assert line["cmd"] == "ref" and "ref" not in line and line.get("work") is None
    assert "R5 ref 1: done" in run(T_AUD, "plan")[1]


def test_busy_template_freezes_nothing(env):
    """B-11."""
    run(T_AUD, "recognise", "no")
    env["db"]["raise_timeout"] = True
    assert "busy" in run(T_AUD, "template", "R1", "T1")[1]
    env["db"]["raise_timeout"] = False
    assert run(T_AUD, "synonyms", "entity", "microexon")[0] == 0


def test_r3_skipped_for_budget_counts_nothing(env):
    """B-12."""
    import time
    f = config.STATE / "m2" / "openalex-budget.json"
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"remaining_usd": 0.0, "reset_at": time.time() + 3600}))
    run(T_AUD, "recognise", "no")
    assert "skipped" in run(T_AUD, "template", "R3", "T1")[1]
    assert m2tool.counts(log_of(env))["search"] == 0
    assert run(T_AUD, "synonyms", "entity", "microexon")[0] == 0


def test_skip_work_logs_the_redacted_count(env):
    """B-15."""
    run(T_AUD, "recognise", "no")
    run(T_AUD, "template", "R1", "T1")
    run(T_AUD, "skip-work", "pmid:101")
    assert log_of(env)[-1]["redacted"] == 1


def test_synonyms_are_linted(env):
    """A-17."""
    run(T_AUD, "recognise", "no")
    rc, out = run(T_AUD, "synonyms", "phenomenon", "already known splicing")
    assert rc == 1 and "wording not allowed" in out


def test_writer_t3_uses_the_draft_lineage(env, monkeypatch):
    """draw-7 (C-3)."""
    from conjcheck import m2draw, m2prompts
    lin = [{"taxid": 3700, "name": "Brassicaceae", "rank": "family"},
           {"taxid": 3701, "name": "Arabidopsis", "rank": "genus"},
           {"taxid": 3702, "name": "Arabidopsis thaliana", "rank": "species"}]
    monkeypatch.setattr(m2draw, "taxon_id", lambda name, call=None: 3702 if name == "Arabidopsis thaliana" else None)
    monkeypatch.setattr(m2draw, "fetch_lineage", lambda call, tid: lin)
    m2prompts.write_task(T_WRITER, "writer", m2prompts.writer_task_text("pmid:500", {"methods": 2}, None, False))
    run(T_WRITER, "task")
    w = env["data"] / "work" / T_WRITER
    w.mkdir(parents=True, exist_ok=True)
    (w / "item.json").write_text(json.dumps(dict(ITEM, lineage=None)))
    rc, out = run(T_WRITER, "template", "R1", "T3")
    assert rc == 0, out
    q = out.splitlines()[1]
    assert "Arabidopsis" in q and "thaliana" not in q
