"""The site's data for the catalog map and the method page, and the wording check on built pages."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


bsd, site = _load("build_site_data"), _load("check_site")


@pytest.fixture(scope="module")
def evidence():
    E = ROOT / "evidence" / "pilot"
    return bsd.load(E / "key.json"), bsd.load(E / "results.json")


def test_the_map_never_says_which_entries_are_held_back(evidence):
    c = bsd.catalog(*evidence)
    assert set(c) == {"link", "heldBack", "groups", "entries", "audited"} and isinstance(c["heldBack"], int)
    assert all(set(e) == {"n", "t"} for e in c["entries"])


def test_the_map_stops_when_the_groups_differ_from_the_recorded_ones(evidence, monkeypatch):
    real = bsd.entry
    monkeypatch.setattr(bsd, "entry", lambda *a: {**real(*a), "status": "related"})
    with pytest.raises(SystemExit, match="differ from the recorded"):
        bsd.catalog(*evidence)


def test_a_match_on_a_catalog_entry_stops_the_build(evidence):
    key, results = evidence
    k = next(k for k, v in key.items() if v["kind"] == "real")
    meta = {i: w for w in bsd.load(ROOT / "evidence" / "pilot" / "works-entries.json")["works"] for i in w["ids"]}
    with pytest.raises(SystemExit, match="has a match"):
        bsd.entry(k, key[k], {**results[k], "label": "close"}, meta)


def test_titles_for_catalog_entries_cover_only_papers_rated_related(evidence):
    key, _ = evidence
    E = ROOT / "evidence" / "pilot"
    rated = {x for k, v in key.items() if v["kind"] == "real" for w in "AB"
             for r in bsd.load(next((E / "receipts").glob(f"{k}-{w}.*.json")))["ratings"] if r["rating"] != "unrelated"
             for x in (r["work"], r.get("version")) if x}
    works = bsd.load(E / "works-entries.json")["works"]
    assert works and all(set(w) == {"ids", "title", "author", "journal", "year"} for w in works)
    assert all(w["year"] is None or w["year"] <= 2026 for w in works), "a paper dated after the search"
    assert all(set(w["ids"]) & rated for w in works)


def test_the_wording_check_exempts_titles_but_not_our_words():
    from conjcheck import m2
    words = site.theirs()
    assert words == sorted(words, key=len, reverse=True)
    ours = "This entry is wrong."
    page = f"{words[0]} {ours}"
    for x in words:
        page = page.replace(x, " ")
    assert m2.lint(page) == ["wrong"]


@pytest.mark.skipif(not (ROOT / "scripts" / "works_metadata.py").exists(), reason="not in the public copy")
def test_titles_lose_tags_and_invisible_characters():
    meta = _load("works_metadata")
    assert meta.clean("\ufeffA <i>title</i>\u200b with&nbsp;marks.") == "A title with marks"


@pytest.mark.parametrize("name", [n for n in ("README.md", "public/README.md") if (ROOT / n).exists()])
def test_the_readme_states_the_scored_results(name):
    text = " ".join((ROOT / name).read_text(encoding="utf-8").split())
    pilot = ROOT / "web" / "public" / "pilot"
    s = json.loads((pilot / "claims.json").read_text(encoding="utf-8"))["stats"]
    m = json.loads((pilot / "method.json").read_text(encoding="utf-8"))
    pct = lambda x: f"{round(x * 100)}%"
    miss = lambda found: round(100 * (1 - found) / (2 - found))  # half of the claims published
    for part in (
        f"found for {s['publishedFound']} of {s['published']} | {pct(s['foundLow'])} to {pct(s['foundHigh'])}",
        f"{s['alteredCalledClose']} of {s['altered']} called a match | 0% to {pct(s['alteredHigh'])}",
        f"0 of {m['entries']} had a match, {m['entryRelated']} had related papers",
        f"about {miss(s['publishedFound'] / s['published'])} of every 100",
        f"{miss(s['foundHigh'])} to {miss(s['foundLow'])}",
        f"held back {m['heldBack']} of the {m['catalog']} entries",
    ):
        assert part in text, part
    if "The disguise was thin" in text:
        assert f"{m['spotted']} of {m['spottedOf']} right" in text and f"all {m['quotes']} quotes" in text
