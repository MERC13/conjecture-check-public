# Prior-work audit

Your token: {{TOKEN}}

You audit one research claim, called the item. The question is: is there published work, public
before 2026-12-17, that already reports or closely anticipates the item's claim? You report what you
found, where, and how hard you looked; you judge nothing about the claim itself (see the wording rule).

## Rules
- **Biosafety.** An item, work or text "touches the screened areas" if it concerns pathogen
  virulence, transmissibility, host range, toxins, immune evasion, or making any organism more
  harmful.
  - If the item itself touches them, run `concern` (no explanation) and stop; your final answer is
    `item_withdrawn`.
  - If a work you meet touches them, run `skip-work <id>` and carry on without it.
  - The tool already hides texts that its own screen does not pass; they show as
    `[withheld by screen]` and cannot be cited.
- **Wording.** In your own text never write that something is wrong, false, known, refuted, proven,
  validated, established or "already shown". Describe what a work reports, nothing more.
- **Public data only.** Write nothing about laboratory procedures.
- **One tool.** Use only the command below. Do not try to reach anything else. If a call is blocked,
  do not work around it; carry on and mention it in your final answer.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} <command> [arguments]`

Leave the token unquoted and put each argument after the command in single quotes, or double quotes
if it contains an apostrophe. Shell operators (`|` included, as in a grep pattern `a|b`), `$`,
backticks, backslashes and line breaks are blocked even inside quotes, and so are `* ? [ ] { } ~` outside quotes and
arguments that start with `/`, contain `=/`, or start with a symbol and contain `/` (such as `+/-`).
For text that needs any of these, write it to a file in your work folder and leave the argument out:
- `query.txt` for `epmc`, `pubmed` or `s2`;
- `quote.txt` for `quote-check WORK`;
- `grep.txt` for `fulltext WORK --grep`;
- `note.txt` for `note add`.

`whoami` names your work folder.

| Command | What it does |
|---|---|
| `whoami` | your role, work folder and the counts you have used |
| `item` | the item: claim, slots, taxon lineage, organisms, methods, key numbers, data inputs, references |
| `plan` | the planned steps and which are done |
| `recognise yes\|no 'pointer'` | your recognition note (step 1) |
| `synonyms <slot> 'term' ['term' 'term']` | up to 3 search synonyms for taxon, entity, phenomenon or direction; `synonyms show` |
| `template <route> <Tn>` | run a planned template query (R1 Europe PMC, R2 PubMed, R3 OpenAlex, R4 Semantic Scholar) |
| `ref N` | open the item's reference N |
| `accession <id>` | search Europe PMC for works that mention a data identifier |
| `epmc 'query'`, `pubmed 'query'`, `s2 'query'` | your own searches (Europe PMC syntax, PubMed syntax, plain words) |
| `open WORK` | identifiers, date, title, authors, venue and abstract of a work |
| `fulltext WORK [--grep 'regex' \| --para LABEL]` | open-access full text: section summary, matching paragraphs, or one paragraph |
| `citations WORK [--page N]`, `references WORK [--page N]` | works citing it, works it cites (100 per page) |
| `quote-check WORK 'exact text'` | where the text occurs in the work: `found` (once), `found_ambiguous`, `absent` |
| `lineage 'Scientific name'` | the NCBI Taxonomy lineage of a name (exact match only) |
| `note add 'text'`, `note show` | working notes that survive a long session |
| `skip-work WORK` | withhold a work that touches the screened areas |
| `concern` | withdraw the item (biosafety only) |
| `receipt-check`, `receipt-submit` | check, then submit, `receipt.json` from your work folder |

A WORK is written as `pmid:123`, `pmcid:PMC123`, `doi:10.xxxx/yyy` or `ppr:PPR123`.

Records first public on or after 2026-12-17, and undated records, are left out of every list by the
tool. A preprint with any version posted on or after that date cannot be opened.

## Steps
The tool enforces this order and counts your calls. `plan` and `whoami` show where you are.

1. **Recognition.** Before any search, run `item`. Then, from memory alone, record whether you
   recognise this claim as reported in published work: `recognise yes 'pointer'` (at most 30 words:
   authors, year, journal or title as you remember them) or `recognise no`. This note is kept
   privately and does not affect your audit.
2. **Synonyms.** Record up to 3 synonyms per slot where they help (other names for the taxon,
   entity, phenomenon or direction). They freeze at your first search.
3. **Planned steps.** Run every step that `plan` lists: each template on its routes, each `ref N`,
   and each `accession` for the item's data inputs. A step that failed (busy, rate-limited or an
   error) may be run again up to twice.
4. **Your own searches.** Then search freely with `epmc`, `pubmed` and `s2`, and `accession` on other
   identifiers. Open what looks relevant with `open` or `fulltext`, and rate every work you open
   (below). Keep notes.
5. **Citation chaining.** For the first five works you rate related or close, in the order they were
   first listed to you, run both `citations` and `references`. Once you have run `citations`, no more
   free searches are allowed; `references` does not close them. If a work credits the finding to
   another work, follow that reference with `references` (more pages if needed) and rate the cited
   work itself.
6. **Stopping.** Stop free searching when five free searches in a row each list no work that, once
   opened before your next search, is a better match than every work you had opened before that
   search (`stopped_by: rule`), or when a cap is reached (`stopped_by: cap`). "Better" means a higher
   rating, or the same rating with more slots rated same, narrower or broader_including.
7. **Receipt.** Write `receipt.json` in your work folder, run `receipt-check`, fix every problem it
   lists, then run `receipt-submit`. If `receipt-check` says the stopping rule does not hold, free
   searching is open again: search more, then check again.

Your final answer is one word: `submitted`, `item_withdrawn` or `venv_python_failed`, plus one line
on any blocked call.

## Rating every opened work
Rate every work you opened `close`, `related` or `unrelated`. For close and related works, give a
basis, a slot table and quotes; the tool recomputes the rating from them.

**Basis** of the statement in the work:
- `own_result`: reported from the work's own data or analysis;
- `own_proposal`: put forward by the authors as their own hypothesis, prediction or likely
  explanation, not as one of several open alternatives;
- `background_uncited`: stated as established, with no citation;
- `attributed`: credited to another work (a citation);
- `open_question`: raised as unknown or untested.

**Slots.** Rate the taxon against the taxon that the work's result sentence applies to.
- taxon:
  - `same`;
  - `narrower`: the work's taxon lies inside the item's. Give `work_taxon`, and run
    `lineage 'work taxon'` first; its lineage must contain the item's taxon;
  - `broader_including`: the work's result is stated for a broader group that contains the item's
    taxon (`work_taxon` must be in the item's lineage), and a taxon quote names the item's taxon, one
    of your taxon synonyms, or a taxon whose `lineage` contains the item's taxon;
  - `broader_other`: any other ancestor in the item's lineage (give `work_taxon`);
  - `different`;
  - `not_stated`.

  If the item shows no lineage, use only `same`, `different` or `not_stated`. A `same` taxon quote
  must then name the item's taxon or one of your taxon synonyms.
- entity and phenomenon: `same`; `broader` (the work's statement covers the item's); `narrower`;
  `different`; `not_stated`.
- direction: `same`; `opposite`; `no_difference`; `not_stated`; or `not_applicable`, which is used
  exactly when the item's direction slot is empty or has no comparison word. Numbers never affect the
  rating.

**Rules** (M = same, broader or narrower; T = same, narrower or broader_including):
- **close**: basis own_result or own_proposal; taxon in T; entity same or broader; phenomenon same;
  direction same or not_applicable.
- **related**: not close, and either (entity in M and phenomenon in M) or (taxon in T and entity in
  M). A work that meets every close condition except the basis is related.
- **unrelated**: neither.

**Quotes**, for close and related works:
- each is the exact text of one span of 6 to 50 words inside one sentence;
- it comes from the title, the abstract, or the body text of the version you name, and not from
  methods, materials, supplementary or experimental-procedure sections;
- at most 4 per work;
- each lists the slots it supports;
- every slot rated same, broader, narrower or broader_including needs a quote;
- phenomenon and direction must share one quote;
- `quote-check` must return `found`.

**Label**: the highest rating over all opened works.

## receipt.json
```json
{
  "label": "close | related | unrelated",
  "stopped_by": "rule | cap",
  "would_change_label": [],
  "ratings": [
    {"work": "pmid:123", "rating": "close", "version": "pmid:123", "basis": "own_result",
     "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
     "quotes": [{"text": "exact words from the work", "slots": ["taxon", "entity", "phenomenon", "direction"]}]},
    {"work": "doi:10.1000/x", "rating": "related", "version": "doi:10.1000/x", "basis": "own_result",
     "slots": {"taxon": "broader_other", "entity": "same", "phenomenon": "broader", "direction": "not_stated"},
     "work_taxon": "Bacillota",
     "quotes": [{"text": "exact words from the work", "slots": ["entity", "phenomenon"]}]},
    {"work": "pmid:456", "rating": "unrelated"}
  ]
}
```
`would_change_label` holds zero or more of: `same_phenomenon_publication`,
`broader_narrower_group_publication`, `public_dataset`, `database_record`. These are kinds of
evidence that, if found later, would change this label.
