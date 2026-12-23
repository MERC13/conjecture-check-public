"""Leak check: no committed file may carry a run of 12 or more words of catalog prose (D13).

What counts as catalog prose: every block's heading and markdown, in every snapshot we hold, after the
shared normaliser (markdown emphasis, citation markers and tags removed; quotes folded; lower case).
Titles are exempt, because the site shows them; a 12-word run that also occurs in a title is not
counted. Runs made mostly of identifiers (a list of SRA runs, say) are not prose and are not counted
either: a run counts if at least 9 of its 12 tokens are plain words or plain numbers, and at least 6
are plain words. A decimal such as 2.4 is one token.

What counts as committed: every file git tracks, both as it is in the working tree and as it is
staged in the index (what `git commit` would record), plus every untracked file git would add (not
ignored). `--history` also checks every file in every commit. Each text is checked as written; when
it parses as JSON (or JSON lines) its decoded string values are checked too, and when it holds
backslash escapes (\\n, \\u00e9, \\") an unescaped copy is checked, so escaping cannot hide a match.
Files are read as UTF-8, UTF-16 (BOM) or cp1252; a file that cannot be read as text is reported as
unreadable and makes the check fail.

The report names the file, the line, the entry and block the run came from, but never prints the
run itself: the terminal is fine, but report files get committed.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from . import config, textnorm

RUN = 12
MIN_WORDS = 9
MIN_PLAIN = 6
WORD_RE = re.compile(r"[^\W_]+(?:[.,'][^\W_]+)*")       # 2.4 and 1,000 are one token each
PLAIN_RE = re.compile(r"[a-z]+(?:'[a-z]+)*")
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
SKIP_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".pdf", ".zip", ".gz", ".ico", ".woff", ".woff2", ".pyc"}


def tokens(text: str) -> list[str]:
    return WORD_RE.findall(textnorm.canon(text, fold=True).lower())


def _runs(toks: list[str]):
    for i in range(len(toks) - RUN + 1):
        win = toks[i:i + RUN]
        plain = sum(1 for t in win if PLAIN_RE.fullmatch(t))
        nums = sum(1 for t in win if NUM_RE.fullmatch(t))
        if plain + nums >= MIN_WORDS and plain >= MIN_PLAIN:
            yield i, " ".join(win)


def prose_index(snapshot_paths: list[Path]) -> dict[str, tuple[int, int | None]]:
    """12-word run -> (entry number, block index) for every run in every block; title runs removed."""
    idx: dict[str, tuple[int, int | None]] = {}
    title_runs: set[str] = set()
    for p in snapshot_paths:
        raw = json.loads(p.read_bytes().decode("utf-8"))
        n = int(raw["number"])
        title_runs.update(r for _, r in _runs(tokens(raw.get("title") or "")))
        for bi, b in enumerate(raw.get("blocks", [])):
            for field in ("heading", "markdown"):
                for _, r in _runs(tokens(b.get(field) or "")):
                    idx.setdefault(r, (n, bi))
        if raw.get("change_note"):
            for _, r in _runs(tokens(raw["change_note"])):
                idx.setdefault(r, (n, None))
    for r in title_runs:
        idx.pop(r, None)
    return idx


def _git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True, check=True).stdout


def committed_files(root: Path) -> list[Path]:
    out = _git(root, "ls-files", "-z", "--cached", "--others", "--exclude-standard").decode("utf-8")
    return sorted({root / f for f in out.split("\0") if f and (root / f).is_file()})


def _cat_blobs(root: Path, specs: list[str]) -> dict[str, bytes]:
    """Object contents by spec (":path" for the index, or a blob id), via one cat-file --batch."""
    if not specs:
        return {}
    out = _git(root, "cat-file", "--batch", stdin=("\n".join(specs) + "\n").encode("utf-8"))
    res, pos = {}, 0
    for spec in specs:
        nl = out.index(b"\n", pos)
        head = out[pos:nl].split()
        pos = nl + 1
        if len(head) == 3:                     # "<oid> <type> <size>", then the content: skip any type
            size = int(head[2])
            if head[1] == b"blob":
                res[spec] = out[pos:pos + size]
            pos += size + 1
    return res


def sources(root: Path, history: bool = False):
    """(name, bytes) for everything a commit would carry: working-tree files git would add, the
    staged copy of each tracked file where it differs, and with history=True every blob ever
    committed."""
    files = committed_files(root)
    for f in files:
        yield str(f.relative_to(root)), f.read_bytes()
    tracked = [x for x in _git(root, "ls-files", "-z", "--cached").decode("utf-8").split("\0") if x]
    staged = _cat_blobs(root, [":" + t for t in tracked])
    for t in tracked:
        data = staged.get(":" + t)
        wt = root / t
        if data is not None and (not wt.is_file() or wt.read_bytes() != data):
            yield f"{t} (staged)", data
    if history:
        objs = [ln.split(" ", 1) for ln in _git(root, "rev-list", "--objects", "--all").decode("utf-8").splitlines()]
        named = {o[0]: (o[1] if len(o) > 1 else o[0]) for o in objs}
        for oid, data in _cat_blobs(root, list(named)).items():
            yield f"{named[oid]} (history {oid[:10]})", data


def _json_strings(obj):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            yield k
            yield from _json_strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _json_strings(v)


def _decode(data: bytes) -> str | None:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\0" in data[:4096]:
        # BOM-less UTF-16: text in a Latin script has a zero in most high bytes, and decodes to
        # printable characters; anything else with NULs is binary
        for enc, high in (("utf-16-le", data[1:4096:2]), ("utf-16-be", data[0:4096:2])):
            if high.count(0) < 0.3 * max(1, len(high)):
                continue
            try:
                t = data.decode(enc)
            except UnicodeDecodeError:
                continue
            head = t[:2048]
            if sum(ch.isprintable() or ch in "\n\r\t" for ch in head) >= 0.95 * len(head):
                return t
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return data.decode("cp1252")
        except UnicodeDecodeError:
            return None


_MARKER = re.compile(r" \((?:staged|history [0-9a-f]{10})\)$")
_ESC_RE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|([nrt\"\\/]))")


def _unescape(text: str) -> str:
    return _ESC_RE.sub(lambda m: chr(int(m.group(1), 16)) if m.group(1)
                       else {"n": "\n", "r": " ", "t": " "}.get(m.group(2), m.group(2)), text)


def _views(text: str) -> list[tuple[str, str]]:
    """(label, text) views of one text. Line numbers are reported for the raw view only."""
    views = [("raw", text)]
    strings = []
    try:
        strings = list(_json_strings(json.loads(text)))
    except (json.JSONDecodeError, RecursionError):
        for ln in text.splitlines():
            if ln.strip()[:1] in ("{", "["):
                try:
                    strings.extend(_json_strings(json.loads(ln)))
                except (json.JSONDecodeError, RecursionError):
                    pass
    if strings:
        views.append(("json-strings", "\n".join(strings)))
    if _ESC_RE.search(text):
        views.append(("unescaped", _unescape(text)))
    return views


def _texts(path: Path) -> list[tuple[str, str]] | None:
    """Views of one file, or None if it cannot be read as text."""
    t = _decode(path.read_bytes())
    return None if t is None else _views(t)


def scan_text(text: str, idx: dict) -> list[dict]:
    hits = []
    # tokens with line numbers: tokenise line by line but keep runs across lines
    toks, lines = [], []
    for ln, line in enumerate(text.splitlines(), 1):
        t = tokens(line)
        toks.extend(t)
        lines.extend([ln] * len(t))
    last_end = -1
    for i, r in _runs(toks):
        if r in idx and i > last_end:          # one report per overlapping stretch
            n, bi = idx[r]
            hits.append({"line": lines[i], "entry": n, "block": bi})
            last_end = i + RUN - 1
    return hits


def _snapshots() -> list[Path]:
    return [p for p in sorted(config.SNAPSHOTS.glob("[0-9][0-9][0-9][0-9].v*.json"))
            if not p.name.endswith(".headers.json")]


def check_sources(srcs, idx: dict) -> tuple[list[dict], list[str], int]:
    """(hits, unreadable names, sources checked) for an iterable of (name, bytes)."""
    found, unreadable, n = [], [], 0
    for name, data in srcs:
        n += 1
        if Path(_MARKER.sub("", name)).suffix.lower() in SKIP_SUFFIXES:
            continue
        text = _decode(data)
        if text is None:
            unreadable.append(name)
            continue
        for label, view in _views(text):
            for h in scan_text(view, idx):
                found.append({"file": name, "view": label, **h})
    return found, unreadable, n


def check(root: Path | None = None, snapshots: list[Path] | None = None,
          files: list[Path] | None = None) -> list[dict]:
    """Hits in the given working-tree files (default: every file git would commit). Unreadable
    files are reported as hits with view 'unreadable'."""
    root = root or config.ROOT
    snaps = [p for p in (snapshots if snapshots is not None else _snapshots()) if not p.name.endswith(".headers.json")]
    files = files if files is not None else committed_files(root)
    srcs = ((str(f.relative_to(root)) if f.is_relative_to(root) else str(f), f.read_bytes()) for f in files)
    found, unreadable, _ = check_sources(srcs, prose_index(snaps))
    return found + [{"file": u, "view": "unreadable"} for u in unreadable]


def main(argv: list[str] | None = None) -> int:
    history = "--history" in (argv if argv is not None else sys.argv[1:])
    snaps = _snapshots()
    if not snaps:
        print(json.dumps({"ok": False, "error": "no snapshots: nothing to compare against"}))
        return 2
    found, unreadable, n = check_sources(sources(config.ROOT, history=history), prose_index(snaps))
    ok = not found and not unreadable
    print(json.dumps({"ok": ok, "snapshots": len(snaps), "sources_checked": n, "history": history,
                      "run_words": RUN, "min_plain_or_number": MIN_WORDS, "min_plain_words": MIN_PLAIN,
                      "hits": found[:200], "hit_count": len(found), "unreadable": unreadable},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
