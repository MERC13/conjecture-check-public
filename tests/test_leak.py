"""Leak-check tests: planted leaks must be found; titles and identifier lists must not count."""
import json
from pathlib import Path

import pytest

from conjcheck import leak

PROSE = ("The quick brown fox jumps over the lazy dog while seven sleepy cats watch from "
         "the warm windowsill and wonder why anyone would run at all.")
TITLE = "A deliberately long synthetic title that has more than twelve words in it for the exemption test"


def snapshot(tmp_path: Path, blocks, title=TITLE, extra=None) -> Path:
    p = tmp_path / "0042.v1.000000000000.json"
    doc = {"number": "42", "version": 1, "title": title, "blocks": blocks} | (extra or {})
    p.write_text(json.dumps(doc), encoding="utf-8")
    return p


def run(tmp_path, snap, content, name="out.txt"):
    f = tmp_path / name
    f.write_text(content, encoding="utf-8")
    return leak.check(tmp_path, [snap], [f])


def test_planted_run_is_found_with_entry_and_block(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": "Intro. " + PROSE}])
    hits = run(tmp_path, snap, "line one\nour notes: " + PROSE[:120] + "\n")
    assert hits and hits[0]["entry"] == 42 and hits[0]["block"] == 0 and hits[0]["line"] == 2


def test_markdown_and_citations_do_not_hide_a_run(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": "The *quick* brown fox [3] jumps " + PROSE[26:]}])
    assert run(tmp_path, snap, PROSE)


def test_eleven_words_pass(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": PROSE}])
    eleven = " ".join(PROSE.split()[:11])
    assert not run(tmp_path, snap, eleven + ". Then something else entirely different here now.")


def test_title_is_exempt(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": "Restated: " + TITLE + "."}])
    assert not run(tmp_path, snap, json.dumps({"title": TITLE}))


def test_identifier_lists_are_not_prose(tmp_path):
    ids = "\n".join(f"- SRR{1000000 + k}" for k in range(30))
    snap = snapshot(tmp_path, [{"section": "Data", "markdown": ids}])
    assert not run(tmp_path, snap, json.dumps([f"SRR{1000000 + k}" for k in range(30)]))


def test_json_escapes_are_decoded(tmp_path):
    text = PROSE.replace("why", "\u2019why\u2019")
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": text}])
    escaped = json.dumps({"note": text}, ensure_ascii=True)       # \u2019 escapes in the raw bytes
    hits = run(tmp_path, snap, escaped, name="x.json")
    assert any(h["view"] == "json-strings" for h in hits)


def test_headings_and_change_notes_count(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Data", "heading": PROSE, "markdown": "- SRR1"}],
                    extra={"change_note": "Added earlier work on " + PROSE[4:]})
    assert run(tmp_path, snap, PROSE)


def test_real_entry_summary_is_caught(tmp_path):
    """Positive control on real catalog text (skipped without local snapshots)."""
    from conjcheck import config
    snaps = sorted(config.SNAPSHOTS.glob("0001.v*.json"))
    snaps = [p for p in snaps if not p.name.endswith(".headers.json")]
    if not snaps:
        pytest.skip("catalog snapshots not present")
    raw = json.loads(snaps[-1].read_text(encoding="utf-8"))
    summary = next(b["markdown"] for b in raw["blocks"] if b["section"] == "Summary")
    f = tmp_path / "leaky.md"
    f.write_text("# notes\n\n" + summary + "\n", encoding="utf-8")
    hits = leak.check(tmp_path, snaps, [f])
    assert hits and all(h["entry"] == 1 for h in hits)


RESULT = ("Expression rose 2.4 fold in treated fish and 3.1 fold in controls across all of "
          "the sampled tissues, a gap of 0.7 that held in every replicate we examined.")


def test_sentence_with_decimals_is_still_prose(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": RESULT}])
    assert run(tmp_path, snap, "notes: " + RESULT)


def test_identifier_lists_still_do_not_count(tmp_path):
    ids = "runs SRR100001, SRR100002, SRR100003, SRR100004, SRR100005, SRR100006, SRR100007 and SRR100008 were used"
    snap = snapshot(tmp_path, [{"section": "Data", "markdown": ids}])
    assert not run(tmp_path, snap, ids)


@pytest.mark.parametrize("enc", ["utf-16", "cp1252"])
def test_other_encodings_are_read(tmp_path, enc):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": PROSE + " caf\u00e9"}])
    f = tmp_path / "report.txt"
    f.write_bytes(("x " + PROSE + " caf\u00e9").encode(enc))
    assert leak.check(tmp_path, [snap], [f])


def test_binary_file_is_reported_unreadable(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": PROSE}])
    f = tmp_path / "blob.dat"
    f.write_bytes(b"\x00\x01\x02\xff" * 100)
    assert [h["view"] for h in leak.check(tmp_path, [snap], [f])] == ["unreadable"]


def test_escaped_json_in_any_file_is_decoded(tmp_path):
    snap = snapshot(tmp_path, [{"section": "Summary", "markdown": PROSE}])
    esc = json.dumps({"cell": PROSE.replace(" ", "\n", 3)}, ensure_ascii=True)
    assert run(tmp_path, snap, "pasted: " + esc, name="notes.md")
    assert run(tmp_path, snap, json.dumps([PROSE]), name="nb.IPYNB")


def _git(repo, *args):
    import subprocess
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    from conjcheck import config
    r = tmp_path / "repo"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "core.autocrlf", "false")
    snaps = tmp_path / "snap"
    snaps.mkdir()
    (snaps / "0042.v1.000000000000.json").write_text(
        json.dumps({"number": "42", "version": 1, "title": "T", "blocks": [{"section": "Summary", "markdown": PROSE}]}),
        encoding="utf-8")
    monkeypatch.setattr(config, "ROOT", r)
    monkeypatch.setattr(config, "SNAPSHOTS", snaps)
    (r / "clean.md").write_text("our own words only\n", encoding="utf-8")
    _git(r, "add", "clean.md")
    return r


def test_main_exit_codes_on_a_real_repo(repo, capsys):
    assert leak.main([]) == 0
    (repo / "untracked.md").write_text("x " + PROSE, encoding="utf-8")
    assert leak.main([]) == 1                                  # untracked but not ignored
    out = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    assert out["hit_count"] >= 1 and PROSE[:30] not in json.dumps(out)
    (repo / "untracked.md").unlink()
    assert leak.main([]) == 0


def test_staged_copy_is_checked_even_if_working_copy_is_clean(repo):
    (repo / "r.md").write_text("x " + PROSE, encoding="utf-8")
    _git(repo, "add", "r.md")
    (repo / "r.md").write_text("trimmed in the editor, not re-staged\n", encoding="utf-8")
    assert leak.main([]) == 1


def test_history_mode_finds_a_leak_in_an_old_commit(repo):
    (repo / "r.md").write_text("x " + PROSE, encoding="utf-8")
    _git(repo, "add", "r.md")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a")
    (repo / "r.md").write_text("clean now\n", encoding="utf-8")
    _git(repo, "add", "r.md")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "b")
    assert leak.main([]) == 0
    assert leak.main(["--history"]) == 1


def test_marker_strip_keeps_real_names_with_parentheses():
    assert leak._MARKER.sub("", "evidence/shot (1).png") == "evidence/shot (1).png"
    found, unreadable, _ = leak.check_sources([("evidence/shot (1).png", b"\x89PNG\x00\x00\x01")], {})
    assert not unreadable
    assert leak._MARKER.sub("", "notes.md (staged)") == "notes.md"
