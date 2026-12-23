"""Resolve organism names from layer 2 to NCBI Taxonomy IDs (E-utilities, free, 0.4 s spacing).

For each distinct name:
  1. esearch db=taxonomy term="<name>"[Scientific Name]  (exact scientific name)
  2. if no hit: esearch term="<name>"                      (all names, including synonyms)
  3. esummary for the ID(s) found: scientific name, rank, division.
A name with several hits is recorded as ambiguous, with every candidate; nothing is guessed.
A single hit found only through the all-names search is "resolved_via_other_name" and keeps its
taxid as a candidate to check, not as a resolution. Placeholder clade names (GTDB names such as
UBA5704) usually have no NCBI record: "not_found". A failed or error response is "error" and is
never cached, so the next run asks again. derived/taxa.json is rewritten after every name.

Output: derived/taxa.json (names and IDs are facts, not catalog prose). Responses are not stored;
every request is in logs/fetch.jsonl with its SHA-256.
"""
from __future__ import annotations

import json
import os
import urllib.parse

from . import config, net

EUTILS = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
OUT = config.DERIVED / "taxa.json"


class LookupError_(RuntimeError):
    pass


def _get(path: str, **params) -> dict:
    url = EUTILS + path + "?" + urllib.parse.urlencode(params | {"retmode": "json"})
    r = net.fetch(url, purpose="taxonomy")
    if r.status != 200 or r.error:
        raise LookupError_(f"HTTP {r.status} for {path}: {r.error}")
    try:
        body = json.loads(r.body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise LookupError_(f"{path}: body is not JSON ({e})") from None
    if not isinstance(body, dict) or "error" in body:
        raise LookupError_(f"{path}: error response")
    return body


def resolve(name: str) -> dict:
    out = {"name": name, "status": "not_found", "query": None, "ids": [], "candidates": []}
    clean = name.replace('"', " ").strip()
    if not clean:
        out["status"] = "error"
        out["error"] = "empty name"
        return out
    try:
        for q in (f'"{clean}"[Scientific Name]', f'"{clean}"'):
            er = _get("esearch.fcgi", db="taxonomy", term=q).get("esearchresult")
            if not isinstance(er, dict) or er.get("ERROR"):
                raise LookupError_("esearch error")
            ids = er.get("idlist", [])
            if ids:
                out["query"], out["ids"] = q, ids
                break
        if not out["ids"]:
            return out
        summ = _get("esummary.fcgi", db="taxonomy", id=",".join(out["ids"][:20])).get("result")
        if not isinstance(summ, dict):
            raise LookupError_("esummary without result")
    except LookupError_ as e:
        return {"name": name, "status": "error", "error": str(e)[:200], "query": out["query"], "ids": [], "candidates": []}
    for i in out["ids"][:20]:
        s = summ.get(i) if isinstance(summ.get(i), dict) else {}
        if s.get("error") or not s.get("scientificname"):
            continue
        out["candidates"].append({"taxid": int(i), "scientific_name": s.get("scientificname"),
                                  "rank": s.get("rank"), "division": s.get("division")})
    exact = [c for c in out["candidates"] if (c["scientific_name"] or "").lower() == clean.lower()]
    if not out["candidates"]:
        out["status"] = "not_found"
    elif len(exact) == 1:
        out["status"] = "resolved"
        out["candidates"] = exact + [c for c in out["candidates"] if c is not exact[0]]
        out["taxid"] = exact[0]["taxid"]
    elif len(out["candidates"]) == 1:
        out["status"] = "resolved_via_other_name"     # a candidate to check, not a resolution
    else:
        out["status"] = "ambiguous"
    return out


def names_from_layer2() -> tuple[dict[str, list[dict]], list[int]]:
    """Names from extractions the current biosafety screen allows and the checker accepts, and the
    numbers of extract files left out."""
    from . import layer2, pipeline

    allowed, refused, problems = pipeline.l2_files_allowed()
    if problems:
        raise RuntimeError("biosafety screen is stale; run `conjcheck screen` first")
    names: dict[str, list[dict]] = {}
    left_out = list(refused)
    for n in allowed:
        chk = layer2.check_file(n, write=False)
        if chk["schema_errors"]:
            left_out.append(n)
            continue
        rec = json.loads((layer2.EXTRACT / f"{n:04d}.json").read_text(encoding="utf-8-sig"))
        passed = {x["path"] for x in chk["items"] if x["ok"]}
        if rec.get("claim") and "claim.taxon" in passed:
            names.setdefault(rec["claim"]["taxon"]["name"].strip(), []).append({"entry": n, "as": "claim_taxon"})
        for i, o in enumerate(rec.get("organisms", [])):
            if f"organisms[{i}]" in passed:
                names.setdefault(o["name"].strip(), []).append({"entry": n, "as": o["role"]})
    return names, sorted(left_out)


def _save(out: dict) -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    tmp = OUT.with_name(OUT.name + ".tmp")
    tmp.write_text(json.dumps({"source": "NCBI Taxonomy via E-utilities", "names": out}, ensure_ascii=False,
                              indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, OUT)


def main(refresh: bool = False) -> int:
    old = json.loads(OUT.read_text(encoding="utf-8")) if OUT.exists() else {"names": {}}
    names, left_out = names_from_layer2()
    done = {} if refresh else {k: v for k, v in old["names"].items() if v.get("status") != "error"}
    out = {}
    for name in sorted(names):
        rec = done.get(name) or resolve(name)
        rec["used_by"] = names[name]
        out[name] = rec
        _save(out)                       # every finished lookup is kept even if a later one fails
    _save(out)
    from collections import Counter
    print(json.dumps({"names": len(out), "status": dict(Counter(r["status"] for r in out.values())),
                      "extract_files_left_out": left_out}))
    return 0 if not any(r["status"] == "error" for r in out.values()) else 1
