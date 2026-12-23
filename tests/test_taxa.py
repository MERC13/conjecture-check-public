"""Taxonomy resolution logic, offline (E-utilities answers are faked)."""
from conjcheck import taxa


def fake(responses):
    calls = []

    def _get(path, **params):
        calls.append((path, params.get("term") or params.get("id")))
        return responses[(path, params.get("term") or params.get("id"))]
    return _get, calls


def test_exact_scientific_name(monkeypatch):
    g, calls = fake({
        ("esearch.fcgi", '"Foo bar"[Scientific Name]'): {"esearchresult": {"idlist": ["11"]}},
        ("esummary.fcgi", "11"): {"result": {"11": {"scientificname": "Foo bar", "rank": "species", "division": "x"}}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    r = taxa.resolve("Foo bar")
    assert r["status"] == "resolved" and r["taxid"] == 11 and len(calls) == 2


def test_synonym_fallback(monkeypatch):
    g, _ = fake({
        ("esearch.fcgi", '"Foo baz"[Scientific Name]'): {"esearchresult": {"idlist": []}},
        ("esearch.fcgi", '"Foo baz"'): {"esearchresult": {"idlist": ["12"]}},
        ("esummary.fcgi", "12"): {"result": {"12": {"scientificname": "Foo bar", "rank": "species"}}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    r = taxa.resolve("Foo baz")
    # one hit through the all-names search: a candidate to check, not a resolution
    assert r["status"] == "resolved_via_other_name" and "taxid" not in r and r["candidates"][0]["taxid"] == 12


def test_ambiguous_is_not_guessed(monkeypatch):
    g, _ = fake({
        ("esearch.fcgi", '"Foo"[Scientific Name]'): {"esearchresult": {"idlist": ["1", "2"]}},
        ("esummary.fcgi", "1,2"): {"result": {"1": {"scientificname": "Foo", "rank": "genus"},
                                              "2": {"scientificname": "Foo", "rank": "genus"}}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    r = taxa.resolve("Foo")
    assert r["status"] == "ambiguous" and "taxid" not in r and len(r["candidates"]) == 2


def test_not_found(monkeypatch):
    g, _ = fake({
        ("esearch.fcgi", '"UBA0000"[Scientific Name]'): {"esearchresult": {"idlist": []}},
        ("esearch.fcgi", '"UBA0000"'): {"esearchresult": {"idlist": []}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    assert taxa.resolve("UBA0000")["status"] == "not_found"


def test_error_bodies_are_errors_not_not_found(monkeypatch):
    g, _ = fake({("esearch.fcgi", '"Foo bar"[Scientific Name]'): {"esearchresult": {"ERROR": "x", "idlist": []}}})
    monkeypatch.setattr(taxa, "_get", g)
    assert taxa.resolve("Foo bar")["status"] == "error"

    def boom(path, **p):
        raise taxa.LookupError_("HTTP 503")
    monkeypatch.setattr(taxa, "_get", boom)
    assert taxa.resolve("Foo bar")["status"] == "error"


def test_candidate_without_scientific_name_is_dropped(monkeypatch):
    g, _ = fake({
        ("esearch.fcgi", '"Foo bar"[Scientific Name]'): {"esearchresult": {"idlist": ["11"]}},
        ("esummary.fcgi", "11"): {"result": {"11": {"error": "cannot get document summary"}}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    r = taxa.resolve("Foo bar")
    assert r["status"] == "not_found" and "taxid" not in r


def test_quotes_in_names_do_not_break_the_term(monkeypatch):
    g, calls = fake({
        ("esearch.fcgi", '"Foo bar"[Scientific Name]'): {"esearchresult": {"idlist": []}},
        ("esearch.fcgi", '"Foo bar"'): {"esearchresult": {"idlist": []}},
    })
    monkeypatch.setattr(taxa, "_get", g)
    assert taxa.resolve('Foo "bar"'.replace('"bar"', 'bar"'))["status"] == "not_found"


def test_errors_are_not_cached_and_progress_is_saved(tmp_path, monkeypatch):
    import json
    monkeypatch.setattr(taxa, "OUT", tmp_path / "taxa.json")
    monkeypatch.setattr(taxa, "names_from_layer2", lambda: ({"A a": [{"entry": 1}], "B b": [{"entry": 2}]}, []))
    seen = []

    def res(name):
        seen.append(name)
        return {"name": name, "status": "error" if name == "B b" else "resolved", "taxid": 1}
    monkeypatch.setattr(taxa, "resolve", res)
    assert taxa.main() == 1
    assert taxa.main() == 1
    assert seen == ["A a", "B b", "B b"]          # the resolved name was cached, the error was asked again
    assert set(json.loads((tmp_path / "taxa.json").read_text(encoding="utf-8"))["names"]) == {"A a", "B b"}
