"""M2 draws: secret and seeded draws, real-item building, lineage, reference resolution, needles."""
import hashlib
import json
import random

import pytest


def env_log():
    import tempfile, pathlib
    return pathlib.Path(tempfile.mkdtemp()) / 'fetch.jsonl'

from conjcheck import config, m2, m2draw, net, search


@pytest.fixture
def env(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "DERIVED", tmp_path / "derived")
    monkeypatch.setattr(config, "load_env", lambda path=None: {"M2_PRIVATE_DIR": str(priv)})
    (tmp_path / "derived" / "layer2").mkdir(parents=True)
    (tmp_path / "derived" / "entries").mkdir(parents=True)
    (tmp_path / "derived" / "taxa.json").write_text(json.dumps({"names": {
        "Cladophora": {"status": "resolved", "taxid": 34125}, "sesame": {"status": "resolved_via_other_name"}}}))
    return tmp_path


def ok(**kw):
    return {"script_check": "pass", "agent_verdict": "supported", **kw}


def layer2(n, **over):
    d = {"number": n, "claim": {"ours": "The entry proposes that some green algae may lose a gene.",
                                "slots": {"taxon": {"value": "Cladophora"}, "entity": {"value": "gene X"},
                                          "phenomenon": {"value": "gene loss"}, "direction_or_number": {"value": "lost"}}},
         "organisms": [ok(name="Cladophora", role="focal"), ok(name="Ulva", role="comparison"),
                       {"name": "Bad", "role": "focal", "script_check": "fail", "agent_verdict": "supported"}],
         "methods": [ok(name="BLAST search"), ok(name="phylogeny"), ok(name="a method from a 2019 paper")],
         "key_numbers": [ok(ours="Gene X absent in 12 of 12 genomes.", role="supporting"),
                         ok(ours="Absent in 30 of 31 algae, 0.9677 of them.", role="headline"),
                         ok(ours="The study found 5 copies.", role="supporting")],
         "entry_verdict": {"claim_faithful": True}}
    d.update(over)
    return d


def write_entry(root, n, l2=None, acc=()):
    (root / "derived" / "layer2" / f"{n:04d}.json").write_text(json.dumps(l2 or layer2(n)))
    (root / "derived" / "entries" / f"{n:04d}.json").write_text(json.dumps({"accessions": list(acc)}))


def test_secret_and_rng(env):
    h = m2draw.make_secret()
    sec = (env / "private" / "m2" / "secret.txt").read_text()
    assert len(sec) == 64 and h == hashlib.sha256(sec.encode()).hexdigest()
    assert m2draw.make_secret() == h                       # created once
    assert m2draw.rng("roles").random() == random.Random(sec + "|roles").random()
    assert m2draw.rng("roles").random() != m2draw.rng("slots").random()


def test_draw_log_and_needles(env):
    m2draw.draw_log("window", start="2026-07-01", n=3)
    (line,) = (env / "private" / "m2" / "draw.jsonl").read_text().splitlines()
    assert json.loads(line)["event"] == "window"
    m2draw.add_needles([("doi", "10.1/x"), ("pmid", "12345678"), ("doi", "10.1/x")])
    assert len(json.loads((env / "private" / "m2" / "needles.json").read_text())) == 2


def test_real_order_is_one_permutation(monkeypatch):
    el = list(range(1, 139))
    order = m2draw.real_order(el)
    assert sorted(order) == el and order == m2draw.real_order(list(reversed(el)))
    # the draw is the first 15 of the full permutation (protocol fix: sample(k) is not its prefix)
    assert order == random.Random(m2draw.REAL_SEED).sample(el, len(el))


def test_eligible_real(env, monkeypatch):
    for n in (1, 2, 3, 4):
        write_entry(env, n, layer2(n, entry_verdict={"claim_faithful": n != 3}))
    (env / "derived" / "biosafety-screen.json").write_text("{}")
    monkeypatch.setattr(m2draw.pipeline, "screen_status", lambda: (
        {"skipped": [4], "entries": {"1": {}, "2": {}, "3": {}, "4": {}}, "list_version": "v"}, []))
    el, info = m2draw.eligible_real()
    assert el == [1, 2] and info["excluded_unfaithful_or_concern"] == 1
    monkeypatch.setattr(m2draw.pipeline, "screen_status", lambda: ({}, ["stale"]))
    with pytest.raises(RuntimeError):
        m2draw.eligible_real()


def test_build_real_item(env):
    write_entry(env, 7, acc=[{"id": "PRJNA1", "type": "bioproject"}, {"id": "SRR1", "type": "sra_run"},
                             {"id": "PRJNA2", "type": "bioproject", "inferred": True}])
    it = m2draw.build_real_item(7, references=[{"id": "pmid:1", "title": "T"}], nonce="0" * 32, n_methods=2)
    assert it["claim"] == "Some green algae may lose a gene."
    assert it["slots"] == {"taxon": "Cladophora", "entity": "gene X", "phenomenon": "gene loss",
                           "direction_or_number": "lost", "secondary": []}
    assert it["organisms"] == ["Cladophora"]                       # focal and checked only
    assert it["methods"] == ["BLAST search", "phylogeny"]          # year and banned word dropped
    assert it["key_numbers"] == ["Absent in 30 of 31 algae, 0.97 of them.", "Gene X absent in 12 of 12 genomes."]
    assert it["data_inputs"] == ["PRJNA1"] and it["references"] == [{"id": "pmid:1", "title": "T"}]
    assert m2.check_item_format(it) == []
    assert m2draw.screen_item(it) == "clear"


def test_build_real_item_refuses_bad_claim(env):
    d = layer2(8)
    d["claim"]["ours"] = "The entry proposes that this is already known in algae."
    write_entry(env, 8, d)
    with pytest.raises(m2draw.NotBuildable):
        m2draw.build_real_item(8, n_methods=2)


def _fake(monkeypatch, routes):
    seen = []

    def fake_fetch(url, *, purpose, max_attempts=4, **kw):
        net.check_allowed(url)
        seen.append(url)
        for key, body in routes:
            if key in url:
                raw = body if isinstance(body, bytes) else json.dumps(body).encode()
                return net.Response(url=url, status=200, headers={}, body=raw,
                                    sha256=hashlib.sha256(raw).hexdigest(), attempts=1)
        raise AssertionError(url)
    monkeypatch.setattr(search.net, "fetch", fake_fetch)
    return seen


def test_taxon_id(env, monkeypatch):
    assert m2draw.taxon_id("Cladophora") == 34125
    assert m2draw.taxon_id("sesame") is None                       # known, not exact: no lookup
    assert m2draw.taxon_id("Ulva") is None                         # unknown, no call given
    _fake(monkeypatch, [("esearch", {"esearchresult": {"idlist": ["3118"]}}),
                        ("esummary", {"result": {"3118": {"scientificname": "Ulva"}}})])
    assert m2draw.taxon_id("Ulva", search.Call(log_path=env_log())) == 3118


def test_fetch_lineage(env, monkeypatch):
    xml = (b"<TaxaSet><Taxon><TaxId>34125</TaxId><ScientificName>Cladophora</ScientificName><Rank>genus</Rank>"
           b"<LineageEx><Taxon><TaxId>2759</TaxId><ScientificName>Eukaryota</ScientificName><Rank>superkingdom</Rank></Taxon>"
           b"<Taxon><TaxId>3166</TaxId><ScientificName>Cladophoraceae</ScientificName><Rank>family</Rank></Taxon>"
           b"</LineageEx></Taxon></TaxaSet>")
    _fake(monkeypatch, [("efetch", xml)])
    lin = m2draw.fetch_lineage(search.Call(log_path=env_log()), 34125)
    assert [x["name"] for x in lin] == ["Eukaryota", "Cladophoraceae", "Cladophora"]
    from conjcheck import m2tool
    assert m2tool.broader_taxon({"lineage": lin}) == "Cladophoraceae"


def test_resolve_title(env, monkeypatch):
    rec = {"id": "9", "source": "MED", "pmid": "9", "title": "Gene loss in <i>green</i> algae.",
           "firstPublicationDate": "2015-01-01", "pubYear": "2015"}
    seen = _fake(monkeypatch, [("europepmc", {"hitCount": 1, "resultList": {"result": [rec]}}),
                               ("crossref", {"message": {"items": []}})])
    got = m2draw.resolve_title(search.Call(log_path=env_log()), "Gene loss in green algae", 2015)
    assert got["id"] == "pmid:9" and got["via"] == "europepmc"
    assert m2draw.resolve_title(search.Call(log_path=env_log()), "Gene loss in green algae", 2019) is None    # year too far
    assert any("crossref" in u for u in seen)
    assert m2draw.resolve_title(search.Call(log_path=env_log()), "Short", None) is None


def test_taxon_change_must_be_disjoint():
    bsub = [{"taxid": 2, "name": "Bacteria", "rank": "domain"}, {"taxid": 1386, "name": "Bacillus", "rank": "genus"},
            {"taxid": 1423, "name": "Bacillus subtilis", "rank": "species"}]
    bcer = [{"taxid": 2, "name": "Bacteria", "rank": "domain"}, {"taxid": 1386, "name": "Bacillus", "rank": "genus"},
            {"taxid": 1396, "name": "Bacillus cereus", "rank": "species"}]
    ecoli = [{"taxid": 2, "name": "Bacteria", "rank": "domain"}, {"taxid": 561, "name": "Escherichia", "rank": "genus"},
             {"taxid": 562, "name": "Escherichia coli", "rank": "species"}]
    assert m2draw.taxon_change_ok(bsub, ecoli) is None
    assert "under the source taxon's genus" in m2draw.taxon_change_ok(bsub, bcer)
    assert "contains" in m2draw.taxon_change_ok(bsub, bsub[:2])
    assert "resolved NCBI lineage" in m2draw.taxon_change_ok(None, ecoli)


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_taxon_change_ignores_species_groups():
    """draw-6."""
    g = [{"taxid": 2, "name": "Bacteria", "rank": "domain"}, {"taxid": 1386, "name": "Bacillus", "rank": "genus"}]
    bsub = g + [{"taxid": 653685, "name": "Bacillus subtilis group", "rank": "species group"},
                {"taxid": 1423, "name": "Bacillus subtilis", "rank": "species"}]
    bcer = g + [{"taxid": 86661, "name": "Bacillus cereus group", "rank": "species group"},
                {"taxid": 1396, "name": "Bacillus cereus", "rank": "species"}]
    assert "under the source taxon's genus" in m2draw.taxon_change_ok(bsub, bcer)


def test_resolve_title_takes_the_journal_record_of_two_versions(env, monkeypatch):
    """draw-9."""
    pre = {"id": "PPR5", "source": "PPR", "title": "Gene loss in green algae", "firstPublicationDate": "2020-01-01",
           "pubYear": "2020", "doi": "10.1101/2020.01.01.5"}
    jr = {"id": "9", "source": "MED", "pmid": "9", "title": "Gene loss in green algae.", "firstPublicationDate": "2020-06-01",
          "pubYear": "2020"}
    _fake(monkeypatch, [("europepmc", {"hitCount": 2, "resultList": {"result": [pre, jr]}})])
    got = m2draw.resolve_title(search.Call(log_path=env_log()), "Gene loss in green algae", 2020)
    assert got["id"] == "pmid:9" and got["via"] == "europepmc_versions"


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def test_resolve_references_counts_abstracts_without_keeping_them(monkeypatch):
    """C-4."""
    monkeypatch.setattr(m2draw, "raw_reference_titles", lambda n: [{"title": f"t{i}", "year": 2020} for i in range(4)])
    found = {"t0": {"id": "pmid:1", "title": "a", "via": "europepmc"},
             "t1": {"id": "pmid:2", "title": "b", "via": "europepmc_versions"},
             "t2": {"id": "pmid:3", "title": "c", "via": "crossref"}}
    monkeypatch.setattr(m2draw, "resolve_title", lambda call, t, y: found.get(t))

    def abstract(call, work):
        if work == "pmid:3":
            raise search.ToolError("HTTP 503")
        return None, ("Some abstract text." if work == "pmid:1" else ""), None
    monkeypatch.setattr(search, "abstract_text", abstract)
    refs, st = m2draw.resolve_references(1, call=object())
    assert st == {"references": 4, "resolved": 3, "unresolved": 1, "resolved_versions": 1,
                  "resolved_with_abstract": 1, "abstract_unknown": 1}
    assert all(set(r) == {"id", "title"} for r in refs)
