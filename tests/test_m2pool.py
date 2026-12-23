"""Source pool for written items (protocol 3.2-3.5): windows, filters, version sets, judging, selection."""
import hashlib
import json
import re
import urllib.parse
from collections import Counter

import pytest

from conjcheck import config, m2draw, m2pool, m2tool, net, search


def rec(i, date, src="PPR", doi=None, title="A title", abstract="An abstract.", types=("Preprint",), cc=None):
    r = {"id": str(i), "source": src, "title": title, "abstractText": abstract, "firstPublicationDate": date,
         "pubTypeList": {"pubType": list(types)}}
    if src == "MED":
        r["pmid"] = str(i)
    if doi:
        r["doi"] = doi
    if cc:
        r["commentCorrectionList"] = {"commentCorrection": cc}
    return r


@pytest.fixture
def env(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(config, "load_env", lambda path=None: {"CONTACT_EMAIL": "someone@example.org",
                                                               "M2_PRIVATE_DIR": str(priv)})
    monkeypatch.setattr(m2tool, "screen_decision",
                        lambda t, b="": "review" if "WITHHOLDME" in (t or "") + (b or "") else "clear")
    db = {"window": [], "core": {}, "crossref": {}, "openalex": {}, "details": {}, "pubs": {}}
    calls = []

    def fake_fetch(url, *, purpose, max_attempts=4, log_path=None, lock_wait=None):
        net.check_allowed(url)
        calls.append(url)
        u = urllib.parse.unquote(url)
        status, body = 200, None
        if "europepmc" in u and "FIRST_PDATE:[" in u:
            body = {"hitCount": len(db["window"]), "nextCursorMark": "*", "resultList": {"result": db["window"]}}
        elif "europepmc" in u:
            m = re.search(r'DOI:"([^"]+)"', u) or re.search(r"EXT_ID:(\w+) AND SRC:(\w+)", u)
            r = db["core"].get(m.group(1).lower() if m else "")
            body = {"hitCount": 1 if r else 0, "resultList": {"result": [r] if r else []}}
        elif "api.crossref.org/works/" in u:
            doi = u.split("/works/", 1)[1].split("?")[0].lower()
            body = {"message": db["crossref"].get(doi, {})}
        elif "api.openalex.org/works/doi:" in u:
            doi = u.split("doi:", 1)[1].split("?")[0].lower()
            if doi in db["openalex"]:
                body = db["openalex"][doi]
            else:
                status, body = 404, {}
        elif "api.biorxiv.org/details/" in u:
            server, doi = re.search(r"details/(\w+)/(.+)$", u).groups()
            body = {"collection": db["details"].get((server, doi.lower()), [])}
        elif "api.biorxiv.org/pubs/" in u:
            server, doi = re.search(r"pubs/(\w+)/(.+)$", u).groups()
            body = {"collection": db["pubs"].get((server, doi.lower()), [])}
        else:
            raise AssertionError(f"unexpected URL {url}")
        raw = json.dumps(body).encode()
        return net.Response(url=url, status=status, headers={}, body=raw, sha256=hashlib.sha256(raw).hexdigest(),
                            attempts=1, error=None if status == 200 else f"HTTP {status}")

    monkeypatch.setattr(search.net, "fetch", fake_fetch)
    m2draw.make_secret()
    return {"db": db, "calls": calls, "priv": priv / "m2"}


def test_windows_are_consecutive_weeks_in_a_seeded_order():
    w = m2pool.windows("recent")
    assert len(w) == 24 and w == m2pool.windows("recent")
    starts = sorted(s for s, _ in w)
    assert starts[0] == "2026-07-01" and all(e > s for s, e in w)
    assert max(e for _, e in w) <= "2026-12-16"
    assert [s for s, _ in w] != starts                       # shuffled
    assert len(m2pool.windows("older")) == (3302 // 7)        # 2016-12-17 .. 2025-12-31


def test_pub_type_matching_is_loose():
    ok = lambda *t: m2pool.pubtype_ok({"pubTypeList": {"pubType": list(t)}})
    assert ok("Preprint") and ok("Journal Article", "Research Support, Non-U.S. Gov't")
    for bad in ("Review", "Systematic Reviews", "Case Reports", "Published Erratum", "news", "Editorial",
                "Comment", "Letter", "Retraction of Publication", "Data-Papers", "correction"):
        assert not ok("Journal Article", bad), bad


def test_record_filter_and_screen_counted_only(env):
    win = ("2026-07-01", "2026-07-07")
    recs = [rec(1, "2026-07-02"), rec(2, "2026-07-02", abstract=""), rec(3, "2026-06-30"),
            rec(4, "2026-07-03", types=("Review",)), rec(5, "2026-07-03", title="WITHHOLDME"),
            rec(6, "2026-07-03", src="AGR"), rec(7, "2026-07-04")]
    keep = m2pool.cheap_survivors(recs, "recent", win)
    assert sorted(r["id"] for r in keep) == ["1", "7"]
    line = [json.loads(x) for x in (env["priv"] / "draw.jsonl").read_text().splitlines()][-1]
    assert line["screen_dropped"] == 1 and line["dropped"] == {"no_abstract": 1, "date_outside_window": 1,
                                                               "pub_type": 1, "source": 1}
    assert "WITHHOLDME" not in (env["priv"] / "draw.jsonl").read_text()
    assert [r["id"] for r in m2pool.cheap_survivors(list(reversed(recs)), "recent", win)] == [r["id"] for r in keep]


def _published_preprint(db, pre="10.1101/2026.07.02.1", pub="10.1016/j.1", posted=("2026-07-02",), cited=3):
    db["core"][pre] = rec("PPR1", posted[0], doi=pre)
    db["core"][pub] = rec(900, "2026-09-01", src="MED", doi=pub, types=("Journal Article",))
    db["core"]["900"] = db["core"][pub]
    db["details"][("biorxiv", pre)] = [{"version": str(i + 1), "date": d} for i, d in enumerate(posted)]
    db["pubs"][("biorxiv", pre)] = [{"preprint_doi": pre, "published_doi": pub}]
    db["crossref"][pub] = {"relation": {"has-preprint": [{"id-type": "doi", "id": pre}]},
                           "published-online": {"date-parts": [[2026, 9, 1]]}}
    db["openalex"][pub] = {"cited_by_count": cited, "publication_date": "2026-09-01",
                           "ids": {"pmid": "https://pubmed.ncbi.nlm.nih.gov/900"}}
    db["openalex"][pre] = db["openalex"][pub]


def test_version_set_links_preprint_and_journal(env):
    _published_preprint(env["db"])
    vs = m2pool.version_set(search.Call(cache_dir=env["priv"] / "c", log_path=env["priv"] / "f.jsonl"), env["db"]["core"]["10.1101/2026.07.02.1"])
    assert {"doi:10.1101/2026.07.02.1", "ppr:PPR1", "doi:10.1016/j.1", "pmid:900"} <= set(vs["ids"])
    kinds = Counter(v["kind"] for v in vs["versions"])
    assert kinds == Counter({"preprint": 1, "journal": 1})
    pre = next(v for v in vs["versions"] if v["kind"] == "preprint")
    assert pre["posted"] == ["2026-07-02"] and pre["first_public"] == "2026-07-02"
    assert vs["cited_by_max"] == 3
    # the journal record finds the preprint too
    vs2 = m2pool.version_set(search.Call(cache_dir=env["priv"] / "c", log_path=env["priv"] / "f.jsonl"), env["db"]["core"]["10.1016/j.1"])
    assert set(vs2["ids"]) == set(vs["ids"])


def test_version_filters(env):
    db = env["db"]
    call = search.Call(cache_dir=env["priv"] / "c", log_path=env["priv"] / "f.jsonl")
    _published_preprint(db, posted=("2026-07-02", "2026-12-17"))
    r = db["core"]["10.1101/2026.07.02.1"]
    assert m2pool.version_problem(m2pool.version_set(call, r), r, "recent") == "version_after_cutoff"
    assert m2pool.version_problem(m2pool.version_set(call, r), r, "older") == "version_after_cutoff"
    _published_preprint(db, pre="10.1101/2026.07.03.2", pub="10.1016/j.2", posted=("2026-06-20",))
    r = db["core"]["10.1016/j.2"]
    assert m2pool.version_problem(m2pool.version_set(call, r), r, "recent") == "version_before_floor"
    _published_preprint(db, pre="10.1101/2020.01.01.3", pub="10.1016/j.3", posted=("2020-01-01",), cited=10)
    r = db["core"]["10.1101/2020.01.01.3"]
    assert m2pool.version_problem(m2pool.version_set(call, r), r, "older") == "cited_10_or_more"
    _published_preprint(db, pre="10.1101/2020.01.01.4", pub="10.1016/j.4", posted=("2020-01-01",), cited=9)
    r = db["core"]["10.1101/2020.01.01.4"]
    assert m2pool.version_problem(m2pool.version_set(call, r), r, "older") is None
    # a preprint with no version API counts as one version dated by Europe PMC
    lone = rec("PPR77", "2026-08-01", doi="10.21203/rs.3.rs-1")
    vs = m2pool.version_set(call, lone)
    assert len(vs["versions"]) == 1 and m2pool.version_problem(vs, lone, "recent") is None


def test_not_first_posting(env):
    db = env["db"]
    call = search.Call(cache_dir=env["priv"] / "c", log_path=env["priv"] / "f.jsonl")
    db["core"]["10.1101/2026.07.01.9"] = rec("PPR9", "2026-07-01", doi="10.1101/2026.07.01.9")
    db["details"][("biorxiv", "10.1101/2026.07.01.9")] = [{"version": "1", "date": "2026-07-01"}]
    repost = rec("PPR10", "2026-07-20", doi="10.21203/rs.3.rs-9",
                 cc=[{"source": "PPR", "id": "PPR9", "type": "Preprint of"}])
    db["core"]["ppr9"] = db["core"]["10.1101/2026.07.01.9"]
    db["core"]["PPR9".lower()] = db["core"]["10.1101/2026.07.01.9"]
    vs = m2pool.version_set(call, repost)
    assert m2pool.version_problem(vs, repost, "recent") == "not_first_posting"


def test_candidates_stop_at_eight_and_store_everything(env):
    db = env["db"]
    win = ("2026-07-01", "2026-07-07")
    db["window"] = [rec(f"PPR{i}", "2026-07-02", doi=f"10.21203/rs.{i}") for i in range(1, 13)]
    call = m2pool.pool_call()
    cands = m2pool.candidates(call, "recent", win)
    assert [c["index"] for c in cands] == list(range(1, 9))
    n = len(env["calls"])
    again = m2pool.candidates(m2pool.pool_call(), "recent", win)       # stored responses only
    assert len(env["calls"]) == n and [c["epmc"] for c in again] == [c["epmc"] for c in cands]
    assert m2pool.load_candidates("recent", win[0]) == again
    assert m2pool.load_candidates("recent", "2026-07-08") is None
    assert "versions" in cands[0] and "10.21203" not in (env["priv"] / "draw.jsonl").read_text()


def _cands(stratum, start, ids_list):
    out = [{"index": i + 1, "epmc": f"PPR:{stratum}{start}{i}", "title": "t", "abstract": "a",
            "versions": {"ids": ids}} for i, ids in enumerate(ids_list)]
    (m2pool.pdir("candidates") / f"{stratum}-{start}.json").write_text(json.dumps(out))
    return out


def _judge(stratum, start, n, yes, sha="p" * 64):
    cands = m2pool.load_candidates(stratum, start)
    assert len(cands) == n
    for slot in (1, 2):
        m2pool.save_judgement(stratum, start, slot, sha,
                              [{"index": i, **{k: i in yes for k in m2pool.E_KEYS}} for i in range(1, n + 1)], cands)


def test_select_walks_windows_with_overlap_and_second_pass(env, monkeypatch):
    monkeypatch.setitem(m2pool.STRATA["recent"], "quota", 4)
    w = [s for s, _ in m2pool.windows("recent")][:3]
    _cands("recent", w[0], [["doi:a"], ["doi:b"], ["doi:c"]])
    _judge("recent", w[0], 3, {1, 3})
    _cands("recent", w[1], [["doi:x"], ["doi:a2", "doi:a"]])           # 2 shares a version with w0's pick
    _judge("recent", w[1], 2, {2})
    chosen, st = m2pool.select("recent", "p" * 64, set())
    assert [c["epmc"] for c in chosen] == [f"PPR:recent{w[0]}0"] and st["stopped_at_unjudged"] == w[2]
    assert st["skipped_overlap"] == 1
    # every other window judged with nothing accepted: the second pass takes w0's next accepted candidate
    for s, _ in m2pool.windows("recent")[2:]:
        _cands("recent", s, [])
    chosen, st = m2pool.select("recent", "p" * 64, {"doi:zzz"})
    assert [c["epmc"] for c in chosen] == [f"PPR:recent{w[0]}0", f"PPR:recent{w[0]}2"] and st["second_pass"]
    assert chosen[1]["pass_no"] == 2
    # taken ids from real references block a candidate
    chosen, _ = m2pool.select("recent", "p" * 64, {"doi:a"})
    assert [c["epmc"] for c in chosen] == [f"PPR:recent{w[0]}2"]


def test_judgements_need_every_candidate_once(env):
    cands = _cands("recent", "2026-07-01", [["doi:a"], ["doi:b"]])
    with pytest.raises(ValueError):
        m2pool.save_judgement("recent", "2026-07-01", 1, "q" * 64, [{"index": 1, **{k: True for k in m2pool.E_KEYS}}], cands)
    _judge("recent", "2026-07-01", 2, {1}, sha="q" * 64)
    with pytest.raises(ValueError):
        _judge("recent", "2026-07-01", 2, {1}, sha="q" * 64)
    lines = [json.loads(x) for x in (env["priv"] / "draw.jsonl").read_text().splitlines()]
    assert lines[-1]["event"] == "judged" and lines[-1]["e5_dropped"] == 1 and lines[-1]["accepted"] == 1


def test_roles_follow_the_quotas(env):
    srcs = [{"epmc": f"PPR:{i}"} for i in range(15)]
    roles = m2pool.assign_roles("recent", srcs)
    assert Counter(roles.values()) == Counter({"control": 8, "negative": 5, "practice": 2})
    assert roles == m2pool.assign_roles("recent", list(reversed(srcs)))
    with pytest.raises(ValueError):
        m2pool.assign_roles("older", srcs)


def test_judge_task_text_has_no_identifiers():
    t = m2pool.judge_task_text([{"index": 1, "title": "T1", "abstract": "A1", "epmc": "PPR:123",
                                 "versions": {"ids": ["doi:10.1/x"]}}])
    assert "Text 1" in t and "PPR" not in t and "10.1/x" not in t and "E5." in t


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_failed_version_lookup_leaves_the_window_unsnapshotted(env, monkeypatch):
    """draw-4."""
    win = ("2026-07-01", "2026-07-07")
    env["db"]["window"] = [rec("PPR1", "2026-07-02", doi="10.21203/rs.1")]
    inner = search.net.fetch

    def flaky(url, **kw):
        if "api.crossref.org" in url:
            return net.Response(url=url, status=503, headers={}, body=b"{}", sha256=hashlib.sha256(b"{}").hexdigest(),
                                attempts=1, error="HTTP 503")
        return inner(url, **kw)
    monkeypatch.setattr(search.net, "fetch", flaky)
    assert m2pool.candidates(m2pool.pool_call(), "recent", win) is None
    assert m2pool.load_candidates("recent", win[0]) is None
    assert json.loads((env["priv"] / "draw.jsonl").read_text().splitlines()[-1])["event"] == "candidates_failed"


def test_judgements_bind_to_the_candidate_list(env):
    """draw-5."""
    _cands("recent", "2026-07-01", [["doi:a"], ["doi:b"]])
    _judge("recent", "2026-07-01", 2, {1, 2})
    other = _cands("recent", "2026-07-01", [["doi:a"], ["doi:b"], ["doi:c"]])
    with pytest.raises(ValueError):
        m2pool.accepted("recent", "2026-07-01", "p" * 64, other)


def test_candidates_file_is_never_overwritten_with_another_list(env):
    """draw-5."""
    win = ("2026-07-01", "2026-07-07")
    env["db"]["window"] = [rec(f"PPR{i}", "2026-07-02", doi=f"10.21203/rs.{i}") for i in range(1, 4)]
    m2pool.candidates(m2pool.pool_call(), "recent", win)
    (m2pool.pdir("candidates") / f"recent-{win[0]}.json").write_text("[]", encoding="utf-8")
    with pytest.raises(ValueError):
        m2pool.candidates(m2pool.pool_call(), "recent", win)


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_version_set_has_a_title_key_per_version(env):
    """D-1."""
    _published_preprint(env["db"])
    env["db"]["core"]["10.1101/2026.07.02.1"].update(title="Gene loss in algae", authorString="Smith J, Doe B.")
    env["db"]["core"]["10.1016/j.1"].update(title="Gene loss in green algae", authorString="Smith J, Doe B.")
    vs = m2pool.version_set(search.Call(cache_dir=env["priv"] / "c", log_path=env["priv"] / "f.jsonl"),
                            env["db"]["core"]["10.1101/2026.07.02.1"])
    assert vs["title_keys"] == sorted({"title:gene loss in algae|smith", "title:gene loss in green algae|smith"})


def test_a_larger_quota_continues_the_same_walk(env, monkeypatch):
    monkeypatch.setitem(m2pool.STRATA["recent"], "quota", 2)
    ws = [s for s, _ in m2pool.windows("recent")]
    for i, s in enumerate(ws[:3]):
        _cands("recent", s, [[f"doi:w{i}"]])
        _judge("recent", s, 1, {1})
    for s in ws[3:]:
        _cands("recent", s, [])
    first, _ = m2pool.select("recent", "p" * 64, set())
    more, _ = m2pool.select("recent", "p" * 64, set(), quota=3)
    assert [c["epmc"] for c in first] == [c["epmc"] for c in more[:2]] and len(first) == 2
    assert more[2]["epmc"] == f"PPR:recent{ws[2]}0" and more[2]["pass_no"] == 1


# ---------------------------------------------------------------- amendment A1: batches and later passes

def test_a_second_batch_continues_the_filtered_order(env):
    db = env["db"]
    win = ("2026-07-01", "2026-07-07")
    db["window"] = [rec(f"PPR{i}", "2026-07-02", doi=f"10.21203/rs.{i}") for i in range(1, 21)]
    with pytest.raises(ValueError):
        m2pool.candidates(m2pool.pool_call(), "recent", win, batch=2)          # batch 1 comes first
    one = m2pool.candidates(m2pool.pool_call(), "recent", win)
    two = m2pool.candidates(m2pool.pool_call(), "recent", win, batch=2)
    three = m2pool.candidates(m2pool.pool_call(), "recent", win, batch=3)
    assert len(one) == 8 and len(two) == 8 and len(three) == 4
    assert [c["index"] for c in two] == list(range(1, 9))
    assert not {c["epmc"] for c in one} & {c["epmc"] for c in two}
    full = m2pool.cheap_survivors(db["window"], "recent", win)                 # every record passes the version filter
    assert [c["epmc"] for c in one + two + three] == [f"{r['source']}:{r['id']}" for r in full]
    assert m2pool.load_candidates("recent", win[0], 2) == two and m2pool.load_candidates("recent", win[0]) == one
    (m2pool.pdir("candidates") / f"recent-{win[0]}.json").write_text(json.dumps(one[:7]), encoding="utf-8")
    with pytest.raises(ValueError):
        m2pool.candidates(m2pool.pool_call(), "recent", win, batch=2)          # batch 1 changed: refused


def test_batches_join_the_walk_and_passes_go_on(env, monkeypatch):
    monkeypatch.setitem(m2pool.STRATA["recent"], "quota", 5)
    ws = [s for s, _ in m2pool.windows("recent")]
    _cands("recent", ws[0], [["doi:a"], ["doi:b"], ["doi:c"]])
    _judge("recent", ws[0], 3, {1, 2, 3})
    for s in ws[1:]:
        _cands("recent", s, [])
    chosen, st = m2pool.select("recent", "p" * 64, set())
    assert [c["pass_no"] for c in chosen] == [1, 2, 3] and st["passes"] == 4 and st["stopped_at_unjudged"] is None
    assert m2pool.n_batches("recent") == 1 and m2pool.mark_extended("recent", found=3, need=5) == 2
    chosen, st = m2pool.select("recent", "p" * 64, set())
    assert st["stopped_at_unjudged"] == ws[0] and len(chosen) == 0                # batch 2 not yet judged
    b2 = [{"index": 1, "epmc": "PPR:x1", "title": "t", "abstract": "a", "versions": {"ids": ["doi:x1"]}},
          {"index": 2, "epmc": "PPR:x2", "title": "t", "abstract": "a", "versions": {"ids": ["doi:x2"]}}]
    (m2pool.pdir("candidates") / f"recent-{ws[0]}-b2.json").write_text(json.dumps(b2))
    for s in ws[1:]:
        (m2pool.pdir("candidates") / f"recent-{s}-b2.json").write_text("[]")
    for slot in (1, 2):
        m2pool.save_judgement("recent", ws[0], slot, "p" * 64,
                              [{"index": i, **{k: i == 2 for k in m2pool.E_KEYS}} for i in (1, 2)], b2, batch=2)
    assert m2pool.judgement_file("recent", ws[0], 1, "p" * 64, 2).name.startswith(f"recent-{ws[0]}-b2-j1-")
    chosen, st = m2pool.select("recent", "p" * 64, set())
    assert [c["epmc"] for c in chosen] == [f"PPR:recent{ws[0]}{i}" for i in range(3)] + ["PPR:x2"]
    assert st["batches"] == 2
    lines = [json.loads(x) for x in (env["priv"] / "draw.jsonl").read_text().splitlines()]
    assert [x for x in lines if x["event"] == "extended"][0]["batches"] == 2
    assert lines[-1]["event"] == "judged" and lines[-1]["batch"] == 2 and lines[-1]["accepted"] == 1
