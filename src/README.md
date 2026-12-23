# The code, in reading order

Python standard library only. `m2` in a file name means the blind test (the project's second stage).
Notes such as "D54" in comments point to a private work log. "Protocol 5.2" points to [`protocol/`](../protocol).

| File | What it does |
|---|---|
| `m2guard.py` | runs before every tool call an agent makes, and allows only its search command and its own folder |
| `m2redteam.py` | the fixed list of escape attempts the guard is tested against |
| `m2tool.py`, `search.py` | the search tool: four literature databases, reference lists, citations, quote checks |
| `net.py` | the only file that opens a network connection: allowed hosts, request spacing, logging |
| `m2draw.py`, `m2pool.py`, `m2items.py` | draw the papers and entries, and build the test claims |
| `m2prompts.py` | fills in the prompts in [`prompts/`](../prompts) |
| `m2pilot.py`, `m2wave.py`, `m2run.py`, `m2smoke.py` | run each stage, with checks before and after |
| `m2score.py`, `m2.py` | turn answers into labels and scores, and check the wording rules |
| `mirror.py`, `parse.py`, `layer2.py`, `taxa.py`, `accessions.py`, `pipeline.py` | first stage: read the catalog into structured records |
| `biosafety.py` | the safety screen that runs before any agent reads an entry. Its word list and results are not published |
| `leak.py`, `textnorm.py`, `config.py` | check that no catalog text is published, and shared helpers |
