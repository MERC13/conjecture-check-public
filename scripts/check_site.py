"""Checks on the built site (run after `npm run build` in web/).

    python -I -X utf8 scripts/check_site.py

  - our own words follow the project's wording rules: the text of the built pages and every phrase in the
    components (paper titles, catalog titles, quotes and search queries come from data files and are exempt);
  - no page loads anything from another server, and every page's prefetch files have the names the browser asks for;
  - the data files on disk are what the evidence produces.
"""
from __future__ import annotations

import html
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))


def phrases(tsx: str) -> list[str]:
    """Text a visitor can read: JSX text, and string literals with a space in them."""
    tsx = re.sub(r"/\*.*?\*/|^\s*//.*?$", "", tsx, flags=re.S | re.M)
    out = re.findall(r">([^<>{}=;]*[A-Za-z]{2}[^<>{}=;]*)<", tsx)
    out += [m for q in re.findall(r"\"([^\"\n]*)\"|`([^`]*)`", tsx) for m in q if " " in m]
    return [re.sub(r"\s+", " ", html.unescape(x)).strip() for x in out if x.strip()]


def theirs() -> list[str]:
    """Every catalog title, paper title and quote the map can show, longest first."""
    c = json.loads((ROOT / "web" / "public" / "pilot" / "catalog.json").read_text(encoding="utf-8"))
    out = {e["t"] for e in c["entries"]}
    for a in c["audited"]:
        for p in a["papers"]:
            out |= {p["t"], p["j"], *(q["q"] for q in p["quotes"])}
    return sorted({re.sub(r"\s+", " ", x) for x in out if x}, key=len, reverse=True)


def main() -> int:
    from conjcheck import m2
    problems = []
    src = ROOT / "web" / "src"
    for f in sorted(src.rglob("*.tsx")) + [src / "catalog" / "catalog.ts", src / "odds" / "odds.ts"]:
        for p in phrases(f.read_text(encoding="utf-8")):
            if m2.lint(p):
                problems.append(f"{f.name}: {m2.lint(p)} in: {p[:80]}")
    pages = sorted((ROOT / "web" / "out").rglob("*.html"))
    if not pages:
        problems.append("no built pages: run npm run build in web/")
    exempt = theirs()
    problems += [f"prefetch files in a folder, use npm run build: {d.name}" for d in (ROOT / "web" / "out").rglob("__next.*") if d.is_dir()]
    for f in pages:
        raw = f.read_text(encoding="utf-8")
        text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<(script|style)\b.*?</\1>", " ", raw, flags=re.S)))
        text = re.sub(r"\s+", " ", text)
        for x in exempt:
            text = text.replace(x, " ")
        if m2.lint(text):
            problems.append(f"{f.relative_to(ROOT / 'web' / 'out')}: {m2.lint(text)}")
        loads = re.findall(r"<(?:script|link|img|iframe)[^>]+(?:src|href)=\"(https?:)?//", raw)
        if loads:
            problems.append(f"{f.name}: loads {len(loads)} file(s) from another server")
    for f in sorted((ROOT / "web" / "out").rglob("*.css")):
        if re.search(r"url\([\"']?(https?:)?//", f.read_text(encoding="utf-8")):
            problems.append(f"{f.name}: loads from another server")
    r = subprocess.run([sys.executable, "-I", "-X", "utf8", str(ROOT / "scripts" / "build_site_data.py"), "--check"], capture_output=True, text=True)
    if r.returncode:
        problems.append("site data differs from a fresh build: " + (r.stdout + r.stderr).strip()[:300])
    print(json.dumps({"ok": not problems, "pages": len(pages), "problems": problems}))
    return bool(problems)


if __name__ == "__main__":
    sys.exit(main())
