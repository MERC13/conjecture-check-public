"""Discovery, gap handling, snapshots that are never overwritten, and change detection."""
import hashlib
import json

from conjcheck import mirror, net

NF = json.dumps(mirror.NOT_FOUND_BODY).encode()


def entry(n, version=1, extra=""):
    return json.dumps({"number": str(n), "version": version, "blocks": [], "x": extra}).encode()


class FakeCatalog:
    """Answers catalog URLs from a dict n -> (status, body)."""

    def __init__(self, pages):
        self.pages = pages
        self.calls = []

    def __call__(self, url, purpose):
        n = int(url.rsplit("/", 1)[1])
        self.calls.append(n)
        status, body = self.pages.get(n, (404, NF))
        return net.Response(url=url, status=status, headers={"request-id": f"req_{n}"}, body=body,
                            sha256=hashlib.sha256(body).hexdigest(), attempts=1)


def run(tmp_path, pages, **kw):
    fc = FakeCatalog(pages)
    res = mirror.mirror(fetch=fc, probes_log=tmp_path / "probes.jsonl", snap_dir=tmp_path / "snap",
                        echo=lambda *_: None, **kw)
    return fc, res


def test_classify():
    assert mirror.classify(404, NF, 3)[0] == "gap"
    assert mirror.classify(404, b"<html>cloudflare</html>", 3)[0] == "error"
    assert mirror.classify(200, entry(5), 5)[0] == "entry"
    assert mirror.classify(200, entry(6), 5)[0] == "error"      # wrong number in body
    assert mirror.classify(429, b"", 5)[0] == "error"


def test_discovery_crosses_gaps_and_stops_after_streak(tmp_path):
    pages = {n: (200, entry(n)) for n in (1, 2, 4, 5, 9)}
    fc, res = run(tmp_path, pages, stop_streak=5, min_hits=5, max_n=100)
    assert res["entries"] == 5 and res["highest"] == 9
    assert res["last_probed"] == 14          # 10..14 are the 5 consecutive gaps after entry 9
    assert fc.calls == list(range(1, 15))


def test_min_hits_forces_walk_to_max_n(tmp_path):
    pages = {1: (200, entry(1))}
    fc, res = run(tmp_path, pages, stop_streak=3, min_hits=270, max_n=20)
    assert res["last_probed"] == 20 and res["stopped"] == "reached max_n"


def test_second_run_fetches_nothing_new(tmp_path):
    pages = {n: (200, entry(n)) for n in (1, 2)}
    run(tmp_path, pages, stop_streak=3, min_hits=2, max_n=50)
    fc, res = run(tmp_path, pages, stop_streak=3, min_hits=2, max_n=50)
    assert fc.calls == [] and res["fetched_this_run"] == 0


def test_errors_do_not_count_as_gaps_and_are_retried(tmp_path):
    pages = {1: (200, entry(1)), 2: (503, b"down"), 3: (200, entry(3))}
    fc, res = run(tmp_path, pages, stop_streak=2, min_hits=2, max_n=50)
    assert res["errors"] == [2]
    pages[2] = (200, entry(2))
    fc, res = run(tmp_path, pages, stop_streak=2, min_hits=2, max_n=50)
    assert fc.calls == [2] and res["entries"] == 3


def test_snapshots_never_overwritten_and_silent_edit_logged(tmp_path):
    pages = {1: (200, entry(1, 1, "a"))}
    run(tmp_path, pages, stop_streak=1, min_hits=1, max_n=5)
    pages[1] = (200, entry(1, 1, "b"))  # same version, different bytes
    mirror.refresh(fetch=FakeCatalog(pages), probes_log=tmp_path / "probes.jsonl", snap_dir=tmp_path / "snap",
                   past_end=1, echo=lambda *_: None)
    snaps = sorted(p.name for p in (tmp_path / "snap").glob("0001.v1.*.json") if "headers" not in p.name)
    assert len(snaps) == 2
    changes = [json.loads(x) for x in (tmp_path / "catalog-changes.jsonl").read_text().splitlines()]
    assert [c["change"] for c in changes if c["n"] == 1] == ["silent edit (same version, different bytes)"]


def test_snapshot_name():
    assert mirror.snapshot_name(7, 2, "ab" * 32) == "0007.v2.abababababab.json"


def test_error_on_recheck_does_not_hide_a_known_entry(tmp_path):
    log = tmp_path / "probes.jsonl"
    fc = FakeCatalog({1: (200, entry(1))})
    mirror.probe(1, purpose="t", fetch=fc, snap_dir=tmp_path / "snap", probes_log=log)
    fc.pages[1] = (503, b"upstream error")
    mirror.probe(1, purpose="t", fetch=fc, snap_dir=tmp_path / "snap", probes_log=log)
    st = mirror.probe_state(log)
    assert st[1]["status"] == "entry" and st[1]["last_error"]["http"] == 503
    assert not (tmp_path / "catalog-changes.jsonl").exists()      # an error is not a change


def test_unfinished_last_line_is_ignored(tmp_path):
    log = tmp_path / "probes.jsonl"
    fc = FakeCatalog({1: (200, entry(1))})
    mirror.probe(1, purpose="t", fetch=fc, snap_dir=tmp_path / "snap", probes_log=log)
    with open(log, "a", encoding="utf-8") as f:
        f.write('{"n": 2, "status": "ent')                         # another process mid-write
    assert set(mirror.probe_state(log)) == {1}


def _refresh(tmp_path, pages):
    return mirror.refresh(past_end=2, fetch=FakeCatalog(pages), probes_log=tmp_path / "probes.jsonl",
                          snap_dir=tmp_path / "snap", echo=lambda *_: None)


def _changes(tmp_path):
    p = tmp_path / "catalog-changes.jsonl"
    return [json.loads(x)["change"] for x in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []


def test_version_change_after_a_failed_recheck_is_logged(tmp_path):
    run(tmp_path, {1: (200, entry(1))}, stop_streak=2, min_hits=1, max_n=10)
    _refresh(tmp_path, {1: (503, b"")})
    _refresh(tmp_path, {1: (200, entry(1, version=2))})
    assert _changes(tmp_path) == ["version change"]


def test_status_transitions_are_logged_even_across_an_error(tmp_path):
    run(tmp_path, {1: (200, entry(1)), 3: (200, entry(3))}, stop_streak=2, min_hits=2, max_n=10)
    _refresh(tmp_path, {3: (200, entry(3)), 2: (503, b"")})          # 1 vanishes; 2 errors
    _refresh(tmp_path, {3: (200, entry(3)), 2: (200, entry(2))})     # 2 appears
    assert _changes(tmp_path) == ["entry -> gap", "gap -> entry"]


def test_200_without_usable_version_is_an_error_and_discovery_continues(tmp_path):
    bad = json.dumps({"number": "2", "blocks": []}).encode()
    for b in (bad, json.dumps({"number": "2", "version": None, "blocks": []}).encode(), entry(2, version="v2")):
        assert mirror.classify(200, b, 2)[0] == "error"
    fc, res = run(tmp_path, {1: (200, entry(1)), 2: (200, bad), 3: (200, entry(3))},
                  stop_streak=2, min_hits=2, max_n=10)
    assert res["entries"] == 2 and res["errors"] == [2]


def test_error_resets_the_gap_streak(tmp_path):
    # entry 1, gaps 2-3, an error at 4 (really an entry), gap 5, entry 7: must not stop at 5
    pages = {1: (200, entry(1)), 4: (503, b""), 7: (200, entry(7))}
    fc, res = run(tmp_path, pages, stop_streak=3, min_hits=1, max_n=30)
    assert 7 in fc.calls and res["highest"] == 7


def test_corrupt_snapshot_is_quarantined_and_rewritten(tmp_path):
    body = entry(1)
    obj = json.loads(body)
    p = mirror.save_snapshot(1, body, {}, obj, tmp_path)
    p.write_bytes(body[:10])                                  # simulate a crash mid-write (old code)
    p.with_name(p.name[:-5] + ".headers.json").unlink()
    p2 = mirror.save_snapshot(1, body, {"a": "b"}, obj, tmp_path)
    assert p2 == p and p.read_bytes() == body
    assert p.with_name(p.name[:-5] + ".headers.json").exists()
    q = list((tmp_path / "quarantine").iterdir())
    assert len(q) == 1 and q[0].read_bytes() == body[:10]
    assert not list(tmp_path.glob(".*.tmp"))


def test_torn_line_then_append_keeps_the_log_readable(tmp_path):
    log = tmp_path / "probes.jsonl"
    mirror._append(log, {"n": 1, "status": "gap"})
    with open(log, "ab") as f:
        f.write(b'{"n": 2, "status": "ga')                   # writer killed mid-line
    mirror._append(log, {"n": 3, "status": "gap"})
    bad = []
    st = mirror.probe_state(log, problems=bad)
    assert set(st) == {1, 3} and bad == [2]


def test_entry_record_without_snapshot_is_malformed(tmp_path):
    log = tmp_path / "probes.jsonl"
    mirror._append(log, {"n": 1, "status": "entry", "snapshot": "0001.v1.aaaaaaaaaaaa.json"})
    mirror._append(log, {"n": 2, "status": "entry"})
    bad = []
    assert set(mirror.probe_state(log, problems=bad)) == {1} and bad == [2]


def test_concurrent_appends_lose_nothing(tmp_path):
    import subprocess
    import sys
    log = tmp_path / "probes.jsonl"
    code = ("import sys\nfrom pathlib import Path\nfrom conjcheck import mirror\n"
            "for i in range(150):\n    mirror._append(Path(sys.argv[1]), {'n': int(sys.argv[2]) * 1000 + i, 'status': 'gap'})\n")
    procs = [subprocess.Popen([sys.executable, "-I", "-c", code, str(log), str(k)]) for k in range(4)]
    assert all(p.wait(timeout=120) == 0 for p in procs)
    bad = []
    assert len(mirror.probe_state(log, problems=bad)) == 600 and bad == []
