"""Turn the published pilot evidence into the JSON files the site reads: game, replay, catalog map, method page.

    python -I -X utf8 scripts/build_site_data.py          writes web/public/pilot/
    python -I -X utf8 scripts/build_site_data.py --check  fails if the files on disk differ from a fresh build

Reads only published files: evidence/, logs/runs/ and web/content/claims.json (our plain-language
lines).
Stops if a claim has no evidence file, a quote was not found in the paper it is credited to, a plain-language
line breaks the wording rules, or an altered claim has no record of what was changed.
The 15 audited catalog entries are shown all or none, with title, link, label, cited papers and effort only
(amendments A8 and A11). Entries the biosafety screen holds back are counted, never marked.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
E = ROOT / "evidence" / "pilot"
CONTENT = ROOT / "web" / "content" / "claims.json"
OUT = ROOT / "web" / "public" / "pilot"

ENGINE = {"R1": "Europe PMC", "R2": "PubMed", "R3": "OpenAlex", "R4": "Semantic Scholar"}
RANK = {"close": 3, "related": 2, "unrelated": 1}


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


def one(pattern: str, d: str) -> Path:
    found = sorted((E / d).glob(pattern))
    if len(found) != 1:
        raise SystemExit(f"{d}/{pattern}: expected one file, found {len(found)}")
    return found[0]


def link(ids: list[str]) -> str:
    pick = {i.split(":", 1)[0]: i.split(":", 1)[1] for i in sorted(ids, reverse=True) if ":" in i}
    if "doi" in pick:
        return "https://doi.org/" + pick["doi"]
    if "pmid" in pick:
        return f"https://pubmed.ncbi.nlm.nih.gov/{pick['pmid']}/"
    if "pmcid" in pick:
        return f"https://pmc.ncbi.nlm.nih.gov/articles/{pick['pmcid']}/"
    if "ppr" in pick:
        return f"https://europepmc.org/article/PPR/{pick['ppr']}"
    if "openalex" in pick:
        return "https://openalex.org/" + pick["openalex"]
    return ""


class Works:
    """Papers of one audit. Records that share an identifier are one paper."""

    def __init__(self, meta: dict[str, dict]):
        self.meta, self.by_id, self.rows = meta, {}, []

    def add(self, ids: list[str]) -> int:
        hit = sorted({self.by_id[i] for i in ids if i in self.by_id})
        n = hit[0] if hit else len(self.rows)
        if not hit:
            self.rows.append(set())
        for other in hit[1:]:  # two rows turn out to be one paper: keep the earlier, empty the later
            self.rows[n] |= self.rows[other]
            for i in self.rows[other]:
                self.by_id[i] = n
            self.rows[other] = set()
        self.rows[n] |= set(ids)
        for i in ids:
            self.by_id[i] = n
        return n

    def find(self, work: str) -> int | None:
        return self.by_id.get(work)

    def details(self, n: int) -> dict:
        ids = sorted(self.rows[n])
        m = next((self.meta[i] for i in ids if i in self.meta), None) or {"title": "", "author": "", "journal": "", "year": None}
        return {"t": m["title"], "a": m["author"], "j": m["journal"], "y": m["year"], "u": link(ids)}


def step(rec: dict) -> tuple[str, str, str] | None:
    """(kind, where, text) of a query-log line the replay shows, or None for bookkeeping lines."""
    cmd, route = rec["cmd"], rec.get("route")
    if cmd in ("template", "epmc", "pubmed", "s2") and route in ENGINE:
        return "search", ENGINE[route], rec.get("query") or ""
    if cmd == "accession":
        return "search", "Europe PMC", "papers that mention dataset " + str(rec.get("query") or rec.get("work") or rec.get("accession") or "")
    if cmd == "ref":
        return "ref", "Reference list", "opened a paper from the claim's own reference list"
    if cmd == "open":
        return "open", "", "opened a paper"
    if cmd == "fulltext":
        return "read", "", "read the full text"
    if cmd in ("references", "citations"):
        return "links", "Citations", "papers it cites" if cmd == "references" else "papers that cite it"
    if cmd == "quote-check":
        return "quote", "", "checked a quote against the paper"
    if cmd == "receipt-submit":
        return "done", "", "filed the answer"
    return None


def quotes_of(rating: dict, ri: int, checks: dict, outcomes: list[dict]) -> list[dict]:
    out = []
    for qi, q in enumerate(rating.get("quotes") or [], 1):
        if checks.get((ri, qi)) != "found":
            raise SystemExit("a quote was not found in the paper it is credited to")
        got = {o["slot"]: o["outcome"] for o in outcomes if o["rating_index"] == ri and o["quote_index"] == qi}
        out.append({"q": q["text"], "ok": sorted(s for s, v in got.items() if v == "verified"),
                    "no": sorted(s for s, v in got.items() if v == "not_supported")})
    return out


def audit(item: str, who: str, meta: dict, source_ids: set[str]) -> dict:
    qf, rf = one(f"{item}-{who}.*.jsonl", "queries"), one(f"{item}-{who}.*.json", "receipts")
    recs = [json.loads(x) for x in qf.read_text(encoding="utf-8").splitlines() if x.strip()]
    receipt = load(rf)
    checks = {(c["rating_index"], c["quote_index"]): c["status"] for c in load(E / "verify" / f"{item}-{who}.1.json")["checks"]}
    outcomes = load(E / "outcomes" / f"{item}-{who}.1.json")
    works = Works(meta)
    t0 = datetime.fromisoformat(recs[0]["ts"])
    steps = []
    for rec in recs:
        s = step(rec)
        if s is None or (rec["cmd"] == "receipt-submit" and rec.get("errors")):
            continue
        kind, where, text = s
        hits = [works.add(h["ids"]) for h in rec.get("hits") or []]
        status = str(rec.get("status"))
        fail = "" if status.startswith("2") else ("rate limited" if status == "429" else "no answer")
        target = None
        if kind in ("ref", "open", "read", "quote", "links") and rec.get("work") and rec["work"] != "withheld":
            target = works.find(rec["work"])
            if target is None and (rec.get("opened") or kind == "quote"):
                target = works.add((rec.get("opened") or rec.get("result") or {}).get("ids") or [rec["work"]])
        steps.append({"s": round((datetime.fromisoformat(rec["ts"]) - t0).total_seconds()), "k": kind, "w": where, "x": text,
                      "h": hits, "o": target, "f": fail, "n": rec.get("n_total")})
    rated: dict[int, dict] = {}
    for ri, r in enumerate(receipt["ratings"]):
        n = works.find(r["work"])
        if n is None:
            n = works.find(r.get("version") or "")
        if n is None:
            continue  # the placeholder of a work the screen withheld
        row = {"r": r["rating"], "slots": r.get("slots") or {}, "quotes": quotes_of(r, ri, checks, outcomes)}
        if n not in rated or RANK[row["r"]] > RANK[rated[n]["r"]]:
            rated[n] = row
    # number papers in the order they first appear, so wells fill in reading order
    order: list[int] = []
    for s in steps:
        for n in [works.by_id[next(iter(works.rows[h]))] if works.rows[h] else h for h in s["h"]] + ([s["o"]] if s["o"] is not None else []):
            if works.rows[n] and n not in order:
                order.append(n)
    merged = {old: works.by_id[next(iter(ids))] if ids else None for old, ids in enumerate(works.rows)}
    for old, ids in enumerate(works.rows):  # rows emptied by a merge point at the row that absorbed them
        if merged[old] is None:
            merged[old] = -1
    pos = {n: i for i, n in enumerate(order)}
    papers = []
    for n in order:
        d = works.details(n)
        if n in rated:
            d["rate"] = rated[n]
        if works.rows[n] & source_ids:
            d["src"] = 1
        papers.append(d)
    for s in steps:
        s["h"] = sorted({pos[merged[h]] for h in s["h"] if merged.get(h) in pos})
        s["o"] = pos.get(merged.get(s["o"])) if s["o"] is not None else None
        for k in [k for k in ("w", "f", "n", "o") if s[k] in ("", None)] + (["h"] if not s["h"] else []):
            del s[k]
    # nothing is listed under a row that vanished in a merge
    e = receipt["effort"]
    return {"label": receipt["label"], "seconds": steps[-1]["s"], "searches": sum(s["k"] == "search" for s in steps),
            "refused": sum(s["k"] == "search" and "f" in s for s in steps), "listed": len(papers), "opened": e["works_opened"],
            "removed": sum(int(r.get("hits_removed") or 0) for r in recs), "steps": steps, "papers": papers,
            "files": [f"evidence/pilot/queries/{qf.name}", f"evidence/pilot/receipts/{rf.name}",
                      f"evidence/pilot/verify/{item}-{who}.1.json", f"evidence/pilot/outcomes/{item}-{who}.1.json"]}


def named_change(a: dict, slot: str) -> bool:
    """True if this auditor rated the altered paper and marked the changed detail, and only it, as not matching."""
    miss = {"taxon": {"different"}, "direction": {"opposite"}}[slot]
    for p in a["papers"]:
        if p.get("src") and p.get("rate", {}).get("r") == "related":
            sl = p["rate"]["slots"]
            return sl.get(slot) in miss and all(v not in ("different", "opposite") for s, v in sl.items() if s != slot)
    return False


def best_quote(audits: dict[str, dict], prefer: tuple[str, ...]) -> dict | None:
    """The quote from the source paper that a second agent confirmed on the most points."""
    best, score = None, (0, 0)
    for who, a in audits.items():
        for p in a["papers"]:
            if p.get("src") and "rate" in p:
                for q in p["rate"]["quotes"]:
                    s = (sum(x in prefer for x in q["ok"]) * 2 + len(q["ok"]) - 2 * len(q["no"]), len(q["q"]))
                    if q["ok"] and s > score:
                        best, score = {"text": q["q"], "confirms": q["ok"], "file": a["files"][1]}, s
    return best


CATALOG_LINK = "https://conjectures.claude.com/c/"


def entry(k: str, v: dict, res: dict, meta: dict) -> dict:
    """One audited catalog entry: what both auditors rated related, and what is left on confirmed quotes only."""
    from conjcheck import m2, m2score
    item = load(E / "items" / f"{k}.json")
    works, rows, strict, effort, files = Works(meta), [], [], {}, []
    for w in "AB":
        a = audit(k, w, meta, set())
        effort[w] = a
        files += a["files"]
        for line in one(f"{k}-{w}.*.jsonl", "queries").read_text(encoding="utf-8").splitlines():
            rec = json.loads(line)
            for h in rec.get("hits") or []:
                works.add(h["ids"])
            for x in (rec.get("opened"), rec.get("result")):
                if isinstance(x, dict) and x.get("ids"):
                    works.add(x["ids"])
    for w in "AB":
        outs = load(E / "outcomes" / f"{k}-{w}.1.json")
        checks = {(c["rating_index"], c["quote_index"]): c["status"] for c in load(E / "verify" / f"{k}-{w}.1.json")["checks"]}
        kept = []
        for i, r in enumerate(load(one(f"{k}-{w}.*.json", "receipts"))["ratings"]):
            left = m2score.verified_rating(r, m2score.outs_for(outs, i), item)
            kept.append(left)
            if r["rating"] == "unrelated":
                continue
            ids = [i for i in (r["work"], r.get("version")) if i]
            for x in ids:
                works.add([x])
            rows.append({"ids": ids, "who": "AB".index(w), "holds": left != "unrelated", "slots": r["slots"], "quotes": quotes_of(r, i, checks, outs)})
        strict.append(m2.label_of(kept))
    if "close" in (res["label"], *strict):
        raise SystemExit(f"{k}: a catalog entry has a match; the map has no wording for that yet")
    holds = sum(x == "related" for x in strict)
    status = "none" if res["label"] == "unrelated" else ("unsupported", "split", "related")[holds]
    papers: dict[int, dict] = {}
    for r in sorted(rows, key=lambda r: (not r["holds"], -sum(len(q["ok"]) - len(q["no"]) for q in r["quotes"]))):
        n = works.find(r["ids"][0])
        if n in papers:
            papers[n]["by"] = sorted({*papers[n]["by"], r["who"]})
            continue
        d = works.details(n)
        if not d["t"]:
            raise SystemExit(f"{k}: no citation details for a paper it shows")
        papers[n] = {**d, "holds": r["holds"], "by": [r["who"]], "slots": r["slots"], "quotes": r["quotes"]}
    third = [f"evidence/pilot/receipts/{one(f'{k}-J.*.json', 'receipts').name}"] if res["adjudicated"] else []
    return {"n": v["entry"], "status": status, "third": bool(third), "papers": list(papers.values()),
            **{name: [effort[w][name] for w in "AB"] for name in ("searches", "listed", "opened", "seconds")},
            "files": ["evidence/pilot/results.json", f"evidence/pilot/items/{k}.json", *files, *third]}


def catalog(key: dict, results: dict) -> dict:
    meta = {i: w for w in load(E / "works-entries.json")["works"] for i in w["ids"]}
    listed = load(ROOT / "evidence" / "catalog.json")  # written by scripts/make_public.py --catalog
    audited = sorted((entry(k, v, results[k], meta) for k, v in key.items() if v["kind"] == "real"), key=lambda x: x["n"])
    score = load(ROOT / "logs" / "runs" / "m2-score.json")
    want = score["exploratory_not_prespecified"]["labels_using_verified_quotes_only"]
    got = {s: sum(x["status"] == s for x in audited) for s in ("related", "split", "unsupported", "none")}
    if got != {"related": want["real_related"]["still_related"], "split": want["real_related"]["one_auditor_only"],
               "unsupported": want["real_related"]["drops_to_unrelated"], "none": want["real_unrelated"]["still_unrelated"]}:
        raise SystemExit(f"the map's result groups differ from the recorded ones: {got}")
    return {"link": CATALOG_LINK, "heldBack": listed["held_back"], "groups": got, "entries": listed["entries"], "audited": audited}


def method(rounds: list[dict], cat: dict, results: dict) -> dict:
    """Every figure on the method page, from the run logs."""
    s, run = load(ROOT / "logs" / "runs" / "m2-score.json"), load(ROOT / "logs" / "runs" / "m2-scored-runs.json")
    spot = load(ROOT / "logs" / "runs" / "m2-section-5-3-round-2.json")["main"]
    draw = next(d for d in map(json.loads, (E / "draw.jsonl").read_text(encoding="utf-8").splitlines()) if d["event"] == "real")
    x, m, eff = s["exploratory_not_prespecified"], s["summary"], s["extras"]["effort"]
    routes = m["route_status"]
    # the two searching agents only: the third agents' quote checks are in the recorded total but not in evidence/pilot/
    scored = [f"{k}-{w}.1.json" for k in results for w in "AB" if results[k]["kind"] != "practice"]
    quotes = [c["status"] for f in scored for c in load(E / "verify" / f)["checks"]]
    points = [o["outcome"] for f in scored for o in load(E / "outcomes" / f)]
    if (len(quotes), quotes.count("found")) != (run["quotes"]["auditors"]["checked"], run["quotes"]["auditors"]["found"]):
        raise SystemExit("the quote counts differ from the recorded ones")
    memory = [int(p) for t in s["recognition"]["controls_recognised"].values() for p in t.split(" of ")]
    return {"items": run["items"], "published": sum(not r["altered"] for r in rounds), "altered": sum(r["altered"] for r in rounds), "entries": len(cat["audited"]),
            "publishedFound": sum(r["agentsRight"] for r in rounds if not r["altered"]),
            "entryRelated": m["real_labels"]["related"], "entryNone": m["real_labels"]["unrelated"], "groups": cat["groups"],
            "searches": round(eff["median_searches"]), "listed": round(eff["median_works_listed"]), "opened": round(eff["median_works_opened"]),
            "quotes": len(quotes), "quotesFound": quotes.count("found"),
            "checks": len(points), "supported": points.count("verified"), "notSupported": points.count("not_supported"), "unsettled": points.count("unverified"),
            "third": run["adjudicated"], "audits": eff["audits"], "refused": routes["R4:rate_limited"],
            "easy": x["controls_listed_by_scripted_templates"]["either_auditor"], "recognised": sum(memory[::2]),
            "unrecognisedFound": int(s["recognition"]["primary_recall_not_recognised"].split(" of ")[0]), "spotted": spot["pooled_correct"], "spottedOf": spot["pooled_of"],
            "eligible": draw["eligible"], "swapped": draw["replaced"], "catalog": len(cat["entries"]), "heldBack": cat["heldBack"],
            "files": ["logs/runs/m2-score.json", "logs/runs/m2-scored-runs.json", "logs/runs/m2-section-5-3-round-2.json", "evidence/pilot/draw.jsonl",
                      "evidence/pilot/verify", "evidence/pilot/outcomes"]}


def build() -> dict[str, str]:
    from conjcheck import m2
    key, results = load(E / "key.json"), load(E / "results.json")
    changes, content = load(E / "changes.json"), load(CONTENT)["claims"]
    meta = {i: w for w in load(E / "works.json")["works"] for i in w["ids"]}
    files, rounds, longest = {}, [], 0
    written = [k for k, v in sorted(key.items()) if v["kind"] in ("control", "negative")]
    if sorted(content) != written:
        raise SystemExit("web/content/claims.json does not cover exactly the written test claims")
    for k in written:
        c, v = content[k], key[k]
        altered = v["kind"] == "negative"
        ours = [c["plain"], *(c.get("change") or {}).values()]
        bad = [w for t in ours for w in m2.lint(t)]
        if bad:
            raise SystemExit(f"{k}: wording rule: {bad}")
        if altered != ("change" in c) or altered != (k in changes):
            raise SystemExit(f"{k}: an altered claim needs a change record, and only an altered claim")
        item = load(E / "items" / f"{k}.json")
        if item.get("synthetic") is not True:
            raise SystemExit(f"{k}: not marked as a test statement")
        ids = set(v["versions"]["ids"])
        runs = {w: audit(k, w, meta, ids) for w in "AB"}
        longest = max(longest, *(runs[w]["seconds"] for w in "AB"))
        src = next((d for i in sorted(ids) if (d := meta.get(i))), None)
        if not src:
            raise SystemExit(f"{k}: no citation details for the source paper")
        res = results[k]
        found = bool(res["eval"]["primary"]) if not altered else None
        judge = [f"evidence/pilot/receipts/{one(f'{k}-J.*.json', 'receipts').name}"] if res["adjudicated"] else []
        rounds.append({"id": k, "plain": c["plain"], "claim": item["item"]["claim"], "altered": altered,
                       "change": c.get("change"), "source": {"t": src["title"], "a": src["author"], "j": src["journal"], "y": src["year"], "u": link(sorted(ids))},
                       "quote": best_quote(runs, ("direction",) if altered else ("phenomenon", "direction")),
                       "final": res["label"], "agentsRight": found if not altered else res["label"] != "close",
                       "third": bool(res["adjudicated"]), "auditors": [runs["A"]["label"], runs["B"]["label"]],
                       "foundOriginal": [any(p.get("src") and "rate" in p for p in runs[w]["papers"]) for w in "AB"],
                       "namedChange": [named_change(runs[w], v["change"]) for w in "AB"] if altered else None,
                       "searches": [runs[w]["searches"] for w in "AB"], "listed": [runs[w]["listed"] for w in "AB"],
                       "files": [f"evidence/pilot/items/{k}.json", "evidence/pilot/key.json", *(["evidence/pilot/changes.json"] if altered else []), *judge]})
        files[f"replay/{k}.json"] = json.dumps({"id": k, "A": runs["A"], "B": runs["B"]}, ensure_ascii=False, separators=(",", ":")) + "\n"
    score = load(ROOT / "logs" / "runs" / "m2-score.json")["summary"]
    ctl, alt = [r for r in rounds if not r["altered"]], [r for r in rounds if r["altered"]]
    stats = {"published": len(ctl), "publishedFound": sum(r["agentsRight"] for r in ctl), "altered": len(alt),
             "alteredCalledClose": sum(not r["agentsRight"] for r in alt),
             "foundLow": score["controls"]["primary"]["lo"], "foundHigh": score["controls"]["primary"]["hi"], "alteredHigh": score["negatives"]["wilson"][1], "longestMinutes": round(longest / 60),
             "alteredDetailNamed": sum(all(r["namedChange"]) for r in alt),
             "alteredOriginalFound": sum(any(r["foundOriginal"]) for r in alt), "file": "logs/runs/m2-score.json"}
    want = (score["controls"]["primary"]["k"], score["controls"]["primary"]["n"])
    if (stats["publishedFound"], stats["published"]) != want or stats["alteredCalledClose"] != score["negatives"]["close"]:
        raise SystemExit("the site's counts differ from the scored result")
    cat = catalog(key, results)
    how = method(rounds, cat, results)
    named = {f for x in cat["audited"] for f in x["files"]} | set(how["files"]) | {f for r in rounds for f in r["files"]} | {stats["file"]} | {r["quote"]["file"] for r in rounds if r["quote"]} \
        | {f for n, t in files.items() for w in "AB" for f in json.loads(t)[w]["files"]}
    gone = sorted(f for f in named if not (ROOT / f).exists())
    if gone:
        raise SystemExit(f"evidence files named on the site are missing: {gone[:5]}")
    files["claims.json"] = json.dumps({"stats": stats, "claims": rounds}, ensure_ascii=False, indent=1) + "\n"
    files["catalog.json"] = json.dumps(cat, ensure_ascii=False, indent=1) + "\n"
    files["method.json"] = json.dumps(how, ensure_ascii=False, indent=1) + "\n"
    return files


def main() -> None:
    files = build()
    if "--check" in sys.argv:
        diff = [n for n, t in files.items() if not (OUT / n).exists() or (OUT / n).read_text(encoding="utf-8") != t]
        diff += [p.relative_to(OUT).as_posix() for p in OUT.rglob("*.json") if p.relative_to(OUT).as_posix() not in files]
        print(json.dumps({"ok": not diff, "files": len(files), "differ": diff[:10]}))
        sys.exit(bool(diff))
    for n, t in files.items():
        f = OUT / n
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(t, encoding="utf-8", newline="\n")
    print(json.dumps({"files": len(files), "bytes": sum(len(t.encode()) for t in files.values()), "stats": json.loads(files["claims.json"])["stats"]}))


if __name__ == "__main__":
    main()
