# Pilot evidence

What the agents did on the 40 scored items (P01 to P40) and 3 practice items (X01 to X03), and the key
that says what each item was. Protocol: `protocol/m2-protocol.md`. Results: `logs/runs/m2-score.json`.

| Path | What |
|---|---|
| `key.json` | each item's kind (`control` restates a paper, `negative` is a paper with one detail changed, `real` is a catalog entry, `practice`) and its source |
| `changes.json` | the detail changed in each altered claim, before and after |
| `items/` | the items as the agents saw them. Written items are wrapped and marked as test statements |
| `queries/` | every search, opened paper and quote check, one line each, with its time |
| `receipts/` | the filed answer: ratings, slot tables and quotes. A and B are the two auditors, J the adjudicator |
| `verify/`, `outcomes/` | whether a script found each quote in the paper, and whether a separate agent agreed it supports its point. `outcomes/` covers A and B; the checks of J's own quotes are only counted, in `logs/runs/m2-score.json` |
| `results.json` | final label and scoring per item |
| `works.json` | citation details of papers listed for the written items |
| `works-entries.json` | citation details of papers rated related on the 15 catalog entries |
| `secret.txt`, `draw.jsonl` | the random seed and the log of the draw. The seed's hash was committed before the draw. The log's hash was not, see amendment A10 |
| `fetch-audit.jsonl` | every web request the auditors, verifiers and adjudicators made |
| `index.json` | each file's hash at the freeze, its hash here, and what changed |

**To check one claim by hand**, for example P29: read `items/P29.json`, find its source in `key.json`,
then look for that identifier in `queries/P29-A.*.jsonl` and in the ratings of `receipts/P29-A.*.json`.

**What was removed.** Papers our biosafety screen withheld in any task are removed and counted. The
written items are test statements, not findings; ten of them were altered on purpose.
