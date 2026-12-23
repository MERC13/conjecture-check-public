"""Project paths and local settings.

The contact email and any API keys are read only from the gitignored `.env` file at the repo root.
They are never written to logs (see http.scrub_url) and never sent to the catalog host.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data"              # catalog copy: gitignored
RAW_API = DATA / "raw" / "api"
SNAPSHOTS = RAW_API / "snapshots"
PARSED = DATA / "parsed"
LAYER2 = DATA / "layer2"
LOGS = ROOT / "logs"              # committed, secrets scrubbed
STATE = ROOT / "state"            # gitignored: locks and rate-limit stamps
DERIVED = ROOT / "derived"        # committed: our own data, no catalog prose
SCREEN = ROOT / "screen"          # committed: biosafety list and its sources

USER_AGENT = "generic-research-client/0.1"
CATALOG_HOST = "api.anthropic.com"
CATALOG_URL = "https://api.anthropic.com/v1/conjectures/{n}"


def load_env(path: Path | None = None) -> dict[str, str]:
    """Parse KEY=VALUE lines from .env. Missing file -> empty dict."""
    p = path or ROOT / ".env"
    out: dict[str, str] = {}
    if not p.exists():
        return out
    for line in p.read_text(encoding="utf-8-sig").splitlines():   # -sig: PowerShell writes a BOM
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        out[k.strip()] = v.strip().strip('"').strip("'")
    return out
