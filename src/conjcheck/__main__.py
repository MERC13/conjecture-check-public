"""Command line: python -I -X utf8 -m conjcheck <command> [options]

Commands
  import-checkpoint0   move the five checkpoint-0 fetches into the snapshot layout
  mirror               discovery pass over the catalog (1 request/second)
  refresh              re-check every entry, gap and 100 numbers past the end
  parse                layer-1 parse of every latest snapshot -> data/parsed/ and derived/
  screen               biosafety screen of every parsed entry -> derived/biosafety-screen.json
  leakcheck [--history]  fail if committed or staged files contain 12-word runs of catalog prose
  l2targets            entries the biosafety screen did not skip, with their latest snapshot
  l2check N [N ...]    check layer-2 extractions in data/layer2/extract/ (--all for every file)
  l2derive             write derived/layer2/NNNN.json (no quote text) for checked extractions
  taxa                 resolve layer-2 organism names to NCBI Taxonomy IDs -> derived/taxa.json
  status               counts from the probe log
"""
from __future__ import annotations

import argparse
import json
import sys


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser(prog="conjcheck")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("import-checkpoint0")
    m = sub.add_parser("mirror")
    m.add_argument("--max-n", type=int, default=1000)
    m.add_argument("--stop-streak", type=int, default=100)
    m.add_argument("--min-hits", type=int, default=270)
    r = sub.add_parser("refresh")
    r.add_argument("--past-end", type=int, default=100)
    sub.add_parser("parse")
    sub.add_parser("screen")
    lk = sub.add_parser("leakcheck")
    lk.add_argument("--history", action="store_true", help="also check every file in every commit")
    kc = sub.add_parser("m2keycheck")
    kc.add_argument("--history", action="store_true", help="also check every file in every commit")
    sub.add_parser("l2targets")
    c = sub.add_parser("l2check")
    c.add_argument("numbers", nargs="*", type=int)
    c.add_argument("--all", action="store_true")
    sub.add_parser("l2derive")
    t = sub.add_parser("taxa")
    t.add_argument("--refresh", action="store_true")
    sub.add_parser("status")
    a = ap.parse_args(argv)

    if a.cmd == "m2keycheck":
        from . import m2
        return m2.keycheck_main(["--history"] if a.history else [])
    if a.cmd == "import-checkpoint0":
        from . import mirror
        for rec in mirror.import_checkpoint0():
            print(json.dumps(rec, ensure_ascii=False))
        return 0
    if a.cmd == "mirror":
        from . import mirror
        print(json.dumps(mirror.mirror(max_n=a.max_n, stop_streak=a.stop_streak, min_hits=a.min_hits)))
        return 0
    if a.cmd == "refresh":
        from . import mirror
        print(json.dumps(mirror.refresh(past_end=a.past_end)))
        return 0
    if a.cmd == "status":
        from . import mirror
        bad: list[int] = []
        st = mirror.probe_state(problems=bad)
        kinds: dict[str, list[int]] = {}
        for n, rec in sorted(st.items()):
            kinds.setdefault(rec["status"], []).append(n)
        out = {k: len(v) for k, v in kinds.items()}
        out["highest_entry"] = max(kinds.get("entry", [0]))
        out["gaps_below_highest"] = [n for n in kinds.get("gap", []) if n < out["highest_entry"]]
        out["errors"] = kinds.get("error", [])
        out["last_recheck_failed"] = sorted(n for n, r in st.items() if r.get("last_error"))
        out["malformed_log_lines"] = bad
        print(json.dumps(out))
        return 0
    if a.cmd == "parse":
        from . import pipeline
        return pipeline.parse_all()
    if a.cmd == "screen":
        from . import pipeline
        return pipeline.screen_all()
    if a.cmd == "leakcheck":
        from . import leak
        return leak.main(["--history"] if a.history else [])
    if a.cmd == "l2targets":
        from . import pipeline
        return pipeline.l2_targets()
    if a.cmd == "l2check":
        from . import layer2
        nums = a.numbers or ([int(p.stem) for p in sorted(layer2.EXTRACT.glob("[0-9][0-9][0-9][0-9].json"))]
                             if a.all else [])
        if not nums:
            ap.error("give entry numbers or --all")
        return layer2.main_check(nums)
    if a.cmd == "taxa":
        from . import taxa
        return taxa.main(refresh=a.refresh)
    if a.cmd == "l2derive":
        from . import pipeline
        return pipeline.l2_derive()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
