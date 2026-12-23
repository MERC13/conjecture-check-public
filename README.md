# Conjecture Check

**When an AI agent searches and finds nothing, is nothing there?** This project measures it.

### Play with it: https://conjecture-check.vercel.app

![A guess is made and the page turns from pink to yellow, a replay of an agent's search fills a plate, a slider changes the odds of a miss, and a map shows the catalog](docs/clip.gif)

Anthropic's Claude Conjectures catalog lists candidate discoveries in biology. A claim only counts as a
discovery if nobody has published it, so everything rests on a search that came back empty. I gave Claude
agents claims with answers I already had, hid them among real catalog entries, and scored what they found.

## Results

| What the agents got | What happened | Range that fits (95%) |
|---|---|---|
| 15 claims that restate a paper | the right paper found for 14 of 15 | 70% to 99% |
| 10 claims with one detail changed | 0 of 10 called a match | 0% to 28% |
| 15 catalog entries, drawn at random | 0 of 15 had a match, 13 had related papers | |

**What an empty answer is worth:** if half of all claims searched for had been published, about 6 of every 100
"found nothing" answers would be misses. The test is small, so it could be 1 to 23.
[Set the odds yourself.](https://conjecture-check.vercel.app/odds/)

## What makes it interesting

- **A blind exam for search agents.** Test claims are mixed in with real entries, and the agents are not told which is which, or that any were altered.
- **Near misses, not only easy hits.** In all 10 altered claims, both agents found the original paper and marked exactly the detail that was changed.
- **Agents on a short leash.** Each gets one search command and one folder. A guard blocks everything else, and every search is logged.
- **No quote taken on trust.** A script found all 545 quotes in their papers. A separate agent then judged what each one supports.
- **Nothing staged.** The site replays the agents' real searches from their logs, and every result links to its evidence.

## How it works

1. Two agents search for each claim, separately.
2. A script looks for every quote in the paper it is credited to.
3. A checker agent judges what each quote supports.
4. If the two agents differ, a third one decides.
5. Only then is the answer key opened and the answers scored.

## Limits

- The test is small, and its claims are easier to search for than the catalog's.
- The disguise was thin: asked to tell test claims from real entries, other agents got 41 of 45 right.
- Every agent is the same model (Claude Opus 5.5), so they may share blind spots.
- "No match" means this search found no paper that reports the claim, not that there is none.
- A safety screen held back 131 of the 270 entries, and no biologist has reviewed the results.

[More on the method page.](https://conjecture-check.vercel.app/how/)

## Where to look

| File or folder | What it is |
|---|---|
| [`src/conjcheck/m2guard.py`](src/conjcheck/m2guard.py) | the guard that confines each agent |
| [`src/conjcheck/m2tool.py`](src/conjcheck/m2tool.py) | the one search tool the agents can use |
| [`src/conjcheck/m2score.py`](src/conjcheck/m2score.py) | the scoring rules |
| [`prompts/m2-auditor.md`](prompts/m2-auditor.md) | what a searching agent is told |
| [`evidence/pilot/`](evidence/pilot) | every search, answer, quote check and the answer key |
| [`web/`](web) | the site (Next.js, TypeScript, static) |
| [`protocol/`](protocol) | the full test plan, with every later change dated |

A guide to the rest of the code is in [`src/`](src).

## Run it

```
cd web && npm install && npm run build && npm run preview     # the site, at http://127.0.0.1:4173
pip install -e . pytest && python -m pytest -q                # the Python tests, Python 3.13
```

---

Built with Claude Code. Independent, not affiliated with Anthropic. Papers were found through Europe PMC, PubMed,
OpenAlex and Semantic Scholar, and citation details come from the same four. The code is under the [MIT license](LICENSE),
which does not cover paper titles, quotes from papers or catalog titles.
