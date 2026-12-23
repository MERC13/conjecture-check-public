"""The M2 search tool: IDs, the date rule, logging, de-duplication, budget guard, quote checks, XML."""
import hashlib
import json
import re
import time

import pytest

from conjcheck import config, net, search


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(search, "CACHE", tmp_path / "cache")
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    monkeypatch.setattr(config, "load_env", lambda path=None: {"CONTACT_EMAIL": "someone@example.org"})
    routes = []          # (regex, body or callable)
    seen_urls = []

    def fake_fetch(url, *, purpose, max_attempts=4, **kw):
        net.check_allowed(url)                       # every URL the tool builds must be allowlisted
        seen_urls.append(url)
        for rx, body in routes:
            if re.search(rx, url):
                b = body(url) if callable(body) else body
                status, raw, headers = (b if isinstance(b, tuple) else (200, b, {}))
                raw = raw if isinstance(raw, bytes) else json.dumps(raw).encode()
                return net.Response(url=url, status=status, headers=headers, body=raw,
                                    sha256=hashlib.sha256(raw).hexdigest(), attempts=1)
        raise AssertionError(f"unexpected URL {url}")

    monkeypatch.setattr(search.net, "fetch", fake_fetch)
    return routes, seen_urls


def epmc_page(*recs, total=None):
    return {"hitCount": total if total is not None else len(recs), "resultList": {"result": list(recs)}}


REC_OLD = {"id": "111", "source": "MED", "pmid": "111", "doi": "10.1/OLD", "title": "Old &lt;i&gt;finding&lt;/i&gt;",
           "firstPublicationDate": "2019-05-01", "pubYear": "2019", "authorString": "A B.", "journalTitle": "J"}
REC_NEW = {"id": "222", "source": "MED", "pmid": "222", "title": "After launch", "firstPublicationDate": "2026-12-18",
           "pubYear": "2026"}
REC_UNDATED = {"id": "PPR9", "source": "PPR", "title": "No date", "pubYear": "2026"}


def test_norm_id_forms():
    assert search.norm_id("https://doi.org/10.1038/SREP18087") == "doi:10.1038/srep18087"
    assert search.norm_id("10.1038/srep18087") == "doi:10.1038/srep18087"
    assert search.norm_id("PMC4674806") == "pmcid:PMC4674806"
    assert search.norm_id("pmc:4674806") == "pmcid:PMC4674806"
    assert search.norm_id("26657562") == "pmid:26657562"
    assert search.norm_id("PPR1359021") == "ppr:PPR1359021"
    assert search.norm_id("W2193955393") == "openalex:W2193955393"
    with pytest.raises(search.ToolError):
        search.norm_id("https://api.anthropic.com/v1/conjectures/1")


def test_date_rule():
    H = search.Hit
    assert search.date_status(H(ids=["x"], first_public="2026-12-16")) is None
    assert search.date_status(H(ids=["x"], first_public="2026-12-17")) == "after_cutoff"
    assert search.date_status(H(ids=["x"], year=2019)) is None
    assert search.date_status(H(ids=["x"], year=2026)) == "undated"     # a bare 2026 might be after launch
    assert search.date_status(H(ids=["x"])) == "undated"


def call(tmp):
    return search.Call(cache_dir=tmp / "cache", log_path=tmp / "fetch.jsonl")


def test_search_drops_late_and_undated(env, tmp_path):
    routes, urls = env
    routes.append((r"europepmc/webservices/rest/search", epmc_page(REC_OLD, REC_NEW, REC_UNDATED, total=3)))
    hits, total = search.epmc_search(call(tmp_path), "foo bar", 50)
    assert total == 3 and "FIRST_PDATE%3A%5B1800-01-01%20TO%202026-12-16%5D" in urls[0]
    assert [search.date_status(h) for h in hits] == [None, "after_cutoff", "undated"]
    assert hits[0].title == "Old finding" and hits[0].ids[0] == "doi:10.1/old"


def test_every_fetch_needs_a_log_path(env):
    routes, urls = env
    routes.append((r"europepmc", epmc_page(REC_OLD)))
    with pytest.raises(search.ToolError):
        search.epmc_search(search.Call(), "q", 5)
    assert urls == []


def test_open_text_of_a_work(env, tmp_path):
    routes, _ = env
    routes.append((r"europepmc/webservices/rest/search", epmc_page(dict(REC_OLD, abstractText="Some <b>text</b>."))))
    h, text, where = search.abstract_text(call(tmp_path), "pmid:111")
    assert h.first_public == "2019-05-01" and "text" in text and where


def test_xml_entities_refused():
    bomb = b'<!DOCTYPE a [<!ENTITY x "y"><!ENTITY z "&x;&x;">]><a>&z;</a>'
    with pytest.raises(search.ToolError):
        search._safe_xml(bomb)
    with pytest.raises(search.ToolError):
        search._safe_xml(b'<a><!ENTITY x "y"></a>')
    assert search._xml_text(search._safe_xml(b'<!DOCTYPE article SYSTEM "x.dtd"><article><p>ok</p></article>')) == "ok"


def test_openalex_budget_guard(env, tmp_path):
    routes, urls = env
    hdr = {"x-ratelimit-remaining-usd": "0.019", "x-ratelimit-reset": "3600"}
    routes.append((r"api\.openalex\.org/works\?", (200, {"meta": {"count": 0}, "results": []}, hdr)))
    search.openalex_search(call(tmp_path), "x", 10)
    ok, why = search.openalex_budget_ok()
    assert not ok and "0.0190" in why
    assert len([u for u in urls if "openalex" in u]) == 1
    b = json.loads((config.STATE / "m2" / "openalex-budget.json").read_text())
    b["reset_at"] = time.time() - 1
    (config.STATE / "m2" / "openalex-budget.json").write_text(json.dumps(b))
    assert search.openalex_budget_ok()[0]


def test_main_needs_a_token(capsys):
    assert search.main(["--audit", "P01-A", "epmc", "q"]) == 2
    assert search.main([]) == 2


def test_citations_resolve_cutoff_year_dates(env, tmp_path):
    routes, _ = env
    routes.append((r"rest/search\?query=EXT_ID%3A111", epmc_page(REC_OLD)))
    routes.append((r"MED/111/citations", {"hitCount": 2, "citationList": {"citation": [
        {"id": "300", "source": "MED", "title": "Early 2026", "pubYear": "2026"},
        {"id": "301", "source": "MED", "title": "Late 2026", "pubYear": "2026"}]}}))
    routes.append((r"rest/search\?query=%28EXT_ID%3A300", epmc_page(
        {"id": "300", "source": "MED", "pmid": "300", "firstPublicationDate": "2026-03-01", "pubYear": "2026"},
        {"id": "301", "source": "MED", "pmid": "301", "firstPublicationDate": "2026-12-20", "pubYear": "2026"})))
    hits, total = search.epmc_links(call(tmp_path), "pmid:111", "citations")
    by = {h.title: search.date_status(h) for h in hits}
    assert by == {"Early 2026": None, "Late 2026": "after_cutoff"}


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_non_json_body_is_not_served_from_the_url_cache(tmp_path, monkeypatch):
    """C-11."""
    import hashlib as _h
    calls = []

    def fake(url, **kw):
        calls.append(url)
        body = b"<html>error</html>" if len(calls) == 1 else b'{"ok": 1}'
        return net.Response(url=url, status=200, headers={}, body=body, sha256=_h.sha256(body).hexdigest(), attempts=1)
    monkeypatch.setattr(search.net, "fetch", fake)
    c = search.Call(cache_dir=tmp_path / "c", url_cache=True, log_path=tmp_path / "f.jsonl")
    with pytest.raises(search.ToolError):
        c.json("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=x")
    c2 = search.Call(cache_dir=tmp_path / "c", url_cache=True, log_path=tmp_path / "f.jsonl")
    assert c2.json("https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=x") == {"ok": 1}
    assert len(calls) == 2


# ---------------------------------------------------------------- smoke test 2026-12-21

FT_REC = {"id": "42", "source": "MED", "pmid": "42", "pmcid": "PMC4242", "inEPMC": "Y", "title": "Repeats in oranges",
          "firstPublicationDate": "2014-08-22", "pubYear": "2014"}
JATS = (b'<pmc-articleset><article><front><article-meta><abstract><p>Short abstract here.</p></abstract>'
        b'</article-meta></front><body><sec><title>Results</title><p>Dinucleotide repeats were the most '
        b'frequent class.</p></sec></body></article></pmc-articleset>')


@pytest.mark.parametrize("epmc_status,ncbi,expect", [
    (500, (200, JATS, {}), "ok"),                                        # Europe PMC failing: PMC copy used
    (500, (200, b"<pmc-articleset><article><front/></article></pmc-articleset>", {}), "error"),  # no body text
    (404, (200, JATS, {}), "error"),                                     # not a service failure: no fallback
])
def test_fulltext_falls_back_to_pmc_only_when_europe_pmc_fails(env, tmp_path, epmc_status, ncbi, expect):
    routes, seen = env
    routes.append((r"/search\?", {"hitCount": 1, "resultList": {"result": [FT_REC]}}))
    routes.append((r"PMC4242/fullTextXML", (epmc_status, b"<html>error</html>", {})))
    routes.append((r"efetch\.fcgi\?.*db=pmc", ncbi))
    call = search.Call(cache_dir=tmp_path / "c", log_path=tmp_path / "f.jsonl")
    if expect == "ok":
        h, paras = search.fulltext(call, "pmid:42")
        assert [p["section"] for p in paras] == ["Abstract", "Results"]
        assert "Dinucleotide repeats" in paras[1]["text"]
        assert any("db=pmc" in u and "id=4242" in u for u in seen)
    else:
        with pytest.raises(search.ToolError):
            search.fulltext(call, "pmid:42")
        assert any("db=pmc" in u for u in seen) == (epmc_status == 500)
