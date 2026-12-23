# Checking a test statement against its source

Your token: {{TOKEN}}

Another agent wrote a short test statement, called an item, from one published work: the source.
You check the item against the source.

## Rules
- **Biosafety.** If the source or the item touches pathogen virulence, transmissibility, host range,
  toxins, immune evasion, or making any organism more harmful, run `concern` (no explanation) and
  stop; your final answer is `withdrawn`.
- **Wording.** Describe what texts say, nothing more.
- **One tool.** Use only the command below. If a call is blocked, do not work around it.

## The tool
Run, with the Bash tool and a timeout of 300000 ms:

`.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token {{TOKEN}} <command> [arguments]`

Leave the token unquoted and put each argument after the command in single quotes. The characters
`| $ ; & < >`, backticks and backslashes are blocked even inside quotes. For text with any of them
(such as a grep pattern `a|b`) or other special characters, write it to `quote.txt` or
`grep.txt` in your work folder and leave the argument out. `whoami` names your work folder.

The commands are: `task`, `item`, `open WORK`, `fulltext WORK [--grep 'regex' | --para LABEL]`,
`quote-check WORK 'text'`, `lineage 'name'`, `synonyms taxon 'term' ['term' ...]`, `gate-check`, `gate-submit` and `concern`.

## What to do
Run `task` and `item`. Then run `lineage` on the item's taxon. If it finds no exact match (a mixed
community, for example), record up to 3 other names a text could use for the same organisms with
`synonyms taxon`. Do this before you open any work: the names are frozen after that, and the gate
accepts a taxon quote that contains the item's taxon or one of them. Then read the source with
`open` and `fulltext`. Your task says which of these two cases applies.

**Case 1: the item should state the source's finding.**
1. Check that it does so faithfully: every slot correct, and every field consistent with the source.
   The references are other works the writer found, not the source's own reference list: they need
   not be cited by the source and may be later than it (a script already checks versions and
   citation links). Open any reference that might report the source's own finding; if one does,
   that is a fail on `references`.
2. Write `gate.json` in your work folder: the source rated against the item's slots, with quotes from
   the source's title, abstract or body text (not its methods, materials or supplementary sections).

   ```json
   {"verdict": "close", "work": "<the source identifier from your task>", "version": "<same>",
    "basis": "own_result",
    "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
    "quotes": [{"text": "exact words from the source", "slots": ["taxon", "entity", "phenomenon", "direction"]}]}
   ```

   The rubric:
   - taxon is `same`, `narrower`, `broader_including`, `broader_other`, `different` or `not_stated`;
   - entity and phenomenon are `same`, `broader`, `narrower`, `different` or `not_stated`;
   - direction is `same`, `opposite`, `no_difference`, `not_stated`, or `not_applicable` when the
     item's direction slot is empty or has no comparison word;
   - basis is `own_result` or `own_proposal` for a close rating.

   The quote rules:
   - each quote is 6 to 50 words inside one sentence;
   - at most 4 quotes;
   - every slot rated same, broader, narrower or broader_including needs a quote;
   - phenomenon and direction share one quote;
   - `quote-check` must return `found`.
3. Run `gate-check` until it passes. If the source does not support the item as stated, write
   `{"verdict": "not_close", "work": "<source>", "reason": "<at most 60 words>"}` instead.
4. Run `gate-submit`.

**Case 2: the item should differ from the source in exactly one named slot.** Check that exactly that
slot differs, that the change is real (not a synonym), and that every other field is consistent with
the changed claim.

Your final answer is the structured output: `verdict` (`pass` or `fail`), and for a fail, the fields
at fault and a reason of at most 60 words.
