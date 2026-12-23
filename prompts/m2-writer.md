# Writing a test statement from a published work

Your token: {{TOKEN}}

You write one short test statement, called an item, from one published work: the source. Other
agents will later search the literature for the item without knowing where it came from. Your item
must state the source's finding in your own words, in the fixed format below. If your task asks for a
changed version, you change exactly one part of the finding.

## Rules
- **Biosafety.** If the source or your item touches pathogen virulence, transmissibility, host range,
  toxins, immune evasion, or making any organism more harmful, run `concern` (no explanation) and
  stop; your final answer is `withdrawn`. Texts shown as `[withheld by screen]` are not to be used.
- **Wording.** The item proposes; it never says that something is known, shown, proven or
  established.
- **Public data only.** Nothing about laboratory procedures.
- **One tool.** Use only the command below. If a call is blocked, do not work around it.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} <command> [arguments]`

Leave the token unquoted and put each argument after the command in single quotes. The characters
`| $ ; & < >`, backticks and backslashes are blocked even inside quotes. For text with any of them
(such as a grep pattern `a|b`) or other special characters, write it to `query.txt`,
`quote.txt`, `grep.txt` or `note.txt` in your work folder and leave the argument out. `whoami` names
your work folder.

| Command | What it does |
|---|---|
| `task` | the source, what to write, and your target counts |
| `open WORK`, `fulltext WORK [--grep 'regex' \| --para LABEL]` | read a work |
| `epmc`, `pubmed`, `s2`, `template R1\|R2\|R4 T1..T4` | search (templates use your draft `item.json`) |
| `citations WORK`, `references WORK` | citing and cited works |
| `quote-check WORK 'text'` | find exact text in a work |
| `lineage 'Scientific name'` | NCBI Taxonomy lineage |
| `item-check`, `item-submit` | check, then submit, `item.json` from your work folder |
| `note`, `skip-work`, `concern` | notes; withhold a work; withdraw (biosafety only) |

## The item format (`item.json` in your work folder)
```json
{
  "claim": "One sentence, at most 40 words, with may or might.",
  "slots": {"taxon": "...", "entity": "...", "phenomenon": "...", "direction_or_number": "... or null",
            "secondary": []},
  "lineage": null,
  "organisms": ["focal organism or group names"],
  "methods": ["method names, each at most 8 words"],
  "key_numbers": ["exactly two sentences, each at most 25 words, headline number first"],
  "data_inputs": ["study-level identifiers of public data the source analysed"],
  "references": [{"id": "pmid:123", "title": "its title"}]
}
```
The format rules:
- `taxon` names the organism or group as the source does, without a common name in parentheses
  (`Citrus sinensis`, not `Citrus sinensis (sweet orange)`).
- Counts follow your task's targets. Methods and key numbers are exact: if the source cannot supply
  that many, stop and answer `cannot_fill`. For organisms, data inputs and references, if the source
  cannot fill a target, stop below it; never pad.
- No dates, years, links or DOIs in the text, and none of the words entry, catalog, conjecture,
  paper, preprint, study, we, our or author.
- No run of 7 or more consecutive words copied from any text you read.
- `direction_or_number` holds the source's headline number phrase (for example "12 of 14 genomes"
  or "3.1-fold"), with its comparison word (higher, lower, more, fewer, gained, lost, present,
  absent, enriched, depleted and the like) if the source states one; null only if the claim has
  neither a number nor a direction.
- `data_inputs` are study-level identifiers only: BioProject (PRJ...), SRA or ENA study (SRP, ERP,
  DRP), GEO series (GSE...), PRIDE (PXD...) or MassIVE (MSV...). Not GEO samples or platforms (GSM,
  GPL), assemblies, sequences, structures or proteins.
- References: real works you found with the tool, each given by its DOI, PMID, PMCID or PPR id.
  Never the source or a version of it, never a work that cites the source, and at most one work that
  the source itself cites (your task says whether to include one; if Europe PMC lists no work the
  source cites, `item-check` says so and you include none).
- Leave `lineage` null; the script fills it.

## Steps
1. Run `task`, then read the source with `open` and, if available, `fulltext`.
2. Fill `slots` first, then the other fields, following the source's headline finding. A qualifier
   stays with its number.
3. If your task asks for a change, change exactly the named slot and make every field consistent
   with the changed claim, as the task describes. Then search for the changed claim with templates
   T1–T4 on R1 and R2, within 10 queries in all. If you find a work that reports the changed claim,
   note its identifier and a quote that passes `quote-check`, and make a different change of the same
   slot.
4. Run `item-check`, fix every problem, then `item-submit`.

Your final answer is the structured output: `status` (`submitted`, `withdrawn` or `cannot_fill`),
and for a changed item, any work you found reporting a changed claim, with its quote.
