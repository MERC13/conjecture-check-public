"""Mirror the catalog: discover entry numbers, save each entry's exact bytes once, re-check on refresh.

Storage (gitignored, see DECISIONS.md D13):
  data/raw/api/snapshots/NNNN.vV.<sha256[:12]>.json      exact bytes received, never overwritten
  data/raw/api/snapshots/NNNN.vV.<sha256[:12]>.headers.json
Logs (committed):
  logs/fetch.jsonl           every HTTP attempt (net.py)
  logs/catalog-probes.jsonl  one line per number probed: entry / gap / error, with version and hash
  logs/catalog-changes.jsonl version changes and silent edits found by refresh

A 404 counts as a gap only with the exact not_found_error body; anything else is an error and is
retried on the next run. Discovery stops after `stop_streak` consecutive gaps past the highest entry,
but only once at least `min_hits` entries are found; otherwise it walks to `max_n`. An unresolved
number (error) resets the gap streak, so it can never be counted as part of a run of gaps.

Snapshots are written to a temporary name and renamed into place, so a crash never leaves a partial
file under a final name. An existing snapshot whose bytes no longer hash to its name is moved aside
to data/raw/api/snapshots/quarantine/ (never deleted) and written again.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

from . import config, net

NOT_FOUND_BODY = {"type": "error", "error": {"type": "not_found_error", "message": "not found"}}
SNAP_RE = re.compile(r"^(\d{4,5})\.v(\d+)\.([0-9a-f]{12})\.json$")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def classify(status: int, body: bytes, n: int) -> tuple[str, str, dict | None]:
    """Return (kind, detail, parsed_json) where kind is 'entry', 'gap' or 'error'."""
    obj = None
    try:
        obj = json.loads(body.decode("utf-8")) if body else None
    except (UnicodeDecodeError, json.JSONDecodeError):
        obj = None
    if status == 200:
        if (isinstance(obj, dict) and str(obj.get("number")) == str(n) and isinstance(obj.get("blocks"), list)
                and _version_ok(obj.get("version"))):
            return "entry", "ok", obj
        return "error", "200 with unexpected body", obj
    if status == 404:
        if obj == NOT_FOUND_BODY:
            return "gap", "not_found_error", obj
        return "error", "404 with unexpected body", obj
    return "error", f"status {status}", obj


def _version_ok(v) -> bool:
    return (isinstance(v, int) and not isinstance(v, bool) and v >= 1) or (isinstance(v, str) and v.isdigit())


def snapshot_name(n: int, version: int, sha256: str) -> str:
    return f"{n:04d}.v{version}.{sha256[:12]}.json"


def list_snapshots(snap_dir: Path | None = None) -> dict[int, list[Path]]:
    """Map entry number -> snapshot paths, oldest name order (version, then hash)."""
    snap_dir = snap_dir or config.SNAPSHOTS
    out: dict[int, list[Path]] = {}
    if snap_dir.exists():
        for p in sorted(snap_dir.iterdir()):
            m = SNAP_RE.match(p.name)
            if m:
                out.setdefault(int(m.group(1)), []).append(p)
    return out


def _write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_snapshot(n: int, body: bytes, headers: dict[str, str], obj: dict, snap_dir: Path | None = None) -> Path:
    snap_dir = snap_dir or config.SNAPSHOTS
    snap_dir.mkdir(parents=True, exist_ok=True)
    sha = hashlib.sha256(body).hexdigest()
    path = snap_dir / snapshot_name(n, int(obj["version"]), sha)
    hpath = path.with_name(path.name[:-5] + ".headers.json")
    if path.exists():
        if hashlib.sha256(path.read_bytes()).hexdigest() == sha:
            if not hpath.exists():
                _write_atomic(hpath, json.dumps(headers, indent=1, sort_keys=True).encode("utf-8"))
            return path                      # identical bytes already stored: never overwrite
        q = snap_dir / "quarantine"
        q.mkdir(exist_ok=True)
        os.replace(path, q / f"{path.name}.{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.bad")
    _write_atomic(path, body)
    _write_atomic(hpath, json.dumps(headers, indent=1, sort_keys=True).encode("utf-8"))
    return path


def _append(path: Path, rec: dict) -> None:
    """Append one JSON line, holding the log's OS file lock so concurrent writers never interleave.
    If an earlier writer died mid-line, end that fragment first so it stays on its own (malformed,
    skipped) line instead of corrupting this record."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with net._FileLock(config.STATE / "locks" / (path.name + ".lock")), open(path, "ab") as f:
        if f.tell() > 0:
            with open(path, "rb") as r:
                r.seek(-1, os.SEEK_END)
                if r.read(1) != b"\n":
                    f.write(b"\n")
        f.write((json.dumps(rec, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8"))


def probe_state(log_path: Path | None = None, problems: list | None = None) -> dict[int, dict]:
    """Last probe record per number (later lines win), except that an error never replaces an
    earlier entry or gap: a failed re-check must not make a known entry disappear. Such a number's
    record carries the later error under "last_error". A final line without its newline (another
    process is still writing it) is ignored; a malformed line is skipped and, if `problems` is
    given, its line number is appended to it."""
    log_path = log_path or config.LOGS / "catalog-probes.jsonl"
    state: dict[int, dict] = {}
    if log_path.exists():
        lines = log_path.read_text(encoding="utf-8").split("\n")
        for lineno, line in enumerate(lines[:-1], 1):    # the last element is "" or an unfinished line
            if not line.strip():
                continue
            try:
                r = json.loads(line)
                int(r["n"])
                if r["status"] not in ("entry", "gap", "error"):
                    raise ValueError("status")
                if r["status"] == "entry" and not isinstance(r.get("snapshot"), str):
                    raise ValueError("entry without snapshot")
            except (ValueError, KeyError, TypeError):
                if problems is not None:
                    problems.append(lineno)
                continue
            n = int(r["n"])
            prev = state.get(n)
            if r["status"] == "error" and prev and prev["status"] != "error":
                state[n] = dict(prev, last_error={k: r.get(k) for k in ("ts", "http", "detail", "error")})
            else:
                state[n] = r
    return state


def probe(n: int, *, purpose: str, fetch=net.fetch, snap_dir: Path | None = None,
          probes_log: Path | None = None, changes_log: Path | None = None) -> dict:
    """Fetch entry n once, classify, store, and log. Returns the probe record."""
    probes_log = probes_log or config.LOGS / "catalog-probes.jsonl"
    changes_log = changes_log or probes_log.with_name("catalog-changes.jsonl")
    prev = probe_state(probes_log).get(n)
    resp = fetch(config.CATALOG_URL.format(n=n), purpose=purpose)
    kind, detail, obj = classify(resp.status, resp.body, n)
    if resp.error and kind != "error":     # incomplete or undecodable body: never trusted
        kind, detail, obj = "error", "fetch reported an error", None
    rec = {"n": n, "ts": _now(), "purpose": purpose, "status": kind, "detail": detail, "http": resp.status,
           "sha256": resp.sha256, "bytes": len(resp.body), "request_id": resp.headers.get("request-id"),
           "x_conjecture_version": resp.headers.get("x-conjecture-version")}
    if resp.error:
        rec["error"] = resp.error
    if kind == "entry":
        path = save_snapshot(n, resp.body, resp.headers, obj, snap_dir)
        rec.update(version=int(obj["version"]), snapshot=path.name, being_tested=obj.get("being_tested"),
                   published=obj.get("published"))
    _append(probes_log, rec)
    if prev and prev.get("status") != "error" and kind != "error":
        change = None
        if prev["status"] != kind:
            change = f"{prev['status']} -> {kind}"
        elif kind == "entry" and prev.get("sha256") != rec["sha256"]:
            change = ("version change" if prev.get("version") != rec.get("version")
                      else "silent edit (same version, different bytes)")
        if change:
            _append(changes_log, {"n": n, "ts": rec["ts"], "change": change,
                                  "from": {k: prev.get(k) for k in ("status", "version", "sha256")},
                                  "to": {k: rec.get(k) for k in ("status", "version", "sha256")}})
    return rec


def mirror(*, max_n: int = 1000, stop_streak: int = 100, min_hits: int = 270, fetch=net.fetch,
           probes_log: Path | None = None, snap_dir: Path | None = None, echo=print) -> dict:
    """Discovery pass. Numbers already resolved (entry or gap) are not fetched again."""
    probes_log = probes_log or config.LOGS / "catalog-probes.jsonl"
    state = probe_state(probes_log)
    hits: set[int] = set()
    errors: list[int] = []
    streak = 0
    fetched = 0
    stopped = "reached max_n"
    for n in range(1, max_n + 1):
        prev = state.get(n)
        if prev and prev["status"] in ("entry", "gap"):
            kind = prev["status"]
        else:
            rec = probe(n, purpose=f"mirror:{n}", fetch=fetch, snap_dir=snap_dir, probes_log=probes_log)
            kind = rec["status"]
            fetched += 1
            if fetched % 25 == 0 or kind == "error":
                echo(f"n={n} {kind} (fetched {fetched}, entries so far {len(hits) + (kind == 'entry')})")
        if kind == "entry":
            hits.add(n)
            streak = 0
        elif kind == "gap":
            streak += 1
        else:
            errors.append(n)
            streak = 0        # an unresolved number is not a gap: the run of gaps starts again after it
        if streak >= stop_streak and len(hits) >= min_hits:
            stopped = f"{stop_streak} consecutive gaps after {len(hits)} entries"
            break
    return {"entries": len(hits), "highest": max(hits) if hits else None, "last_probed": n,
            "fetched_this_run": fetched, "errors": errors, "stopped": stopped}


def refresh(*, past_end: int = 100, fetch=net.fetch, probes_log: Path | None = None,
            snap_dir: Path | None = None, echo=print) -> dict:
    """Re-request every known entry, every gap, and `past_end` numbers past the highest entry."""
    probes_log = probes_log or config.LOGS / "catalog-probes.jsonl"
    state = probe_state(probes_log)
    entries = [n for n, r in state.items() if r["status"] == "entry"]
    top = max(entries) if entries else 0
    targets = sorted(set(state) | set(range(1, top + past_end + 1)))
    for i, n in enumerate(targets, 1):
        probe(n, purpose=f"refresh:{n}", fetch=fetch, snap_dir=snap_dir, probes_log=probes_log)
        if i % 25 == 0:
            echo(f"refreshed {i}/{len(targets)}")
    return {"rechecked": len(targets)}


def import_checkpoint0(src_dir: Path | None = None, *, probes_log: Path | None = None,
                       snap_dir: Path | None = None) -> list[dict]:
    """Move the five checkpoint-0 fetches (flat NNNN.json + NNNN.headers.txt) into the snapshot layout.

    Their HTTP attempts predate logs/fetch.jsonl; the probe log records them with the server's Date
    header and request-id, marked purpose='checkpoint-0'. Originals move to data/raw/api/checkpoint-0/.
    """
    import hashlib

    src_dir = src_dir or config.RAW_API
    probes_log = probes_log or config.LOGS / "catalog-probes.jsonl"
    done = probe_state(probes_log)
    keep = src_dir / "checkpoint-0"
    out = []
    for p in sorted(src_dir.glob("[0-9][0-9][0-9][0-9].json")):
        n = int(p.stem)
        htxt = p.with_name(f"{p.stem}.headers.txt")
        lines = htxt.read_text(encoding="utf-8").splitlines() if htxt.exists() else []
        status = int(lines[0].split()[1]) if lines else 0
        headers = {}
        for ln in lines[1:]:
            if ":" in ln:
                k, v = ln.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        body = p.read_bytes()
        kind, detail, obj = classify(status, body, n)
        ts = parsedate_to_datetime(headers["date"]).strftime("%Y-%m-%dT%H:%M:%SZ") if "date" in headers else None
        rec = {"n": n, "ts": ts, "purpose": "checkpoint-0", "status": kind, "detail": detail, "http": status,
               "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
               "request_id": headers.get("request-id"), "x_conjecture_version": headers.get("x-conjecture-version")}
        if kind == "entry":
            path = save_snapshot(n, body, headers, obj, snap_dir)
            rec.update(version=int(obj["version"]), snapshot=path.name, being_tested=obj.get("being_tested"),
                       published=obj.get("published"))
        if n not in done:
            _append(probes_log, rec)
        keep.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), keep / p.name)
        if htxt.exists():
            shutil.move(str(htxt), keep / htxt.name)
        out.append(rec)
    return out
