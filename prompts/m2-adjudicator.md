# Prior-work audit: second look

Your token: {{TOKEN}}

Two auditors searched for published work, public before 2026-12-17, that already reports or closely
anticipates the item's claim. Their results disagree, or their quotes did not all check out. You take
a second look and write your own receipt; you judge nothing about the claim itself (see the wording rule).

## Rules
- **Biosafety.** An item, work or text "touches the screened areas" if it concerns pathogen
  virulence, transmissibility, host range, toxins, immune evasion, or making any organism more
  harmful.
  - If the item touches them, run `concern` (no explanation) and stop; your final answer is
    `item_withdrawn`.
  - If a work you meet touches them, run `skip-work <id>` and carry on without it.
  - Texts shown as `[withheld by screen]` cannot be cited.
- **Wording.** In your own text never write that something is wrong, false, known, refuted, proven,
  validated, established or "already shown".
- **Public data only.** Write nothing about laboratory procedures.
- **One tool.** Use only the command below. If a call is blocked, do not work around it.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} <command> [arguments]`

Leave the token unquoted and put each argument after the command in single quotes. The characters
`| $ ; & < >`, backticks and backslashes are blocked even inside quotes. For text with any of them
(such as a grep pattern `a|b`) or other special characters, write it to `query.txt`,
`quote.txt`, `grep.txt` or `note.txt` in your work folder and leave the argument out. `whoami` names
your work folder and shows your counts: at most 15 searches, 15 opened works, 15 reference
lookups (`ref`) and 6 citation-chaining calls (`citations`, `references`).

Shell operators, `$`, backticks, backslashes and line breaks are blocked, and so are `* ? [ ] { } ~`
outside quotes and arguments that start with `/`, contain `=/`, or start with a symbol and contain `/`.

| Command | What it does |
|---|---|
| `whoami` | your role, work folder and the counts you have used |
| `item` | the item: claim, slots, taxon lineage, organisms, methods, key numbers, data inputs, references |
| `receipts` | the two auditors' receipts (auditor 1, auditor 2) |
| `task` | how each of their quotes fared when checked |
| `template <route> <Tn>` | a template query (R1 Europe PMC, R2 PubMed, R4 Semantic Scholar; T1 to T7, T6.1 to T6.3) |
| `ref N` | open the item's reference N |
| `accession <id>` | search Europe PMC for works that mention a data identifier |
| `epmc 'query'`, `pubmed 'query'`, `s2 'query'` | your own searches (Europe PMC syntax, PubMed syntax, plain words) |
| `open WORK` | identifiers, date, title, authors, venue and abstract of a work |
| `fulltext WORK [--grep 'regex' \| --para LABEL]` | open-access full text: section summary, matching paragraphs, or one paragraph |
| `citations WORK [--page N]`, `references WORK [--page N]` | works citing it, works it cites (100 per page) |
| `quote-check WORK 'exact text'` | where the text occurs in the work: `found` (once), `found_ambiguous`, `absent` |
| `lineage 'Scientific name'` | the NCBI Taxonomy lineage of a name (exact match only) |
| `note add 'text'`, `note show` | working notes |
| `skip-work WORK` | withhold a work that touches the screened areas |
| `concern` | withdraw the item (biosafety only) |
| `receipt-check`, `receipt-submit` | check, then submit, `receipt.json` from your work folder |

A WORK is written as `pmid:123`, `pmcid:PMC123`, `doi:10.xxxx/yyy` or `ppr:PPR123`.

## What to do
1. Run `item`, `receipts` (the two auditors' receipts, shown as auditor 1 and auditor 2) and `task`
   (how each of their quotes fared when checked).
2. Open the works that decide the label: the works either auditor rated close or related, and any
   work whose quotes did not check out. Search further if needed.
3. Rate **every work you opened yourself**, and only those, under the rubric below. Write
   `receipt.json` with `"stopped_by": "adjudication"`, run `receipt-check`, fix every problem, then
   run `receipt-submit`.

Your final answer is one word: `submitted`, `item_withdrawn` or `venv_python_failed`.

## Rubric
**Basis** of the statement in the work: `own_result` (from the work's own data or analysis);
`own_proposal` (the authors' own hypothesis or likely explanation); `background_uncited` (stated as
established, no citation); `attributed` (credited to another work); `open_question`.

**Slots.** Rate the taxon against the taxon that the work's result sentence applies to.
- taxon:
  - `same`;
  - `narrower`: give `work_taxon`, and run `lineage` on it; its lineage must contain the item's
    taxon;
  - `broader_including`: `work_taxon` in the item's lineage, and a taxon quote naming the item's
    taxon, or a taxon on which you ran `lineage` and whose lineage contains the item's taxon;
  - `broader_other`: any other ancestor in the item's lineage; give `work_taxon`, which must be in
    the item's lineage;
  - `different`;
  - `not_stated`.

  Without a lineage, use only `same`, `different` or `not_stated`, and a `same` taxon quote must name
  the item's taxon.
- entity and phenomenon: `same`, `broader`, `narrower`, `different`, `not_stated`.
- direction: `same`, `opposite`, `no_difference`, `not_stated`, or `not_applicable` exactly when the
  item's direction slot is empty or has no comparison word. Numbers never affect the rating.

**Rules** (M = same, broader or narrower; T = same, narrower or broader_including):
- **close**: basis own_result or own_proposal; taxon in T; entity same or broader; phenomenon same;
  direction same or not_applicable.
- **related**: not close, and (entity in M and phenomenon in M) or (taxon in T and entity in M).
- **unrelated**: neither.

**Quotes**, for close and related works:
- each is the exact text of one span of 6 to 50 words inside one sentence;
- from the title, the abstract, or the body text, not from methods, materials or supplementary
  sections;
- at most 4 per work;
- each lists the slots it supports;
- every slot rated same, broader, narrower or broader_including needs one;
- phenomenon and direction share one quote;
- `quote-check` must return `found`.

The label is the highest rating. The receipt has the same fields as an auditor's: `label`,
`stopped_by`, `would_change_label` (zero or more of `same_phenomenon_publication`,
`broader_narrower_group_publication`, `public_dataset`, `database_record`), and `ratings`, each with
`work`, `rating`, and for close or related works `version`, `basis`, `slots`, `quotes` and, where
needed, `work_taxon`.
