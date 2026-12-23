"""Batch steps over the mirrored catalog: parse every latest snapshot, run the biosafety screen.

Outputs
  data/parsed/NNNN.json          full layer-1 record (offsets into catalog text; gitignored)
  derived/entries/NNNN.json      committable view: IDs, counts, names, warning codes (no prose)
  derived/catalog.json           one line per entry: number, version, sha256, title, url, counts
  derived/biosafety-screen.json  screen result per entry (see biosafety.py)
"""
from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

from . import config, mirror, parse


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=False) + "\n",
                    encoding="utf-8", newline="\n")


def latest_snapshots() -> dict[int, Path]:
    state = mirror.probe_state()
    out = {}
    for n, rec in sorted(state.items()):
        if rec["status"] == "entry":
            p = config.SNAPSHOTS / rec["snapshot"]
            if p.exists():
                out[n] = p
    return out


def load_raw(n: int) -> tuple[dict, str, Path]:
    p = latest_snapshots()[n]
    body = p.read_bytes()
    return json.loads(body.decode("utf-8")), hashlib.sha256(body).hexdigest(), p


def parse_all(echo=print) -> int:
    snaps = latest_snapshots()
    catalog = []
    warn_counts: Counter = Counter()
    failed = {}
    for n, p in snaps.items():
        body = p.read_bytes()
        sha = hashlib.sha256(body).hexdigest()
        try:
            raw = json.loads(body.decode("utf-8"))
            rec = parse.parse(raw)
        except Exception as e:  # noqa: BLE001 - one bad entry must not stop the batch; it is reported
            failed[n] = f"{type(e).__name__}: {e}"
            continue
        rec["snapshot"] = p.name
        rec["sha256"] = sha
        _write_json(config.PARSED / f"{n:04d}.json", rec)
        dv = parse.derived_view(rec, sha)
        _write_json(config.DERIVED / "entries" / f"{n:04d}.json", dv)
        warn_counts.update(w["code"] for w in rec["warnings"])
        catalog.append({k: dv[k] for k in ("number", "version", "sha256", "title", "url", "being_tested", "published")}
                       | {"counts": dv["counts"]})
    _write_json(config.DERIVED / "catalog.json", catalog)
    echo(json.dumps({"parsed": len(catalog), "failed": failed, "warning_codes": dict(warn_counts.most_common())}))
    return 0 if not failed else 1


def screen_all(echo=print) -> int:
    from . import biosafety

    lst = biosafety.load_list()
    results = {}
    for n, p in latest_snapshots().items():
        body = p.read_bytes()
        raw = json.loads(body.decode("utf-8"))
        results[n] = biosafety.screen(raw, lst) | {"snapshot": p.name, "sha256": hashlib.sha256(body).hexdigest()}
    for n in biosafety.manual_skip() & set(results):
        results[n] = {k: v for k, v in results[n].items() if k in ("snapshot", "sha256")} | {"decision": "skip",
                                                                                              "manual": True}
    out = {
        "list_version": lst["version"],
        "rule": biosafety.RULE,
        "manual_skip_sha256": biosafety.manual_skip_sha(),
        "entries": {str(n): r for n, r in results.items()},
        "skipped": sorted(n for n, r in results.items() if r["decision"] == "skip"),
        "review": sorted(n for n, r in results.items() if r["decision"] == "review"),
        "clear": sorted(n for n, r in results.items() if r["decision"] == "clear"),
    }
    _write_json(config.DERIVED / "biosafety-screen.json", out)
    echo(json.dumps({k: len(out[k]) for k in ("skipped", "review", "clear")}))
    return 0


def screen_status() -> tuple[dict, list[str]]:
    """(saved screen, problems). Problems name every way the saved screen is stale: made with
    another list or rule, missing an entry, or made from a snapshot that is no longer the latest."""
    from . import biosafety

    lst = biosafety.load_list()
    scr = json.loads((config.DERIVED / "biosafety-screen.json").read_text(encoding="utf-8"))
    problems = []
    if scr.get("list_version") != lst["version"] or scr.get("rule") != biosafety.RULE:
        problems.append("screen made with a different list or rule")
    if scr.get("manual_skip_sha256") != biosafety.manual_skip_sha():
        problems.append("screen made with a different manual-skip list")
    for n, p in latest_snapshots().items():
        r = scr["entries"].get(str(n))
        if r is None:
            problems.append(f"{n}: not screened")
        elif r.get("snapshot") != p.name or r.get("sha256") != hashlib.sha256(p.read_bytes()).hexdigest():
            problems.append(f"{n}: screened snapshot is not the latest")
    return scr, problems


def _stale(echo, problems) -> int:
    echo(json.dumps({"error": "biosafety screen is stale; run `conjcheck screen` first", "problems": problems}))
    return 1


def l2_targets(echo=print) -> int:
    """Entries layer-2 agents may read: not skipped by the biosafety screen.

    Refuses (exit 1, no list) if the saved screen is stale (screen_status). Each entry handed out is
    also screened again on the spot, and must still not be skipped."""
    from . import biosafety

    scr, problems = screen_status()
    if problems:
        return _stale(echo, problems)
    lst = biosafety.load_list()
    out = []
    for n, p in latest_snapshots().items():
        if scr["entries"][str(n)]["decision"] == "skip":
            continue
        now = biosafety.screen(json.loads(p.read_bytes().decode("utf-8")), lst)["decision"]
        if now == "skip" or n in biosafety.manual_skip():
            echo(json.dumps({"error": f"{n}: screens as skip now; run `conjcheck screen` first"}))
            return 1
        out.append({"number": n, "decision": now, "snapshot": p.name})
    echo(json.dumps(out))
    return 0


def l2_files_allowed() -> tuple[list[int], list[int], list[str]]:
    """(numbers of extract files whose entry the current screen allows, numbers it skips, problems).
    Every consumer of data/layer2 goes through this, not only the step that starts agents."""
    from . import layer2

    scr, problems = screen_status()
    nums = sorted(int(p.stem) for p in layer2.EXTRACT.glob("[0-9][0-9][0-9][0-9].json"))
    skip = {int(n) for n in scr.get("skipped", [])}
    known = {int(n) for n in scr.get("entries", {})}
    return [n for n in nums if n in known and n not in skip], [n for n in nums if n in skip or n not in known], problems


def l2_derive(echo=print) -> int:
    from . import layer2

    allowed, refused, problems = l2_files_allowed()
    if problems:
        return _stale(echo, problems)
    done, failed, concerns, unbound = 0, [], [], []
    for n in allowed:
        chk = layer2.check_file(n)
        if chk["schema_errors"]:
            failed.append(n)
            continue
        ep = layer2.EXTRACT / f"{n:04d}.json"
        rec = json.loads(ep.read_text(encoding="utf-8-sig"))
        vp = layer2.VERIFY / f"{n:04d}.json"
        verdicts = None
        if vp.exists():
            try:
                verdicts = json.loads(vp.read_text(encoding="utf-8-sig"))
            except (json.JSONDecodeError, UnicodeDecodeError):
                verdicts = None
        bound = layer2.verdicts_bound(rec, verdicts, ep.stat().st_mtime, vp.stat().st_mtime if vp.exists() else None)
        if verdicts is not None and not bound:
            unbound.append(n)
        _write_json(config.DERIVED / "layer2" / f"{n:04d}.json", layer2.derived_view(rec, chk, verdicts, bound))
        done += 1
        if rec.get("biosafety_concern"):
            concerns.append(n)
    echo(json.dumps({"derived": done, "schema_failures": failed, "biosafety_concerns": concerns,
                     "verdicts_not_bound": unbound, "refused_by_screen": refused}))
    return 0 if not failed and not refused else 1
