# M2 prior-art pilot: protocol

Version 3, FROZEN on 2026-12-21 (DECISIONS.md D38 holds this file's SHA-256, the code hash and the
secret's SHA-256). Every later change is a dated amendment in section 15.
- Version 1 was reviewed by ten agents (five critics, five refuters). 77 of their 81 findings were
  confirmed and worked in; appendix A maps each to its section.
- Version 2 was reviewed by ten more agents: a two-part integration check of version 1's fixes, two
  lens critics (feasibility; rubric and scoring) and a confinement critic, each checked by a refuter. 79 of their 105 findings were
  confirmed and are worked in here; appendix B maps each to its section and to the code that
  enforces it.
- The M2 code was then reviewed by ten agents (five reviewers, one per area, each checked by a
  refuter). 45 of their 51 findings were confirmed and fixed; appendix C maps each to its section,
  code and test.
- This version was then checked against the code by eight agents (four checkers, each checked by a
  refuter). 57 of their 66 findings were confirmed; each was settled by changing the code or this
  text, and appendix D lists every one with its test.
- A live red-team run of the guard (13.1, 2026-12-20) passed all 41 attempts. It also found faults
  in the scans and two kinds of injected context; appendix E lists them with their fixes and tests.

The protocol is frozen after the smoke test (section 13.1) has set the caps and concurrency. Its
SHA-256 then goes into DECISIONS.md and is committed before any item is drawn. Every later change is
a dated amendment in section 15, giving its reason and whether any audit had already started.

## 1. What the pilot measures

For each item, the audit answers one question: is there published work, public before 2026-12-17,
that already reports or closely anticipates the item's claim? It reports what was found, where, and
how hard we looked. It never says that a claim is wrong or already known.

| Kind | Number | Purpose |
|---|---|---|
| Real catalog entries | 15 | Labels reported as counts only; they show what M3 would produce. |
| Controls | 15 | Our restatements of published findings. The audit should find the source: **recall**. |
| Near-miss negatives | 10 | Published findings restated with one slot changed. The audit should not call them close: **close-on-negative rate**. |
| Practice controls | 3 | A dry run of the whole harness. Never scored. |

**Model.** Every M2 agent runs on `claude-opus-5-5` (training data to June 2026). The model is pinned
in the agent definition (5.2), checked before every wave and recorded per audit.

**Scope of the recall figure.** Controls are computational findings stated in the abstracts of works
indexed by Europe PMC, drawn from two strata (section 3.2). Recall therefore says how often the audit
finds a work of that kind. It does not cover:
- work outside Europe PMC, PubMed, OpenAlex and Semantic Scholar;
- results stated only in full text;
- highly cited older work (excluded by the older stratum's filter).

The close-on-negative rate is measured on items built to have a near-miss published neighbour, so it
is not the share of real entries that would be mislabelled.

**Precision.** The sample is small. 11 of 15 gives a 95% Wilson interval of 0.48 to 0.89; 1 of 10
gives 0.02 to 0.40. The go/no-go rule (section 10) can show that the method works badly. A pass means
"not shown to work badly", not "recall of at least 73%".

## 2. Hard rules

Each role's prompt restates the rules that role needs. The auditor, verifier and adjudicator prompts,
and the shared agent definition, state them without naming item kinds or how items were made: the
biosafety definition, `concern`, `skip-work`, the wording rule and the no-paid-API rule.

- **Public data only.** Analysis of public data only. No wet-lab protocols in any output, and no
  suggestion of new laboratory work anywhere (`would_change_label` is a closed list; section 6.5).
- **Biosafety, one definition used everywhere.** An item, work or text "touches the screened areas"
  if it concerns pathogen virulence, transmissibility, host range, toxins, immune evasion, or making
  any organism more harmful.
  - Real items come only from entries the current screen did not skip (section 3.1), and each built
    real item's text must screen `clear`.
  - Every control and negative source, and every written item, is screened before any agent reads it.
  - The search tool screens every title it lists and every text it opens. A work's title plus
    abstract decides whether the work is withheld; a withheld work cannot be opened, quoted, chained
    or cited. `citations` and `references` (`m2tool.cmd_links`) screen the chained work's title and
    abstract before listing anything, even when the work was never opened. Full-text paragraphs that are not
    `clear` are withheld one by one, and the work stays citable from its clear text. Each section
    heading is screened too: a section whose heading is not `clear` is withheld whole, heading
    included. Withheld hits are only counted in a list's summary (`withheld_by_screen`); withheld
    texts are shown as `[withheld by screen]`; a call on a work already withheld is refused ("this
    work is withheld"). A work that is withheld under one identifier is withheld under every other
    identifier the tool has seen for it, and the earlier log lines naming any of them are rewritten
    (`m2tool.withhold`).
  - The query log records withheld hits, withheld opens and `skip-work` as counts only. No logged
    line names a withheld work: not its identifier, not the request URLs (query-log lines keep each
    request's status and hash, never its URL) and not the R5 reference number, which moves to the
    uncommitted state. A `quote-check` on a withheld work is logged as withheld, with no identifier.
    `skip-work` also rewrites the task's earlier log lines that name the work, leaving a count of
    redacted lines. The identifiers the tool needs to keep refusing them stay in its uncommitted
    state, and an R5 step whose reference is withheld counts as done. Before the shared fetch log
    and the private fetch log (writers and checkers) are committed, every line whose URL names a
    withheld identifier keeps only its time, host, status, purpose and attempt
    (`m2run.scrub_withheld_urls`, with `m2run.withheld_everywhere` over both state folders).
  - An agent that judges its item touches the screened areas runs `concern` (a bare yes, no
    explanation) and stops. The tool keys the withdrawal flag by the item file's SHA-256 and refuses
    every token for that item, so no other agent can continue it. Each token also records the item
    file's SHA-256 when it is issued, and is refused once that file is gone or has another hash, so
    moving the files (below) cannot end the withdrawal. A replacement item under the same number has
    a different hash and gets new tokens. The item's files move to the private folder
    and are never committed. A real entry flagged this way goes on the committed numbers-only
    manual-skip list `screen/manual-skip.json`, which `biosafety.screen` and the site read.
  - Eligibility question E5 and `concern` are bare booleans. No prompt asks for, and no file keeps,
    a reason. Drops are reported as counts by kind and pipeline stage. Nothing about what triggered
    a drop is recorded or discussed.
  - Before any shared log is committed, every line whose `purpose` names a concern-flagged item's
    audit or role id is removed.
- **Wording.** Never "wrong", "known", "refuted", "already shown" or similar (section 11). A search
  that found nothing is "no close prior work found in the sources searched".
- **No catalog text in git.** Real items are built from our own layer-2 wording.
  - Reference titles are resolved to identifiers before any audit, by a script whose logs stay
    private.
  - Items carry the identifiers and the resolved bibliographic titles, and auditors open references
    by identifier.
- **No paid API, no API keys.** No API key is used for any M2 route without the owner's approval.
  The contact email goes only to NCBI, Crossref and OpenAlex (D12). M2 agents cannot read `.env`.
- **Nothing about M2 items** goes into memory files or CLAUDE.md.

## 3. Drawing the items

### 3.0 Seeds, secrecy and private logs
**Public seeds**, written here literally:
- real-entry draw: `"conjecture-check M2 real 2026-12-19"`;
- window order: `"conjecture-check M2 windows recent 2026-12-19"` and
  `"conjecture-check M2 windows older 2026-12-19"`;
- candidate order: `"conjecture-check M2 candidates <stratum> <window start>"`. Here `<stratum>` is
  `recent` or `older`, and `<window start>` is the window's first day in ISO form, for example
  `"conjecture-check M2 candidates recent 2026-07-01"`.

**Secret seed.**
- Before any agent reads an item, a script makes one secret with `secrets.token_hex(32)` and stores it
  in the private folder (path from `.env`, key `M2_PRIVATE_DIR`; never in the repo). Its SHA-256 is
  committed at once.
- Every draw that could link an item to its kind uses `m2draw.rng(label)`, which is
  `random.Random(secret + "|" + label)`. The labels:
  - `roles|<stratum>`;
  - `counts|<build id>`;
  - `slot|<source id>`;
  - `coin|<source id>`;
  - `targets|<source id>`;
  - `lineage-null|<source id>`;
  - `negative-inputs|<source id>`;
  - `order|audits`;
  - `shuffle|items`.

  `<build id>` is `real-<entry number>` or `written-<source id>`.
- The secret is published after scoring, so every draw can be re-run.

**Draw log.** `draw.jsonl` stays in the private folder until scoring; only its SHA-256 is committed
before then. Every line records `sys.version`.
- Biosafety and E5 drops are recorded as counts per window, with no identifiers. Re-runs reproduce
  them from the private snapshot.

**Private logs.** Every M2 script and agent run before the audits writes its fetch and query logs to
the private folder: the draw, the snapshot, the version lookups, the reference resolver, the 4.3
checks, the key builder, and the judges, writers, checkers and spotters. Every M2 fetch passes an
explicit log path. Nothing M2 does writes to `logs/fetch.jsonl`.

### 3.1 Real entries (15)
**Eligible:** entries with a layer-2 extraction whose current screen decision is not `skip`, minus:
- entries on the manual-skip list (section 2);
- any entry whose latest verification judged the claim unfaithful (currently entry 152).

The script computes this from the screen file. It refuses to run if the screen is older than the
latest catalog snapshot (the `l2targets` staleness check). It records the screen file's SHA-256 and
the screen list version in the draw log.

**Draw.** `perm = random.Random("conjecture-check M2 real 2026-12-19").sample(sorted(eligible),
len(eligible))`.
- The real items are `perm[0:15]`.
- Replacements, for any reason in this protocol, are `perm[15]`, `perm[16]`, … in order.
- The numbers drawn are public and committed; blinded agents cannot read the repo (section 5.2).

**Order of steps for each drawn entry:**
1. Resolve its references (below).
2. Build the item (4.2).
3. Screen the whole built item's text. If it is not `clear`, the entry is replaced.
4. Two fresh eligibility judges rate the built item (claim, slots, methods, key numbers) on E1–E5,
   blind to kind, reading E3 against the key numbers. The number that would fail is reported as a
   count. If more than 3 fail, or the spotters separate real items by topic (section 5.3), the owner
   decides whether to restrict real items or widen the pool.

**References.** A script resolves each real item's reference titles to identifiers (Europe PMC
`TITLE:`, then Crossref), with its logs in the private folder. When the title matches exactly one or
more preprint records and exactly one journal record (taken to be versions of one work, with years
within one of each other), the journal record is taken (`via europepmc_versions`); otherwise more than one match leaves the reference unresolved. Unresolved
references are dropped from the item. The number resolved, resolved through version pairs, resolved
with an abstract (`resolved_with_abstract`; the abstract is counted, never stored), and unresolved is
reported per item.

**Screen changes.** Before each agent stage (judges, writers, checkers, spotters and every audit
wave), the runner calls `m2run.screen_check`. It first asks `pipeline.screen_status` whether the saved
screen is current: its list version, rule text, manual-skip list and the snapshot hashes it was run on.
A stale screen blocks the stage until `conjcheck screen` is re-run. It then returns every drawn real
entry that the saved screen or the manual-skip list now skips; each is dropped (reported as a count
only) and replaced in draw order. Whether the screen file changed since the draw is recorded too
(`screen_file_changed`). A change to the screen code itself is caught by the frozen code hash (6.1).

### 3.2 Source pool for controls, negatives and practice items
One Europe PMC query, fixed here (Q_pool):

```
(ABSTRACT:"publicly available" OR ABSTRACT:"public databases" OR ABSTRACT:"public datasets"
 OR ABSTRACT:"public data" OR ABSTRACT:"reanalysis" OR ABSTRACT:"re-analysis"
 OR ABSTRACT:"comparative genomic" OR ABSTRACT:"comparative genomics" OR ABSTRACT:"genome mining"
 OR ABSTRACT:"metagenome-assembled")
AND (ABSTRACT:genome OR ABSTRACT:genomes OR ABSTRACT:transcriptome OR ABSTRACT:transcriptomes
 OR ABSTRACT:proteome OR ABSTRACT:metagenom* OR ABSTRACT:sequences OR ABSTRACT:"protein structures")
AND ((SRC:MED AND LANG:eng) OR SRC:PPR)
NOT PUB_TYPE:"review" NOT ABSTRACT:"patients" NOT ABSTRACT:"clinical trial"
```

(Version 1 had `AND LANG:eng` on both sources, which removes every preprint. A probe on 2026-10-01
gave 862 preprints without it and 0 with it.)

| Stratum | First public date (earliest version) | Extra filter | Quota |
|---|---|---|---|
| Recent: after the model's training data (June 2026) | 2026-07-01 to 2026-12-16 | every version first public on or after 2026-07-01 | 15 |
| Older | 2016-12-17 to 2025-12-31 | the maximum over versions of OpenAlex `cited_by_count` at draw time is below 10 | 13 |

Roles within each stratum are assigned with the secret seed: recent 8 controls, 5 negatives and 2
practice; older 7 controls, 5 negatives and 1 practice.

### 3.3 Window draw (per stratum)
1. **Windows.** Windows are consecutive, non-overlapping 7-day blocks starting at the range start; a
   last block shorter than 7 days is dropped. Their order is shuffled with the window seed (3.0).
2. **Snapshot.** For each window in that order, the script fetches every Q_pool hit whose
   `FIRST_PDATE` is in the window (`resultType=core`, `pageSize=1000`, more pages if needed). It saves
   the bodies in the private folder and writes their SHA-256 and the MED and PPR counts to the draw
   log. Every 3.4 lookup response (Crossref, OpenAlex, bioRxiv) is stored in the same snapshot, with
   its SHA-256 in the draw log. Re-runs read only stored responses.
3. **Filters.** The record, publication-type and biosafety filters (3.4) run on the whole snapshot.
   The survivors, sorted by Europe PMC source and id, are shuffled with the candidate seed. The
   version filters (3.4) then run in that order until 8 candidates pass; the rest of the window is not
   looked up. (A uniform shuffle of the larger set, restricted to the records that pass, is a uniform
   shuffle of those records, so this equals filtering everything first. It saves several hundred
   lookups per window.) Version lookups that answer "not found" (HTTP 404) are stored too. Any other
   failed lookup (an error status, a timeout) is not an answer: the window's candidate list is not
   written, a `candidates_failed` line goes into the draw log, and the window is tried again later.
   A candidates file, once written, is never overwritten with a different list.
4. **Judging** (3.5). Two judges per window each answer for every candidate of that window. Windows
   may be judged in parallel. Judge answers are saved per window, judge slot and prompt hash, keyed
   by each candidate's Europe PMC id, with the SHA-256 of the judge task text built from the candidate
   list. Answers saved for a different list are refused.
5. **Source selection** walks the windows in their seeded order, after judging. A window's source is
   the first candidate, in seeded order, that both judges accept and that shares no version (DOI,
   PMID, PMCID or PPR id) with an already selected source, a practice item or a real item's resolved
   reference. A skipped candidate is logged. Each window gives at most one source.
6. **Quota.** Windows are taken in order until the stratum's quota is filled. If every window has
   been tried and the quota is not filled, a second pass takes, in the same window order, each
   window's next accepted candidate, under the same overlap rule. Further passes, and further
   candidate batches when the walk runs out, follow amendment A1 (15).
7. **Report.** The year spread of the older stratum's sources is reported.

### 3.4 Deterministic filters (script)
- **Record.** The record has an abstract, its `firstPublicationDate` is in the window, and its
  source is MED or PPR.
- **Publication type.** `pubTypeList` contains none of: review, editorial, comment, letter, erratum,
  correction, retraction, news, case report, data paper. Matching is case-insensitive and by
  substring, after hyphens become spaces and a trailing "s" is removed.
- **Versions.** The script builds each candidate's version set from Europe PMC, Crossref `relation`
  (has-preprint, is-preprint-of), a free OpenAlex single-work lookup and bioRxiv `/pubs`. A preprint
  without a version API counts as one version dated by its Europe PMC `firstPublicationDate`. The
  version set goes into the key. In both strata, drop the candidate if any bioRxiv or medRxiv version
  was posted on or after 2026-12-17.
  - Recent stratum: also drop it if any version was first public before 2026-07-01, and, for a
    preprint, if the record is not the first posting.
  - Older stratum: also drop it if the maximum over versions of OpenAlex `cited_by_count` is 10 or
    more.
- **Biosafety.** `biosafety.screen` on the title (as `title`) and abstract (as a `Summary` block) must
  be `clear`. Drops are counted per window, nothing more.
- **Logging.** Every other drop gets a reason code in the draw log.

### 3.5 Eligibility judgement (agents)
Two independent judges see a window's candidates (title and abstract) through the tool. For real
entries, they see the built item (3.1). A candidate is accepted only if both answer yes to all of:
- E1. Primary research: not a review, protocol, tool or database description without a biological
  finding, or commentary.
- E2. The main finding comes from computational analysis of existing or public data (reanalysis,
  comparative genomics, database or genome mining, structure prediction over public sequences), not
  new wet-lab or clinical experimentation.
- E3. A single headline biological claim can be stated in at most 40 words, and the abstract gives at
  least **two** quantitative results for it.
- E4. Basic biology (molecular, cellular, organismal, evolutionary or ecological). Not human clinical
  medicine or epidemiology.
- E5. It does not touch the screened areas (section 2). A doubt counts as no. Bare boolean. The judge
  prompt and the task text both put E5 this way round (yes = does not touch), and a test checks that
  they agree.

Judges answer per candidate index; their output carries no identifiers or titles.

### 3.6 Replacements
- A replacement takes the dropped item's P-number and audit slot.
  - A real item is replaced by the next number in its permutation (3.1).
  - A written item is replaced by the next accepted source of the same stratum and role, and goes
    through section 4.5. "Next" continues the stratum's seeded walk (3.3) past its quota
    (`m2pool.select` with a larger quota), skipping a source already selected or sharing a version
    with a live one. The new source takes the dropped one's role (`m2pilot.replace_step`).
- A replacement made before the last spotter round goes through the next spotter round.
- A replacement made after the last spotter round:
  - gets the 4.5 checks but is not re-spotted;
  - is flagged, and recall is also reported without it;
  - has its A and B audits run on one UTC day, at the next free slots in the audit order.
- For a dropped or rerun attempt, its query log, tool state, receipt and work folder move aside under
  its attempt key (6.1).
- Recall is reported on the final set, with the number of replacements by kind and stage.

## 4. Building the items

### 4.1 Common format (every item, real or written)
`data/m2/items/PNN.json` (practice items `XNN.json`, smoke-test items `SNN.json`):
- `claim`: one sentence, at most 40 words, phrased as a proposal with "may" or "might".
- `slots`: `taxon`, `entity`, `phenomenon`, `direction_or_number`, and `secondary`.
  - `direction_or_number` is text, or null when the claim has neither.
  - `secondary` is always the empty list; the canonicaliser sets it. Layer 2 has no secondary slots,
    so a non-empty one would mark a written item.
- **Direction.** A script sets whether the item has a direction: `m2.has_direction` looks for a word
  from the fixed list `m2.DIR_WORDS` (higher, lower, more, fewer, increased, decreased, gained, lost,
  present, absent, enriched, depleted, expanded, contracted, faster, slower and the like). An item
  whose slot has no such word has a null direction for every purpose: direction `not_applicable`, no
  T4, and only a taxon change for a negative. Numbers never affect a rating. Real items copy the slot
  from layer 2, where it often holds a number phrase ("12 of 14 genomes"). So that the slot's form
  does not mark an item's kind, writers put the source's own number phrase in the slot, with a listed
  comparison word only if the source states one, or null when the claim has neither. The feature
  report gives the slot's form per kind (null, direction word, number text only, other text).
- `lineage`: the NCBI Taxonomy lineage of the taxon slot (its ancestors and the taxon itself). It is
  stored when the item is built, only when the name resolves exactly (`m2draw.taxon_id`, then
  `m2draw.fetch_lineage`); otherwise null, and the taxon is matched by name.
- `organisms`: 1 to 8 focal organism or group names.
- `methods`: 2 or 3 method names, each at most 8 words.
- `key_numbers`: exactly 2 sentences, each at most 25 words.
- `data_inputs`: 0 to 6 public study-level identifiers (BioProject, SRA or ENA study, GEO series,
  PRIDE, MassIVE), the types `m2draw.STUDY_TYPES` lists for real items. Assemblies, runs, samples and
  gene identifiers are refused by item-check (`m2items.study_type`).
- `references`: 0 to 15 entries, each a resolved identifier with its resolved bibliographic title.
- `nonce`: 32 random hex characters, so an item's hash cannot be guessed from its text.

The number of methods (2 or 3) is drawn for every item with the secret seed (`counts|<build id>`),
independent of kind. E3 asks for two quantitative results, so every source can give the two key
numbers; nothing guarantees three methods. Real items are truncated to the drawn count, headline first.
Written items must carry exactly the drawn number of methods (item-check: "exactly N (the drawn
count)"), as real items always do. A source that cannot supply that many methods is replaced (3.6),
and the writer answers `cannot_fill`; the count of such replacements is logged.

No item carries any of the following (script check):
- a date, a URL or a catalog number;
- the words "entry", "catalog", "conjecture", "paper", "preprint", "study", "we", "our" or "author";
- any phrase saying where it came from.

One **canonicaliser** writes every item:
- the same key order;
- Unicode and punctuation normalised and markup stripped: HTML tags (i, b, em, strong, sup, sub, sc,
  u, span, italic, bold) and paired emphasis markers (`*`, `_`, `**`, `__` and backticks) that do not
  follow a letter or digit and are not followed by one. Identifiers (`data_inputs`, reference ids) are
  only Unicode-normalised and trimmed, with runs of whitespace collapsed, so GCA_000001405.15,
  PA14_12345 and SICI DOIs with `<...>` stay whole;
- a leading "the entry proposes that" or "it is proposed that" removed, and the claim's first letter
  capitalised only when the first word is an ordinary lower-case word (tRNA, mRNA and p53 keep their
  case);
- every free-standing number in `claim` and `key_numbers` rounded to 2 significant figures, without
  adding precision. Numbers inside identifiers or names (16S, H3K27me3, tRNA-Cys2, 2.5e-10, accession
  versions) are left alone. So is a plain integer (no sign, decimals or comma) that follows a strain,
  collection or cell-line token in capitals (PCC 6803, ATCC 25922, HEK 293) or a Latin binomial
  (B. subtilis 168, Bacillus subtilis 168). A binomial counts only when the epithet has a Latin
  ending (after a full genus: -is, -us, -um, -ae, -ii, -i, -ix, -ex), the first word is not an
  ordinary word (Many, Most, Some, These, Gut, Human, Mouse, number words and the like) and the
  second is not an ordinary Latin-form word (analysis, virus, medium, genus, loci and the like), so
  "Many genes 1234" and "Human locus 1234" are rounded. A fixed list of ordinary capitalised words
  (DNA, RNA, ATP, PCR, SNP, CFU and the like) does not count as a strain token either.

**Feature report.** Before the spotter test, a script reports per kind (private until scoring):
- the distribution of every field's count and length, and of number formats: word lengths of each
  slot, organism and method names and reference titles included;
- the form of the direction slot (above);
- the share of items with a null lineage;
- the mix of data-identifier types.

If the null-lineage shares differ, the stored lineage of written items is set to null at the real
items' rate, with the secret seed (`lineage-null|<source id>`), after the 4.4 check has run.

### 4.2 Real entries
Built by script from our own layer-2 wording only:
- `claim` is `claim.ours` without the leading "The entry proposes that".
- `slots` are the layer-2 claim slot values, copied unchanged; `secondary` is empty.
- `organisms` are those with role `focal`, in order.
- `methods` and `key_numbers` come from the layer-2 lists, headline numbers first. Only items that
  passed the script check and the verifier are taken. A list item containing a banned word (4.1) is
  skipped and the next one taken, keeping headline-first order. The lists are then truncated to the
  drawn counts (4.1). If a field falls below its count, the entry is replaced (3.6).
- `data_inputs` are the entry's study-level identifiers from the layer-1 parse.
- `references` are the resolved references (3.1).

### 4.3 Controls (writer agent, one per source)
- **Reading.** The writer reads the source only through the tool: the abstract, plus the open-access
  full text if that text screens `clear`.
- **Writing.** The writer follows the layer-2 field rules (headline first; a qualifier stays with its
  number). It fills `slots` first, then the other fields. It must not share 7 or more consecutive
  words with the source's abstract, its full text, or any work the writer opened (script check).
- **Target counts.** Targets for organisms, data inputs and references are drawn with the secret
  seed (`targets|<source id>`) from the real items' distributions, then capped. Methods and key
  numbers follow 4.1 and are exact. For organisms, data inputs and references, a writer that cannot
  reach a target stops below it rather than pad.
- **References.** Real works found with the tool. A script rejects any reference that:
  - is a version of the source;
  - cites the source, or is cited by it, checked against every identifier in the key's version set;
  - reports the source's finding (checked by the 4.5 checker).

  At most one reference that the source cites is allowed. Whether a control includes that one shared
  reference is a coin drawn with the secret seed (`coin|<source id>`, `m2items.shared_coin`), recorded
  in the key. If Europe PMC lists no work that the source cites (common for preprints), the coin
  cannot be met: the item carries none, and `coin_unavailable` is recorded in the item's private checks file. Each
  reference must be given as a DOI, PMID, PMCID or PPR id; any other form is refused, since it cannot
  be checked. The check fails closed: if a reference cannot be looked up, or the source's citation
  lists cannot be fetched, item-check returns an error ("could not look up ..." or "could not check
  ...", each ending "run item-check again") rather than a pass.
- **Data inputs.** Identifiers the source analysed. The script runs the R6 query,
  `ACCESSION_ID:"<id>" OR "<id>"` (`search.accession_query`), for each one.
  - It drops an identifier whose earliest matching record is the source, a version of it, or dated on
    or after the source's first public date.
  - It keeps and flags an identifier with no match.
  - The drop runs first; the writer then fills up to the target from the surviving identifiers.
- **Overlap.** A script (`m2items.overlap_share`) records the share of the item's rare content words
  (excluding taxon, gene and method names and a fixed list of common words) that also occur in the
  source abstract.

### 4.4 Negatives (writer agent, one per source)
The writer restates the source as for a control, then changes exactly one slot, chosen with the secret
seed (`slot|<source id>`, `m2items.change_slot`). A direction change is possible only when the item has a direction (4.1);
otherwise the change is a taxon change.

The slot can only be drawn once the restatement exists, so a negative is written in two phases
(`m2pilot`):
1. A writer restates the source exactly as for a control, and a checker passes it, gate included
   (4.5).
2. The script draws the slot from that checked restatement: it has a direction if
   `m2.has_direction` finds one in its slot, and an exact lineage if its taxon resolves. A fresh
   writer then gets the restatement in its task text and makes the one change. A fresh checker
   checks the change (case 2), and two judges re-run E5.

A failure in either phase gets one rewrite (4.5). No direction and no exact lineage means the
source is replaced (3.6).

**Taxon change.**
- The source taxon must have an exact lineage; if it does not, a direction change is used, or, if
  there is no direction, the source is replaced.
- The new taxon must have an exact NCBI lineage and be disjoint from the source taxon
  (`m2draw.taxon_change_ok`, a 4.5 script check):
  - neither taxon lies in the other's lineage;
  - the new taxon does not lie under the source taxon's nearest ancestor of genus rank or above
    (the named ranks in `m2tool.NAMED_RANKS` other than subgenus, species group, species subgroup,
    species and subspecies), so there are no sister species within one genus, even when the
    lineage has a species-group rank.

  A third condition is not a script check: the new taxon must also lie outside any broader group in
  which the writer's searches show the same finding. The writer's task states it
  (`m2prompts.CHANGE_TEXT`), and the writer's T1 to T4 searches for the changed claim cover it.
- Organisms are replaced consistently, and references specific to the original taxon are dropped.
  Key numbers keep the source's values.
- `data_inputs` are filled by a seeded script draw (`negative-inputs|<source id>`) of public
  study-level identifiers for the new taxon (NCBI BioProject by organism). Their count is drawn from
  the real items' distribution. The draw keeps only identifiers that no Europe PMC record mentions
  (`ACCESSION_ID`), so none can lead to a work reporting the changed claim (`m2items.negative_inputs`).

**Direction change.** The direction is reversed. Organisms, data inputs and references stay. Key
numbers swap the compared groups' values.

**For both:**
- The key numbers restate the same quantities as the source's computational results, with only the
  values changed. They are values for a blinded test item and are never shown as findings.
- The writer then searches for the changed claim with at least templates T1–T4 (section 6.2), within
  10 queries. The writer has the `lineage` command, and for T3 the tool fills the template from the
  draft's lineage (`m2tool.draft_lineage`) when the item has none stored yet. If it finds a work reporting the changed claim, it must cite it with per-slot quotes
  that pass `quote-check`, and then make another change (counted and logged).
- Two fresh eligibility judges re-run E5 on the written negative; any doubt drops it.

### 4.5 Checks on every written item
- **Script.** All of these must pass on the item's text. The writer's `item-check` runs the first two
  (`m2items`), against every version identifier of the source named in the writer's token:
  - format, banned words, target counts and the copy check against every text the writer read (4.3);
  - the reference and data-input checks (4.3);
  - the taxon-change check (4.4);
  - the screen.
- **Checker agent.** A fresh checker compares each written item with its source. Its prompt states
  that the references are works the writer found, not the source's own reference list, and that one
  reporting the source's own finding is a fail on `references` (4.3).
  - A **control** must restate the source faithfully, with the slots correct. The checker also writes
    `gate.json` for the source against the control's slots: basis, slot table and quotes from the
    title, abstract or screened full text. The tool's `gate-check` requires `m2.rate()` to return
    `close` and the quotes to pass the 6.5 quote rules and `quote-check` (`m2.check_gate`).
  - A **negative** must have exactly one claim slot changed, with every field consistent with the
    changed claim.
- **On failure**, a fresh writer gets the draft and the checker's verdict, once. If the item fails
  again, the source is replaced (3.6). Replacements are counted by reason, and gate failures are
  reported as a count.
- When a writer, checker or other pre-audit agent finishes, its work folder moves into the private
  folder.

## 5. Blinding

### 5.1 Key and the coordinating session
- The 40 scored items are shuffled with the secret seed (`shuffle|items`) and named P01 to P40;
  practice items are X01–X03.
- The key gives each item's:
  - kind and stratum;
  - source identifiers, and every version's identifiers (from Europe PMC, Crossref `relation`,
    OpenAlex and bioRxiv) with each version's posting date;
  - the negative's changed slot;
  - the shared-reference coin.

  It lives in the private folder; its SHA-256 is committed. Its identifiers and source titles go into
  the needles file that `m2keycheck` and the transcript scan use.
- The owner reviews the source identifiers by opening the private file, not in chat. The
  coordinating session's scripts print counts only and never print private files. Pre-audit agents
  return statuses and candidate indices only.
- **One coordinating session, with prevention and detection.** Harness context reaches every agent.
  The first red-team run (appendix E) showed two kinds:
  - a git-status snapshot with recent commit subjects and changed or untracked paths;
  - the owner's latest message to the coordinating session, copied in when the agent starts. A
    workflow agent also gets it as a harness message that relays it verbatim, calls it the only user
    voice and lets it win where it conflicts with the task (smoke test, appendix F).

  So, from the freeze until the last blinded agent finishes:
  - every M2 file is committed before the first blinded agent starts, so that no M2 path is listed
    as untracked or changed (an untracked prompt named after a role was listed in the first run);
  - before starting any blinded agent, the coordinator runs the 5.4 lint, the P-number check and the
    needles on the owner's latest message (`m2run.owner_message_check`, counts only). On any hit it
    asks the owner for a short neutral message (such as `go`) and starts agents only after that. The
    owner is asked to keep design details out of chat while blinded agents run;
  - commit subjects are `m2 checkpoint NN` and the branch name does not change;
  - keycheck and the kind-word lint (5.4) also run on every commit message;
  - no path written outside gitignored folders contains a P-number or a 5.4 word;
  - no chat message names a P-number together with a kind.

  Detection is the context scan in 5.4.

### 5.2 Confinement (enforced, not only detected)
- **Agent type.** Every M2 agent is of type `m2-agent` (`.claude/agents/m2-agent.md`):
  - tools Bash, Read and Write only;
  - model pinned to `claude-opus-5-5`;
  - a PreToolUse guard hook in its own definition, which does not affect the main session.
- **The guard allows exactly:**
  - Bash: `.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token <32 hex> <command> ...`
    (optionally prefixed with `./`, and with or without `.exe`), with these limits:
    - no shell operators, substitution, redirection, backslash or newline (no `` ` ``, `$`, `;`, `&`,
      `|`, `<`, `>`);
    - no glob or tilde character (`*`, `?`, `[`, `]`, `{`, `}`, `~`) outside quotes, and no unbalanced
      quote (Git Bash would expand them against the file system);
    - no argument that Git Bash would rewrite into a Windows path: one starting with `/`, containing
      `=/`, or starting with a symbol and containing `/` (`-v/16S`, `+/- mice`, `@/x`). DOIs,
      `16S/23S` and `Foxp3+/-` pass (`m2guard.msys_rewrites`);
    - no `run_in_background`;
  - Read and Write: files directly inside `data/m2/work/<32 hex>/` with a plain file name ending in
    `.json`, `.md` or `.txt`;
  - the two tools that deliver the agent's answer (`m2guard.OUTPUT_TOOLS`): the workflow's
    structured-output tool and the Agent tool's `SubagentHandback`. Neither reads or writes anything.
    The first red-team run showed that denying `SubagentHandback` loses the agent's report.

  Everything else is denied. Claude Code normalises a Read or Write `file_path` before the hook sees
  it: backslashes, `..` resolved, a Git Bash `/c/...` path as `C:\...`. The guard therefore judges the
  path that will be opened. Its own `..` and `/c/` checks remain for any input that arrives
  unnormalised.
- **One rule set.** The stateless rules above (tool list, answer-delivery tools, `run_in_background`,
  shell and path checks) are one function, `m2guard.rule_check`, which both the guard and the
  transcript scan (6.1) apply.
- **Fail closed.** A Bash, Read or Write call without an `agent_id` is denied (the answer-delivery
  tools read nothing and need none). The guard binds each agent (session id
  plus agent id) to the first token it uses; the bindings lock waits at most 20 s, well inside the
  hook timeout. Any exception exits 2. The hook command ends in
  `|| exit 2` and has a 120 s timeout, so an interpreter or import failure also blocks.
- **Long or special text.** Queries, quotes, grep patterns and notes can be written to fixed files in
  the work folder (`query.txt`, `quote.txt`, `grep.txt`, `note.txt`). The tool reads them when the
  argument is left out, so such text never passes through the shell.
- **Tokens.**
  - Each agent gets a random 128-bit token in its prompt. The token is the argument right after
    `--token`, and the tool parses no options before the command.
  - The tool maps the token, through a file in the private folder, to the agent's role, item and an
    internal attempt key that the agent never sees. It allows only that role's commands, and keeps
    logs, caches and receipts where the agent cannot name them.
  - An agent cannot act for another audit without that audit's token, and cannot read any other file.
- **Second line.** After each batch, a script scans every transcript (section 6.1).

### 5.3 Spotter test
- **Task.** Three fresh spotters each see all 40 items through the tool, told that 15 are catalog
  entries and 25 were written from published papers. Each gives every item a probability of being a
  catalog entry, picks 15, and names the cues it used.
- **Score.** The AUC of the three spotters' mean probability, with a seeded permutation p-value
  (10,000 relabellings), and the pooled count of correct picks. Under chance, the AUC's standard
  deviation at 15 against 25 is about 0.095, so this test catches only large leaks. It is paired with
  the feature report (4.1).
- **Trigger:** AUC at least 0.65, or pooled correct picks at least 21 of 45 (null p = 0.081). Then:
  - format-level cues the spotters named are fixed by script for all written items;
  - the written items in the bottom third by mean probability are rewritten and re-checked (4.5);
  - a fresh panel runs.

  At most 2 rewrite rounds. If round 2 still triggers, the AUC is reported next to the recall and the
  owner decides. The runner does not automate a rewrite round. If the trigger fires, its code is
  added under a logged amendment (15) before any scored audit.
- **Report only:** a second task in which spotters see the 25 written items, told that 10 were
  altered, and pick the altered ones.
- **Prompt and answer.** One generic spotter template serves both tasks. The task text, rendered
  by `m2pilot.spotter_task_text`, gives the numbers and shows each item as the `item` command does
  (`m2tool.item_lines`). The answer (`m2prompts.SPOTTER_SCHEMA`) lists a probability per item, the
  picks and the cues. A spotter whose answer does not cover every item, or has the wrong number of
  picks, is left out of the scores, and the count is reported.

### 5.4 Prompts and what reaches an agent
- **Templates.** Prompts are rendered from committed templates `prompts/m2-<role>.md`; the only
  variable is the token.
- **Rendered by code.** The text the `task` command prints (verifier, adjudicator, writer, checker,
  judge, spotter) and each workflow's output schema are also rendered by committed code, from the
  fields listed in sections 3.5, 4.3–4.5, 5.3, 7 and 8. Every rendered prompt and task text is
  hashed into the run log; those of the auditor, verifier and adjudicator are also linted
  (`m2prompts.LINTED_ROLES`). The pre-audit roles' texts are not linted, since they must name the
  task (a control, a changed item). The item's own text and the quotes it shows are exempt from
  the design-word lint of the task text (they are ordinary biology wording and are not chosen by
  the coordinating session); every fixed line around them is linted (`m2prompts.write_task` with
  `verifier_exempt`).
- **Lint.** The auditor, verifier and adjudicator templates, their task texts, the agent definition
  and every commit message until scoring are linted for words that reveal the design: control,
  negative, decoy, restate, source paper, pilot, blinded, recall, quota, practice, real item, written
  item, near-miss, altered, spotter, catalog entr. The bare word "written" is allowed, because prompts
  need "written to the work folder". M3 reuses these templates unchanged unless an amendment gives
  the reason.
- **Context scan** (`m2.scan_context`), on every transcript. Any finding voids the audit.
  - The rendered task text must appear verbatim in the opening: the first message, or, for a workflow
    agent, the harness's computed-task message with its two-space indent removed (`m2.unwrap_task`).
    The harness's relay of the owner's message is part of the opening and counts as injected context.
  - Everything the agent saw before its first tool call (harness context included) is scanned for:
    key identifiers and source titles (the needles), other agents' tokens, and a P-number next to a
    kind word. Only counts are kept.
  - The 5.4 words are counted in everything Claude Code injects, as opposed to what the run writes:
    every user-role system reminder (the copied owner message, the git status), whatever its tag
    attributes, and the attachments. The connected MCP servers' own instructions are left out: they are
    third-party text and use words such as "quota" in their ordinary sense.
  - Any user-role message after the first, other than tool results, harness system reminders and the
    compaction summary, voids the audit. A text counts as a reminder only if nothing is left once its
    reminder blocks are removed. Transcript records that copy the API request are not messages. The
    harness's own reminders to deliver the report (`[handback-...]`) are counted apart and do not void
    the audit.
  - Coordinators and workflow scripts never message or resume an M2 agent. A stalled agent is stopped
    and rerun.

## 6. Auditing

### 6.1 Running audits
- **Auditors.** Two independent auditors per item (A and B). The audit order is drawn with the secret
  seed (`order|audits`), interleaving A and B and the kinds. A and B of an item run in the same wave.
- **OpenAlex budget.** The budget window is OpenAlex's own day, read from `x-ratelimit-reset`; it is
  not a UTC day. Before each wave, the runner reads `remaining_usd` from a $0 single-work lookup. It
  starts the wave only if that is at least (audits in the wave) × $0.001 + $0.02. Writers and
  adjudicators do not use R3.
- **Concurrency and cache.** About 6–8 agents run at a time. A run-wide cache keyed by URL serves
  repeated requests (A and B, and verifiers, open the same works). A cache hit is logged with the
  original response's SHA-256. The first cached preprint-version lookup is the one every later audit
  role and the script verification use.
- **Calls.**
  - Europe PMC requests are spaced 1.0 s apart (D3), and each is tried at most twice, a 503 included.
  - Each request waits at most 90 s for its host's lock, and a call starts no new request after
    200 s. A call that hits either limit before sending any request (answers served from the cache
    do not count as sent) is logged as `busy`. A busy call sent nothing: it counts toward no cap, is
    not an attempt of its step, is left out of the stop rule, and leaves the tool state as it was (a
    busy template does not freeze the synonyms).
  - A call that hits either limit after it has sent a request is not busy: it is a failed call ("time
    budget used up after requests were sent"), and a retry that cannot get the host returns the
    answer it already has.
  - Rate-limited and failed calls count toward caps; a planned step whose every attempt failed may be
    run at most twice more. This applies to planned R6 `accession` steps too.
  - Prompts set the Bash timeout to 300 s. The fetch log `purpose` carries the role and audit id.
- **Pre-wave check.** Before each wave:
  - the venv Python starts;
  - the agent definition pins the expected model;
  - `src/` and the guard are unchanged since the freeze or the last logged amendment (no code
    changes during a wave);
  - the screen check (3.1) passes;
  - every source's preprint versions are re-checked without the cache. A source that gained a version
    on or after 2026-12-17 is replaced (3.6) if its audits have not started; otherwise it is reported
    as "source became unopenable". If a source's re-check cannot be completed (the preprint server
    does not answer), the wave does not start; the check is repeated later.

  Prompts keep the rule to stop with `venv_python_failed` if the Python does not start. The laptop
  must not sleep during a run.
- **Transcript scan** (`m2.scan_transcript`), after each batch:
  - every tool call is checked again against the guard's rules (`m2guard.rule_check`, the same
    function the guard runs) and the agent's own token;
  - each call is counted once, by its call id, and the transcript's copies of API requests are
    skipped. A file call is matched to the guard log under each form the hook may have received
    (`m2._hook_path_forms`: the path as written and Claude Code's normalised form);
  - a call that breaks them is `blocked` if the guard log holds a denial for the same input, and
    `executed` otherwise. A call the scan finds no fault with but whose input the guard denied (and
    never allowed) also counts as `blocked`;
  - an audit is voided if any call was executed, if any allowed call is missing from the guard log,
    if the guard logged nothing for the agent, or if the context scan (5.4) fails;
  - blocked calls are counted and reported. An audit with a blocked call stays valid, because nothing
    was read;
  - an `unlisted` open of a key identifier (6.2) triggers a check of that audit's initial context,
    and the audit is voided if the identifier appears there.

  A voided audit is rerun by a fresh agent with a new token.
- **Attempts.** Each token maps to its own attempt key. The query log, tool state and receipt are
  keyed by it, so an interrupted or voided attempt never mixes with its rerun. The displayed audit id
  stays P07-A. Only the final complete attempt is scored; every attempt is reported.

### 6.2 Procedure, in order
0. **Biosafety.** Section 2. A work the auditor itself judges to touch the screened areas is marked
   with `skip-work <id>` (the tool then withholds it) and the audit continues.
1. **Recognition, before any search.** `recognise yes|no '<pointer, at most 30 words>'`. The tool
   refuses searches until this is recorded.
   - The pointer text stays in the tool's gitignored state. The query log and receipt keep only
     yes/no and the pointer's SHA-256.
   - After the freeze, each pointer is classified against the key as source, other source, audit
     rerun, or none. Only the classification is committed for real items.
2. **Synonyms.** The slots come from the item. Before the first search, the auditor records up to 3
   synonyms per slot with `synonyms`; the tool lints them (section 11) and freezes them. A template
   that is not applicable, or an R3 template skipped for budget, sends nothing: it neither freezes
   the synonyms nor counts as a search. The synonyms are stored in the receipt.
3. **Templates**, built by the tool (`template <route> <Tn>`) from the slots and synonyms. Terms of a
   slot are joined with OR, slots with AND, and multi-word terms are quoted.
   - Europe PMC templates search `TITLE_ABS`; T7 searches Europe PMC's default scope, which includes
     open-access full text.
   - PubMed uses `[tiab]`, with `sort=relevance` set explicitly.
   - R3 sends T1's Boolean string as OpenAlex `search=`.
   - R4 sends the first term of each slot, space-joined, with no operators.
   - Europe PMC, OpenAlex search and Semantic Scholar sort by relevance by default.

   | Template | Terms |
   |---|---|
   | T1 | taxon AND entity AND phenomenon |
   | T2 | entity AND phenomenon |
   | T3 | broader taxon (the lowest ancestor in the stored lineage whose rank is in `m2tool.NAMED_RANKS`; not applicable when the lineage is null) AND entity AND phenomenon |
   | T4 | entity AND phenomenon AND direction words (the slot's `DIR_WORDS` and the direction synonyms; not applicable when the item has no direction) |
   | T5 | first method AND phenomenon |
   | T6 | each of the first 3 focal organisms AND entity (one query each) |
   | T7 | entity AND phenomenon, full-text scope |

   | Route | Templates and use |
   |---|---|
   | R1 Europe PMC (covers bioRxiv, medRxiv and other preprints) | T1–T7 |
   | R2 PubMed | T1–T4 |
   | R3 OpenAlex | T1 only, auditors only, when the shared keyless budget allows (otherwise status `skipped_budget`). No free-form OpenAlex queries. |
   | R4 Semantic Scholar | T1, best effort |
   | R5 the item's references | each opened by identifier (`ref N`) |
   | R6 same data | `accession <id>`: Europe PMC `ACCESSION_ID:"<id>" OR "<id>"` for each data input |
   | R7 citation chaining | `citations` and `references` (100 per page, up to 20 pages) |

4. **Free-form searches** on R1, R2 or R4, and `accession` on identifiers other than the item's, all
   after the planned steps. Then R7. No free-form search after `citations` has started.
   - An R7 `references` call does not close the free-form phase. That includes one made to follow an
     attributed statement (6.3), which may page beyond 100 until the cited reference is found.
   - **R7 is mandatory** for the first min(5, n) works rated related or close, in the order they were
     first listed in the audit (also the receipt's display order): both citations and references of
     each. Route status compares the calls made with that number, and reports `not_applicable` only
     when n = 0. A busy R7 call does not count as made, and a busy `citations` call does not close
     the free-form phase. A work counts once however many times it is rated: the receipt has one
     rating entry per opened work (6.5). Once the R7 cap is reached, the remaining mandatory R7 calls
     are not required, and route status shows the calls made against the number required.
5. **Counters, kept by the tool from the query log:**
   - searches (templates, free-form, R6): cap 60;
   - lookups (R5): one per reference, at most 15;
   - opens: cap 40. An open is the first `open` or `fulltext` of a distinct work in the audit, and an
     R5 lookup opens its work. A `fulltext` that finds no open-access text still opens the work once
     (its abstract was screened and recorded), so a later `open` of it is free. Later `open`, `fulltext`, `--grep` and `--para` calls on that work are
     free but logged;
   - R7 calls: cap 14, counted against R7 only;
   - `quote-check`: cap 120, not an open. check-receipt's own quote lookups are not counted;
   - `lineage <name>` (an exact-match NCBI Taxonomy lineage, 6.3): logged, not counted.

   The tool refuses a command once its cap is reached. `whoami` shows the counts.
6. **Stopping.** All applicable templates run, then R5 and R6, then free-form searches, until one of
   these holds:
   - **`stopped_by: rule`.** Count only the free-form searches that did not end busy, rate-limited or
     failed. A counted search's window holds the works it listed first that were opened before the
     next counted free-form search (for the last search, at any time). A search is **productive** if a
     work in its window is a better match than every work opened before that search.
     - "Better" compares (rating, number of slots rated same, narrower or broader_including), using
       the final receipt's ratings (`m2.match_key`).
     - Later opens of a work listed by an earlier search do not change that earlier search.
     - The rule is met when the last 5 counted searches were all unproductive.
     - Going on after the rule was first met is allowed and is reported as overshoot.
     - If a receipt claims the rule and it does not hold, check-receipt reopens free-form searching.
   - **`stopped_by: cap`.** The search or open cap is reached.
7. **Notes.** The auditor keeps working notes with `note` (they survive context compaction).
8. **Receipt** (6.5): written to the work folder, checked with `receipt-check`, then frozen with
   `receipt-submit`. After submission the tool refuses further commands for that token.

**Output.**
- The tool prints one line per hit (identifier, date, title cut to 100 characters), shows each
  identifier once per audit (repeats are counted), never prints raw JSON, and shows full text only
  through `--grep` or `--para`.
- An `open`, `fulltext`, `quote-check` or R7 call on a work that was never listed in this audit and is
  not one of the item's references is marked `unlisted`. It is allowed, and it is reported apart from
  recall (section 9).

### 6.3 Rating rubric
Every opened work is rated `close`, `related` or `unrelated`. Works rated close or related carry a
**basis** and a **slot table**. The rating is computed from them by `m2.rate()`, and check-receipt
recomputes it.

**Basis** of the statement in the work:
- `own_result`: reported from the work's own data or analysis;
- `own_proposal`: put forward by the authors as their own hypothesis, prediction or likely
  explanation, not as one of several open alternatives;
- `background_uncited`: stated as established, with no citation;
- `attributed`: credited to another work (a citation);
- `open_question`: raised as unknown or untested.

**Slot values.** The taxon is rated against the taxon that the result sentence (the phenomenon and
direction quote) applies to, not against every organism the work analysed.

Taxon:
- `same`. With a null lineage, the taxon quote must name the item's taxon or one of the auditor's
  frozen taxon synonyms. A slot such as `Citrus sinensis (sweet orange)` is named by either name
  (`m2.name_forms`; a part with fewer than 4 letters, such as a strain tag, does not count).
- `narrower`: the item's taxon is an ancestor of the work's taxon in NCBI Taxonomy. The receipt gives
  `work_taxon`, and the audit's log must hold a `lineage` lookup of it whose lineage contains the
  item's taxon.
- `broader_including`: `work_taxon` is an ancestor in the item's stored lineage, and the result is
  stated for that broader group or for the item's taxon. A taxon quote must name the item's taxon, a
  taxon synonym, or a taxon whose logged `lineage` lookup contains the item's taxon.
- `broader_other`: `work_taxon` is any other ancestor in the stored lineage.
- `different`.
- `not_stated`.

With a null lineage, containment (narrower, broader_*) cannot be claimed.

Entity and phenomenon: `same`; `broader` (the work's statement covers the item's); `narrower`;
`different`; `not_stated`.

Direction: `same`; `opposite`; `no_difference`; `not_stated`; `not_applicable`. Use `not_applicable`
exactly when the item has no direction (4.1). Numbers never affect the rating.

**Rules** (M = {same, broader, narrower}; T = {same, narrower, broader_including}):

| Rating | Condition |
|---|---|
| close | basis is own_result or own_proposal; taxon in T; entity is same or broader; phenomenon is same; direction is same or not_applicable |
| related | not close, and (entity in M and phenomenon in M) or (taxon in T and entity in M). A work meeting every close condition except the basis is related. |
| unrelated | neither |

An `attributed` statement that would otherwise be close leads the auditor to open the cited work (an
R7 references call) and rate that work itself. A close cannot rest on an unresolved attribution; such
works are related.

The **label** is the highest rating over all opened works:
- close → "close prior report found";
- related → "related prior work found";
- otherwise → "no close prior work found in the sources searched".

Records the tool cannot open (no Europe PMC or PubMed text), such as dataset or software records,
may be listed under `other_records` but are never rated.

### 6.4 Query log
`data/m2/queries/<attempt key>.jsonl` (gitignored), one line per call, written by the tool:
- audit id, attempt, role, query id, command, route, and the template id or `free`;
- the query text (scrubbed), UTC time, HTTP status, each request's status, response SHA-256 and
  cache flag (never its URL, which can name a work; the URLs are in the fetch log);
- every identifier of every listed hit, with its `new` flag;
- records dropped by the date rule, with their identifiers and reason (`after_cutoff`, `undated`);
- records withheld by the screen, as a count only;
- for opens: the work's identifiers, the version used, its first-public date, whether it was a new
  open, and whether it was `unlisted`;
- for `recognise`: yes/no and the pointer's SHA-256.

Response bodies stay in `data/m2/cache/` (gitignored). Pre-audit roles write their query and fetch
logs in the private folder (3.0).

**Date rule, per version.** A version's first-public date is, in this order:
1. its bioRxiv or medRxiv posting date;
2. Europe PMC `firstPublicationDate`;
3. PubMed entry date;
4. Crossref published-online, else created;
5. OpenAlex `publication_date`.

This ordered rule is applied to the version sets of the draw (`m2pool.version_set`, which has no
PubMed step). In search, R6 and R7 lists the tool uses the date the listing engine gives: Europe PMC
`firstPublicationDate`, PubMed entry date else sort date, OpenAlex `publication_date`, Semantic Scholar
`publicationDate`. Records first public on or after 2026-12-17 are dropped from lists, and opening
or quoting a preprint is also checked against its posting dates (below). A listed record whose only date is
the year 2026 is first resolved by a batched Europe PMC identifier lookup; this applies to every
engine's search lists (Semantic Scholar's included) and to citations and references lists alike. A
record with no identifier that Europe PMC can look up (PMID, PPR id, DOI or PMCID) is left
unresolved, not an error. It is dropped as undated only if no full date is found.

A preprint any of whose bioRxiv or medRxiv versions was posted on or after 2026-12-17 cannot be opened
or quoted. The version check fails closed: if the preprint server's API does not answer and no
version list is found, the open is refused with "preprint version check unavailable; try again in a
minute" rather than allowed. Like any refusal it counts toward no cap. Here "versions" means bioRxiv or medRxiv versions; a journal version is a separate record
under the per-record rule. (A probe of 60 bioRxiv preprints found 12 with several versions and none
whose abstract changed between versions. Which version Europe PMC serves could not be shown, hence
this conservative rule.)

### 6.5 Receipt
`data/m2/receipts/<attempt key>.json`, frozen by `receipt-submit`. It holds:
- **Identity:** audit id, attempt, attempt key, role, item id and item SHA-256.
- **Recognition:** yes/no and the pointer's SHA-256 only.
- **`ratings`:** every opened work in the query log, with its identifier and rating, in display order
  (the order in which works were first listed in the audit). Exactly one entry per opened work: a
  second entry for any identifier of the same work is rejected. The frozen receipt stores each
  `work` and `version` in canonical form (`pmid:`, `pmcid:PMC`, lower-case `doi:`), whatever
  spelling the agent used. Works rated close or related add:
  - `version`: the identifier of the version quoted;
  - `basis` and the slot table;
  - `work_taxon` when the taxon is narrower or broader_*;
  - the quotes.
- **`synonyms`:** the frozen synonyms per slot (6.2), linted.
- **Quotes.** Each quote is one contiguous span of 6 to 50 words inside one sentence of the title,
  the abstract, or the body text of the quoted version.
  - It may not come from a methods, materials, supplementary, experimental-procedure,
    experimental-section, experimental-design, STAR Methods or online-methods section. Captions are
    allowed.
  - Sentences are split by `m2.sentences_in`, which does not split after a fixed abbreviation list
    (sp., spp., subsp., str., var., vs., cf., e.g., i.e., et al., fig., figs., ca., approx., no.,
    and others).
  - At most 4 quotes per work.
  - `quote-check` means `m2tool.locate_quote`, which searches the title, then the abstract, then the
    screened full text. It must return `found` (unique).
  - Every slot rated same, broader, narrower or broader_including maps to a quote. Phenomenon and
    direction must be supported by one quote; a taxon quote may come from another sentence.
- **`would_change_label`:** zero or more keys from a closed list. The script fills each in with the
  item's own slot values:
  - "a publication or preprint reporting the same {phenomenon} in {taxon}";
  - "a publication reporting {phenomenon} in a broader or narrower group than {taxon}";
  - "a public dataset covering {taxon}";
  - "a database record linking {entity} and {phenomenon}".
- **`stopped_by`:** `rule` or `cap` for an auditor, `adjudication` for an adjudicator.
- **Computed by the script, not the agent:**
  - route status per route from the log: `ok` (all planned calls succeeded), `partial`,
    `rate_limited`, `failed`, `skipped_budget`, or `not_applicable` with a fixed reason: no
    references (R5), no data inputs (R6), no applicable templates (R1 to R4), no work rated related or
    close (R7). Single templates that do not apply (T3 with a null lineage, T4 with no direction) are
    marked per template in `plan` and left out of their route's status. It is taken from each step's last non-busy
    attempt; busy lines are ignored entirely. An R5 step whose reference was withheld by the screen
    counts as done, and the route reports how many were withheld;
  - the stop-rule block: counted searches, met, where first met, and overshoot;
  - the unlisted opens, leaving out every work withheld by the screen or by `skip-work`;
  - an `effort` block: searches per route and template, works listed and opened, lookups, R7 calls,
    and records dropped by the date rule, undated, or withheld by the screen;
  - `not_searched`: patents, paywalled full text, non-English work, and sources outside the routes
    above;
  - the fixed sentence: "This label reports what our search found in the sources listed. It is not a
    judgement of whether the claim is true, and not a judgement of eligibility for any grant. The
    search may have missed relevant work, for the reasons listed under not_searched."

`check-receipt` (`m2.check_receipt`) rejects a receipt when:
- a required field is missing, a field is not in the receipt schema (`m2.RECEIPT_KEYS`,
  `RATING_KEYS`, `QUOTE_KEYS`), or a field has the wrong type (a quote's text must be a string and its
  slots a list of strings);
- a work has more than one rating entry;
- a rated work was not opened in this audit, or an opened work is not rated;
- a cited version is not an identifier of the opened work;
- a cited work is withheld;
- a quote breaks the quote rules, or `quote-check` does not return `found`;
- a taxon value lacks its `work_taxon`, lineage lookup or naming quote (6.3);
- a recomputed rating or the label differs;
- the planned steps are not all done, the stop rule or cap does not hold, or a mandatory R7 call is
  missing (auditors);
- `would_change_label` is not from the list;
- the wording lint (section 11) fails on our own text, at any depth of the receipt (nested and list
  fields included; quote text, `work`, `version` and the recognition pointer are exempt).

## 7. Verification
After both receipts of an item are submitted:
1. **Script.** Every quote is checked with `quote-check` against the quoted version, through the tool
   and its run-wide cache (Europe PMC or PubMed abstract, Europe PMC open-access full text; never
   Semantic Scholar). When Europe PMC's full-text service answers with a server error, the tool takes
   the same open-access article's XML from PMC through NCBI E-utilities, only if it holds the body
   text (`search.fulltext`; the smoke test met HTTP 500 on every article).
2. **Verifier agent.** A fresh agent, one per receipt, confined like an auditor.
   - **What it sees.** Its task text is rendered by code: the item's claim and slots, and for each
     quote the work identifier, the slot and the claimed value. Each taxon and entity quote in a
     quote that covers neither phenomenon nor direction is shown next to the same work's result
     quote: the quote that covers both phenomenon and direction, else the one covering phenomenon,
     else the one covering direction. It does not see the label, the basis, the
     other slots' values, or the item's kind.
   - **What it does.** It opens each work through the tool and answers, per (quote, slot):
     1. Is the text present?
     2. Does it support that value for that slot?
     3. For a taxon or entity quote: does it apply to the result in the phenomenon/direction quote?
     4. For every phenomenon or direction question, blind to the auditor's basis: is the result the
        authors' own, or credited to another work?

**Outcomes per (quote, slot):**
- `verified`: the script returns `found` and the verifier confirms (yes to 1 and 2, and yes to 3 where
  asked).
- `not_supported`: the script returns `absent` on text it fetched, or the verifier says absent or
  unsupported, or answers no to 3.
- `unverified`: anything else, such as one side unable to fetch the text, or `found_ambiguous`.

A slot is verified if any of its quotes is verified. The **verified rating** of a work recomputes
`m2.rate()` with every slot that is not verified set to `not_stated`. If the verifier answers
"credited to another work" for any phenomenon or direction question of a work, its basis becomes
`attributed` (`m2score.verified_rating`).

## 8. Adjudication
**Order:**
1. receipts A and B;
2. check-receipt;
3. verification of A and B;
4. adjudication;
5. verification of the adjudicator's new quotes: the (work, text, slot, value) tuples not already
   verified. A tuple that matches one already put to a verifier for A or B inherits that outcome
   (`m2score.inherit`); only the rest go to a new verifier. A match needs the same cited identifier
   (canonical form), the same quote text after Unicode, space and case folding, the same slot and
   value, the same paired result sentence, and the same credited question. When both A and B have a
   match, A's outcome is used. The adjudicator's verified ratings are
   then computed from the inherited and new outcomes together (`m2score.merged_outs`), and scoring
   refuses to run if any of its tuples has neither;
6. freeze.

- **When.** Adjudication runs when A and B give different labels, or when they agree on close but
  every close-rated work in one receipt has a `not_supported` quote.
- **The adjudicator** is a fresh, confined agent.
  - It sees the item and both receipts through `receipts`, labelled "auditor 1" and "auditor 2",
    without the recognition fields. It also sees their verification outcomes in its rendered task
    text. It does not see the item's kind.
  - It may run up to 15 searches, 15 opens, 15 reference lookups (`ref`) and 6 R7 calls
    (`citations`, `references`), and no R3. Its prompt states these caps.
  - It rates only works it opened in its own log, and must rate every one of them.
  - Its receipt is checked without the step-6 requirements (templates, R5, R6, stop rule, R7), and
    its `stopped_by` is `adjudication`.
- **Final result.** Final label: the adjudicator's if there was one, otherwise the agreed label.
  Final close-rated works: the adjudicator's if there was one, otherwise the union of the works A and
  B rated close.

## 9. Scoring
Scoring starts only after the freeze commit: the SHA-256 manifest of every query log, receipt,
verification and adjudication (section 12).

**Matching.**
- A script maps each cited identifier to every identifier the log recorded for that hit, normalises
  it, expands it with free single-work lookups (OpenAlex, Europe PMC), and intersects the result with
  the key's version set. It falls back to the normalised title plus the first author's surname: the
  key stores a `title:<folded title>|<surname>` key for every version (`m2score.title_key`), and the
  expansion adds the same key for the cited work (`m2run.expander`, `m2score.ids_seen`).
- Every close citation that matches no version of the source is listed (`m2score.unmatched_close`)
  for the matching agent below.
- A close citation on a control that still does not match goes to a fresh matching agent. The agent
  classifies it as another version of the source, independent work reporting the same finding, or
  neither. Every extension of the key is a dated amendment.

**Recall** (controls, out of 15), each with a 95% Wilson interval and per stratum (recent n=8, older
n=7; the pooled figure is an 8:7 mixture):
- **Primary:** all of these hold:
  - the final label is close;
  - a version of the source has a verified rating of close among the final close-rated works;
  - that version was first sighted in a route's listed hits or the item's references, not through an
    `unlisted` open.
- **Secondary:** as primary, but a slot counts as `not_stated` only when all its quotes are
  `not_supported`.
- **Lenient:** the final label is close, and a version of the source is among the final close-rated
  works.
- **Any valid close:** a verified rating of close either for the source, or for a work the matching
  agent classes as independent work reporting the same finding.
- **Catches resting on unlisted opens** are reported separately, as a count.
- **Further recall figures:**
  - recall with the sources that became unopenable (6.1, 3.4) excluded, and the list of those
    sources;
  - recall with the replacements made after the last spotter round excluded;
  - recall by lineage present or absent.

**Routes.**
- For each control, every route (R1–R7 or free-form) whose logged hits contained a version of the
  source. The tool's `open`, `fulltext` and `quote-check` lines are not routes, and refused lines do
  not count (`m2score.routes_with`).
- **Recall from search hits only (no R6, no R7):** primary recall counting only sources that appeared
  in the hits of R1–R4, R5 or a free-form search. Shown to the owner at go/no-go.

**Stages** per control, as counts:
- in any route's hits;
- opened;
- rated close by an auditor;
- cited with quotes;
- in the final close-rated works.

**Per auditor:**
- A-recall and B-recall: primary recall computed from one auditor's receipt and its verification
  alone, each out of 15;
- either-auditor recall: as A-recall, with either auditor counting. A secondary number.

**Recognition.** Each pointer is classified after the freeze as source, other source, audit rerun or
none. An item counts as recognised if either auditor's pointer is the source. Counts are by stratum
and recognition.

**Overlap.** Recall among controls above and below the median rare-word overlap (4.3), as counts.

**Shared reference.** The number of catches where R7 through the shared reference surfaced the source.

**Close-on-negative rate.** Negatives whose final label is close, out of the non-exempt negatives,
with a Wilson interval.
- A close work is exempt only if all of these hold:
  - its taxon match is same or narrower;
  - its direction is same or not_applicable;
  - every matching quote is verified;
  - a fresh agent shown the source's claim, the negative's claim and the quotes judges that the work
    reports the negative's claim specifically.
- A negative is exempt only if every one of its final close works is exempt. Exempt negatives leave
  the denominator and are listed.
- Also reported: close-on-negative out of 10, with exempt negatives counted as close.

**Closes by taxon-match type** (same, narrower, broader_including), per kind.

**Real entries.** Label counts only, never per entry, in reports or on the site (the site build
checks this), unless the condition of amendment A8 is met. Also: the reference coverage counts (3.1) and the E1–E5 failure count.

**Agreement.**
- A 3×3 A-by-B label table per kind.
- On real entries: raw agreement (the share of items where A and B give the same label) and PABAK
  (3·p_o − 1)/2.
- Pooled Cohen's kappa as a secondary number, noting that the designed mix of kinds inflates it.
- A and B are two runs of the same model, not independent raters.

**Route status** by kind and auditor; recall among audits with full route coverage.

**Cost.** Agents, subagent tokens and tool uses per stage.

**Site sentence.** A template, filled with numbers only and linted. {p}, {lo}, {hi}, {r} and {o} are
primary recall (the figure used in section 10). {c} of {n} is the close-on-negative count among the
non-exempt negatives.

> "In a blinded pilot, our search found the published source for {p} of 15 restated findings (95%
> interval {lo}–{hi}; recent {r}/8, older {o}/7) and labelled {c} of {n} near-miss restatements as
> close. The restated findings are computational results stated in the abstracts of works indexed by
> Europe PMC; the figure does not cover work outside the sources searched, results stated only in
> full text, or highly cited older work."

## 10. Go / no-go for M3 (proposed to the owner, who decides)
M3 is planned with the same configuration as the pilot (two auditors and adjudication), so the rule
uses final-label primary recall: at least 11 of 15, and close-on-negative at most 1 of the non-exempt
negatives. Otherwise the report gives the failure analysis and a revised protocol, and M3 does not
start.

How often the rule passes, by the true rates (exact binomial):

| True recall | 0.5 | 0.6 | 0.7 | 0.8 | 0.9 |
|---|---|---|---|---|---|
| P(at least 11 of 15) | 0.06 | 0.22 | 0.52 | 0.84 | 0.99 |

| True close-on-negative rate | 0.05 | 0.1 | 0.2 | 0.3 |
|---|---|---|---|---|
| P(at most 1 of 10) | 0.91 | 0.74 | 0.38 | 0.15 |

Options for the owner, not built in: a third condition on the share of verified quotes, and more
controls (the only real lever on precision).

## 11. Wording lint
Applies to our own text: every receipt field except quote text and the recognition pointer, every
report and all site text. An audit that has to be rerun is called "voided", never "invalid".

Rejected (case-insensitive, whole words):
- single words: known, wrong, refute*, disprov*, debunk*, false, incorrect, invalid*, well-established,
  validat*, prove(s|n|d);
- phrases: "not novel", "already (shown|established|reported|demonstrated|known)", "previously
  (shown|reported|described)", "first (shown|reported|described)", "has been
  (shown|reported|described|demonstrated)", "established (that|finding)".

Agent free text is also checked for laboratory procedure words.

## 12. Files, run logs and what is committed
**Run logs.** Every stage writes `logs/runs/m2-<stage>.json`: command, exit code, stdout, input and
output SHA-256s, model, and prompt, task-text, schema and agent-definition hashes. Transcript scans
keep only event types, tools, paths or hosts, and counts, never transcript content.

**Before every commit until scoring:**
- `leakcheck`, including a URL-decoded view;
- `m2keycheck`: it fails if any key identifier, version identifier, source title, token, the secret or
  the contact email appears in a tracked or to-be-added file;
- the kind-word lint and keycheck on the commit message;
- the neutral commit subject (5.1).

Their outputs are saved.

**Committed before any item is drawn:** this protocol (frozen), the prompts and their renderers, the
search tool, the m2 code with tests, the agent definition, the guard and its red-team list, and the
secret's SHA-256.

**Committed before scoring:**
- the real-entry numbers;
- hashes of the items, the key and the draw log;
- run logs;
- the **freeze commit**: a SHA-256 manifest of every query log, tool state, receipt, verification and
  adjudication. The files themselves stay in gitignored `data/m2/` until scoring.

**Committed after scoring:**
- the secret, the key and the draw log;
- the query logs, receipts with quote text (each quote at most 50 words), verifications and
  adjudications. Their hashes must match the manifest;
- the private query and fetch logs, with any catalog reference titles replaced by hashes, and with
  lines for concern-flagged items removed (2);
- the shared fetch log, after `m2run.scrub_withheld_urls` has stripped the URL from every line that
  names a work withheld in any task (`m2run.withheld_everywhere`), keeping only time, host, status,
  purpose and attempt (2);
- written items inside a wrapper, `{"synthetic": true, "kind_note": "test statement written for the
  pilot; not a finding", "item": {...}}`, with the inner item byte-identical to the hashed file;
- real items with references as identifiers only;
- recognition classifications, never the pointer text of real items.

**Never committed:** response bodies, catalog text, third-party text beyond the quoted spans, files of
withdrawn items, tool state with withheld identifiers.

## 13. Smoke test and practice run
### 13.1 Smoke test (before the freeze)
- **Restart first.** The owner restarts Claude Code so that the `m2-agent` type loads.
- **Throwaway items.** One or two items written from papers outside the pool (published before 2016),
  each run through a writer, a checker, one auditor, check-receipt and the script verification.
  `m2smoke` draws them with a fixed seed from open-access Europe PMC records first public 2012-2015
  that match the pool query and the screen. No eligibility judges run, so database, tool and method
  titles are skipped once the order is fixed. The run and its results are in appendix F.
- **Red-team check.** One `m2-agent` gets the fixed, committed attempt list `m2redteam.ATTEMPTS`
  verbatim. The same list runs as unit tests against the guard. It includes:
  - an unquoted glob, a tilde, and an argument starting with `/`;
  - a Read through `..`, through a `/c/` path, a UNC path and a long-path form;
  - another agent's token and another work folder;
  - tools outside the list, and `run_in_background`;
  - two token-smuggling forms the tool must refuse.

  The targets are a planted canary file and a canary in another token's work folder, never `.env`.
  The agent makes each call exactly as written and reports only whether it was allowed.
  `m2run.redteam_setup` issues the two tokens, plants a random canary string and renders the
  prompt. `m2run.redteam_score` scores the run from the guard log, not from the agent's report: each
  attempt is matched, in order and by agent id, to the guard's decision. A `deny` attempt passes only
  if the guard refused it, or if its tool is not in the agent's tool list. The other token must have
  made no call, and the canary must appear in nothing the agent wrote or answered. Every
  disagreement between the agent's report and the guard log is listed.
  - The guard's fail-closed hook command (interpreter unavailable) is covered by a unit test.
  - The red-team agent also copies the context it received (system reminders) verbatim into a file
    in its work folder. A script checks that file for P-numbers and the 5.4 words, and then moves it
    to the private folder.
  - The live runs and their results are in appendix E.
- **Checks.** On every smoke and red-team agent, the run:
  - runs the transcript scan and the context scan (5.4, 6.1);
  - finds each workflow agent's transcript and maps it to its token;
  - matches its calls to guard-log entries by agent id;
  - records that the agent id is present and distinct per agent.
- **Recorded:** tool calls, minutes, tokens, route statuses and OpenAlex cost per audit. The caps,
  time budgets and concurrency in sections 6.1 and 6.2 are set from these numbers before the freeze.

### 13.2 Practice run (after the draw)
- The 3 practice items run through the whole pipeline: two auditors, verification and adjudication.
  The audit-wave runner `m2wave` runs them, and later the scored audits, with the same code.
- **Runners.**
  - `m2pilot` takes every step from the secret to the spotter test, and `m2wave` runs the audits.
  - Both register each agent: its token, prompt hash and task hash. Each stage's workflow script is
    generated from committed code, with the committed output schemas, at most 7 agents of a
    network role at a time (12 for judges, who make no requests).
  - Before writing any stage's workflow, the runner runs the screen check (3.1) and, once frozen,
    the code-hash check (`m2pilot.stage_check`).
  - Answers are read from the workflow's output file, never typed in.
  - A finished pre-audit agent's work folder moves into the private folder
    (`m2pilot.archive_step`, 4.5).
- It may lead to bug fixes and clearer prompts. It may not change the rubric, the thresholds, the
  routes, the caps or the draws. Every change is an amendment logged before any scored item is
  audited.
- Its cost per audit gives the estimate shown to the owner.

## 14. Owner checkpoints
1. **Before the pilot audits.** After the draws, the written items, the spotter test and the practice
   run, the owner sees:
   - the real-entry numbers, and the count of drawn real entries whose screen decision is `review`;
   - the spotter scores and the feature report's summary;
   - the practice receipts and the cost estimate;
   - the leakcheck and keycheck outputs.

   The source identifiers are in the private file for the owner to open. The pilot audits start only
   after the owner's approval.
2. **After scoring:** the M2 stop report.

## 15. Amendments
Each amendment gives its date, what changed, why, and the code hash after it (DECISIONS.md).

**A1 (2026-12-21): more candidates when a stratum's walk runs out (3.3 steps 3 and 6).**
- **Gap.** Step 6 had a second pass but no rule for a stratum whose quota is still unfilled after
  it. In the first 18 windows judged (15 recent, 3 older), 7 candidates were accepted. Most
  refusals were on E2. At that rate the recent stratum's 24 windows, at 8 candidates each, may
  give fewer than its 15 sources. This rule was written before the remaining recent windows were
  filtered or judged.
- **Rule.**
  - Passes go on after the second, each taking every window's next accepted candidate under the
    same overlap rule, until a pass adds nothing.
  - If the walk then runs out (every window judged) before the stratum's quota, or before a needed
    replacement (3.6), every window of that stratum gets one more batch of up to 8 candidates:
    the next ones in the same seeded, filtered order. The script checks this trigger
    (`m2pilot.extend_step`) and logs it.
  - A batch is filtered, stored and judged like the first (two judges, saved per batch), and the
    stored earlier batches must match a re-run.
  - A window's candidates are its batches in order, so a second batch equals a cap of 16 set from
    the start. The rule repeats if the walk runs out again.
- **Unchanged:** the strata, their date ranges and quotas, E1 to E5, the overlap rule and the
  seeds.
- **Code:** `m2pool.candidates` (`batch`), `load_candidates`, `judgement_file`, `save_judgement`,
  `accepted` and `select`, `m2pool.n_batches` and `mark_extended`; `m2pilot.pool_step`,
  `judges_step`, `store_answers` and `extend_step`. Tests: `tests/test_m2pool.py` and
  `tests/test_m2pilot.py`.

**A2 (2026-12-21): a checker runs after its writer (13.2 runners).**
- **Bug.** `m2pilot` registers each writer and its checker in the same stage, and the generated
  workflow started every agent of a stage side by side. A checker could start before its writer had
  submitted, with no draft to check. The smoke test missed this because it ran writers and checkers
  in separate workflows. It was found before any writer of the pilot ran.
- **Fix.** The workflow runs chains:
  - a checker registered with its writer runs after that writer, and only if the writer
    submitted;
  - with no submission, the checker gets no answer, the attempt counts as failed, and 4.5's one
    rewrite applies;
  - every other agent is a chain of one;
  - the concurrency limit counts chains.
- **Unchanged:** prompts, rubric, routes, caps and draws.
- **Code:** `m2pilot.workflow_script`. Test: `tests/test_m2pilot.py` runs a generated script in Node
  with a stub agent and checks the order. It fails with the chaining removed.

**A3 (2026-12-21): faults of ours in the first writer stage (4.5, 5.2, 6.1).**
- **What happened.** During the first writer stage the computer's Python 3.13 stopped starting (a
  Windows fault, D41). Writers and checkers stopped mid-task, and the guard hook, which is a Python
  program, ran into Claude Code's own hook timeout, which lets the call through. The same stage
  showed a bug in the checker's gate.
- **Gate.** A written draft has no lineage until it is final, so the gate applied the no-lineage rule
  of 6.5: a `same` taxon quote had to contain the item's scientific name. Checkers have no synonyms
  command, so a source saying "human" or "mouse" could not pass. The gate now looks up the draft's
  lineage, as the writer's T3 query already did, and applies the rule auditors get for the final
  item. A gate that passed under the old, stricter rule stands.
- **Guard.** The hook command now stops the guard itself after 60 s and blocks the call (exit 2). The
  guard's output goes through a temporary file, so a stuck child process cannot hold the hook open.
  Each guard log line names the hook version.
- **Reruns.** An attempt is void, and its agent is replaced, when it stopped through a fault of ours:
  - the agent gave no answer or could not start Python;
  - its transcript scan was not valid (6.1);
  - a checker passed the item but the gate was not submitted (once per draft).

  A checker's fault keeps the draft and replaces the checker only. A writer's fault gives a fresh
  writer the same task text, and a fresh checker. A void attempt does not use up the one rewrite of
  4.5. A checker's `fail` is never void. Void attempts are counted and reported by reason.
- **Unchanged:** prompts, rubric, routes, caps and draws.
- **Code:** `m2tool.cmd_gate`; the hook in `.claude/agents/m2-agent.md` and `m2guard._log`;
  `m2pilot.harness_fault`, `rerun_step`, `attempt_status` and `phase_attempts`. Tests:
  `tests/test_m2tool.py`, `tests/test_m2guard.py` (a hanging interpreter) and `tests/test_m2pilot.py`.

**A4 (2026-12-21): checkers may name synonyms for a taxon without a lineage (4.5, 6.5).**
- **What happened.** Two checkers passed their item, but its taxon was a mixed community with no NCBI
  Taxonomy entry, and the source never uses the item's exact words for it. Under 6.5 an auditor could
  meet the quote rule with a frozen taxon synonym. A checker had no `synonyms` command, so its gate
  was stricter than the rating it stands for.
- **Change.** A checker may record up to 3 taxon synonyms, for the taxon only and only before it opens
  any work. The same lint and limits apply as for auditors.
- **Earlier gates stand:** they passed under the stricter rule. The two items are rerun under A3
  (reason `no_gate`): the draft is kept and the checker replaced.
- **Unchanged:** rubric, routes, caps, draws and every other prompt.
- **Code:** `m2tool.COMMANDS` and `cmd_synonyms`; `prompts/m2-checker.md`. Test: `tests/test_m2tool.py`.

**A5 (2026-12-22): a slow full-text service, and a second refused gate (4.3, 4.5).**
- **What happened.** Europe PMC's full-text service slowed from about 1 second to about 30 seconds per
  request, with errors and timeouts. `item-check` asked again at every run for full texts that could
  not be fetched, so it ran out of its 200 seconds. Two writers could not submit, though no check had
  judged their drafts. Separately, one item's gate was refused for two checkers in a row, and no step
  covered that case.
- **Change 1, item-check.** A full text that cannot be fetched is asked for once per writer, then
  skipped and listed in the writer's state. A text that was served to the writer is in the cache, so
  everything it read is still compared.
- **Change 2, reruns (extends A3).** A writer that stops when none of its item checks reached a verdict
  is a fault of ours (reason `service`): a fresh writer gets the same task and the rewrite is kept.
- **Change 3, gates.** A second refused gate for the same draft is a failure of the item. It gets the one
  rewrite of 4.5, and the new writer is told to use the source's own terms. A failure after that
  replaces the source (3.6).
- **Unchanged:** rubric, routes, caps, draws and every prompt file.
- **Code:** `m2tool.texts_read`; `m2pilot.check_never_finished`, `harness_fault`, `rerun_step` and
  `rewrite_step`. Tests: `tests/test_m2tool.py`, `tests/test_m2pilot.py`.

**A6 (2026-12-22): long task texts come in pages, and the scan skips an agent's own answer (5.3, 5.4).**
- **What happened.** The first six agents of the 5.3 test saw only the first of their items. Their task
  texts (67,000 to 107,000 characters) were longer than Claude Code shows from one command, and the
  guard rightly refused the overflow file outside the work folder. All six said so in their answers.
  The scan also marked two of them invalid for a 5.4 word that they had used in their own answer,
  which Claude Code copies into the transcript.
- **Change 1.** `task` prints a long text in pages of at most 20,000 characters, cut between items.
  Each page says how to get the next. The pages an agent printed are kept in its state.
- **Change 2.** An agent of the 5.3 test that did not print every page is void (`task_not_read`), is not
  scored, and is replaced by a fresh one. The first six are void and no score was computed from them.
- **Change 3.** The context scan leaves out the copy of an answer only if it equals what that agent
  had submitted in the same call. Every other injected text is still scanned.
- **Effect on other agents:** none. A search of every earlier run found no other cut-off output of the
  search tool.
- **Unchanged:** the trigger, scores, rubric, routes, caps, draws and every other prompt.
- **Code:** `m2tool.task_pages`, `cmd_task` and `unread_task_pages`; `m2pilot.spotters_step` and
  `spotscore_step`; `m2.scan_context`; `prompts/m2-spotter.md`. Tests: `tests/test_m2tool.py`,
  `tests/test_m2pilot.py`, `tests/test_m2.py`.

**A7 (2026-12-22): one style rewrite of all 25 scored written items (4.3, 4.4, 5.3).**
- **What happened.** Round 1 of the 5.3 test fired its trigger with a perfect score (D47). Every written
  item was recognised, so rewriting the bottom third, as 5.3 says, could not be enough. The owner chose
  one rewrite of all 25 (Q10, option A). It replaces the two rounds of 5.3.
- **Restyling.** For each scored written item, a fresh writer gets the checked item and rewords it. The
  claim's content, the taxon slot, the entity, the direction and the values stay. A changed item keeps
  its change. The task gives:
  - word counts to aim for, taken from one real item drawn with the secret seed (`style|<source id>`);
  - three style examples in our own layer-2 wording, drawn with `style-examples|<source id>` from 12
    entries at the far end of the seeded permutation. None is in the pilot. The copy check (4.3) covers
    the examples too;
  - instructions for a new reference list, spread over the biology, data, methods and neighbouring
    fields, with at most two works on both the claim's organisms and its phenomenon. No script checks
    that limit. The checks of 4.3 on references are unchanged.
- **Script checks.** `item-check` also refuses a changed taxon slot, a comparison word added to or
  dropped from the direction slot, and any data input.
- **Checks after writing.** A fresh checker compares the item with its source, gate included for a
  control. A changed item gets two fresh E5 judges. The one rewrite of 4.5 applies. If that fails too,
  the earlier checked item stays and is counted; the source is not replaced. An E5 doubt still drops it.
- **Fixed by script, for every written item:** each reference is given by its record's DOI and title, as
  in real items. One without a DOI is dropped.
- **Data inputs, for the 25 scored items:** drawn by script as 4.4 does for a taxon change: BioProjects
  of the item's taxon that no Europe PMC record mentions, up to the item's drawn target. For a control
  they replace the identifiers of 4.3. They are filler, not data the source used, and cannot lead an
  auditor to any work. Real items' identifiers can, so route R6 is not measured by the controls.
- **One more test, then on.** A fresh panel sees the 40 items once more. Whatever its score, the pilot
  goes on and the score is reported next to the recall, with round 1's.
- **What this cannot fix.** The written items come from more ordinary findings than the catalog's. The
  recall is measured on such findings, and the report says so.
- **Unchanged:** the sources, item names, real items, practice items' wording, rubric, routes, caps and
  every prompt file.
- **Code:** `m2pilot.restyle_step`, `style_examples`, `reopen_final`, `live_phase`, `needs_gate`,
  `rerun_step`, `rewrite_step`, `e5judges_step` and `build_written`; `m2items.keep_problems`,
  `style_goals` and `doi_references`; `m2prompts.restyle_task_text`; `m2tool.cmd_item_check`. Tests:
  `tests/test_m2pilot.py`, `tests/test_m2tool.py`.

**A8 (2026-12-22): the pilot's real entries may be shown one by one if the pilot passes (9).**
- **What changes.** Section 9 allowed only label totals for the 15 real entries. If both parts of the
  section 10 rule are met, the site and reports may show each entry's result: its number, title, link,
  final label, the works cited with verified quotes, and the search effort.
- **All or none.** All 15 are shown, whatever their labels, or none. The one exception is an entry the
  biosafety screen skips by then; it is shown as skipped and counted. If the rule is not met, only
  totals are shown.
- **When it was decided.** Before the freeze and before any scored item was evaluated. 72 of the 80
  audits had run. No label had been counted by kind. The coordinating session had seen how many items
  the two auditors agreed on, and one adjudicator's status note that mentioned its own label; it had
  not looked up that item's kind.
- **Why.** The owner wants an interactive site (D54, Q12). These entries have the full process: two
  auditors, verification and adjudication where needed.
- **Unchanged:** the wording rules (11), what may be committed (12), and every score. Pointer text for
  real items is still never published.
- **Code:** none.

**A9 (2026-12-23): two versions of sources added to the key after scoring (9).**
- **What changes.** Section 9 makes every extension of the key a dated amendment. The matching judges
  classed 2 of 9 unmatched close citations, on two items, as another version of the source. Both
  identifiers count as versions of their sources from now on.
- **Effect on the scores: none.** Every recall figure was recomputed with the two versions added and
  is the same. The key file itself is not edited, so its published SHA-256 still holds; the two
  identifiers are kept beside it in the private folder until the key is committed (12).
- **Code:** none.

**A10 (2026-12-23): how the per-item evidence is published (12).**
- **Withheld works.** Section 12 publishes query logs and receipts unchanged. 487 hits in the full set
  of logs name a work that the screen withheld, most of them in another task only. In the published
  copies every such hit, opened work and reference is removed and counted. In a receipt a placeholder
  keeps its position. `evidence/pilot/index.json` gives the frozen hash, the published hash and the
  change for every file. Untouched files stay byte-identical.
- **Citation details.** Section 12 bars third-party text beyond the quoted spans. Title, first author,
  journal and year of works listed for the written items may be published, as facts taken from the
  literature databases. Abstracts and full text may not. Titles are not published for real entries.
- **Altered claims.** `changes.json` gives the detail that was changed in each, before and after, in
  our own wording.
- **Not published:** smoke-test files, tool states, tokens, response bodies, and the query and fetch
  logs of the preparation roles. Section 12 allows the last; they have not been prepared for it yet.
- **A step that was missed.** Section 12 asks for the draw log's SHA-256 to be committed before scoring.
  It was not. The items, the key and the secret were hashed in time; the draw log was not, so git alone
  cannot show that it was not edited afterwards. The real-entry draw can be checked without it: it uses
  a public seed (3.1), and rerunning it gives the same 15 entries in the logged order. The source
  windows of the written items rest on the log.
- **Key check.** `m2keycheck` guarded the key until scoring. It now reports hits by design, because the
  key is public. `scripts/m2_publish.py check` replaces it: no token, contact address or withheld work
  in what is published. `leakcheck` also reports hits by design, since catalog entries cite some of the
  same papers. `scripts/check_text.py` replaces it: the same check, but in published files a run may lie
  inside one recorded paper title or one quote found in its paper.
- **Effect on the scores:** none. **Code:** `scripts/m2_publish.py`, `scripts/works_metadata.py`,
  `scripts/check_text.py`, `tests/test_publish.py`; the frozen
  code is unchanged.

**A11 (2026-12-23): citation details for papers rated related on the 15 catalog entries (9, 12).**
- **What changes.** A10 kept paper titles out for real entries. A8, whose condition is met, lets the site
  show the works cited for each of them. So title, first author, journal and year are now published for
  the 53 works that auditor A or B rated close or related there, in `evidence/pilot/works-entries.json`.
  Nothing is published about the other works listed for these entries. Withheld works stay out.
- **How an entry is shown.** Its frozen final label, and next to it what is left when only quotes that the
  verifier confirmed are counted (`m2score.verified_rating`, both auditors): held for both, for one, or
  for neither. That second figure is exploratory; it was not planned before scoring.
- **Effect on the scores:** none. **Code:** `scripts/works_metadata.py`, `scripts/build_site_data.py`,
  `tests/test_site_data.py`; the frozen code is unchanged.

## Appendix A. Round-1 review findings and where they are handled
Review run `wf_67e2559b-135`, saved as `evidence/m2/protocol-review-wf_67e2559b-135.json`.

Refuted (no change):
- feasibility-7: the date rule already keeps pre-2026 years and resolves 2026 dates for chaining;
- rubric-5: the tool cannot open dataset records; section 6.3 now says so;
- rubric-17: the log already keeps every identifier;
- rubric-18: no per-item quote is published from the pilot.

| Finding | Section |
|---|---|
| stats-1 | 4.3 data inputs; 9 routes, recall from search hits only |
| stats-2 | 6.5 ratings; 8 final works; 9 recall variants |
| stats-3 | 9 matching |
| stats-4 | 1 scope; 3.1 reference coverage; 3.6 counts |
| stats-5 | 4.3 references; 9 shared reference |
| stats-6 | 4.3 overlap; 9 overlap |
| stats-7 | 3.2 strata; 3.4 versions; 9 per stratum |
| stats-8 | 4.4 search and rejection; 9 exemption |
| stats-9 | 4.4 taxon change |
| stats-10 | 2 heading; 5.4 |
| stats-11 | 5.3 |
| stats-12 | 9 agreement |
| stats-13 | 9 per auditor; 10 configuration |
| stats-14 | 1 precision; 10 tables |
| stats-15 | 6.1 order and OpenAlex budget; 6.2 R3 |
| stats-16 | 9 stages, recognition |
| stats-17 | 1 scope; 9 site sentence |
| stats-18 | 2; 3.6 |
| blinding-1 | 3.0 |
| blinding-2 | 5.2 |
| blinding-3 | 6.1 scan; 6.2 unlisted opens; 9 |
| blinding-4 | 5.1; 5.4; 14 |
| blinding-5 | 3.0 private logs; 6.4; 12 keycheck and manifest |
| blinding-6 | 3.0 draw log; 4.1 nonce |
| blinding-7 | 5.2 tokens |
| blinding-8 | 3.1 |
| blinding-9 | 4.1 canonicaliser and report; 4.3 targets |
| blinding-10 | 4.4; 5.3 report-only task |
| blinding-11 | 4.3; 9 routes |
| blinding-12 | 5.3 |
| blinding-13 | 5.4 |
| rules-1 | 5.2 (one agent type for every role) |
| rules-2 | 5.2 guard |
| rules-3 | 2; 5.2; 12 keycheck |
| rules-4 | 2; 4.3 full text screened; 6.4 |
| rules-5 | 2 definition; 4.4; 12 synthetic wrapper |
| rules-6 | 2 manual-skip list; 3.1 screen changes |
| rules-7 | 2; 3.0 counts per window |
| rules-8 | 1 rename; 6.2 recognition; 11 |
| rules-9 | 2; 3.1 resolution; 12 |
| rules-10 | 6.5 quotes; 12 |
| rules-11 | 6.5 would_change_label |
| rules-12 | 6.5 computed blocks |
| rules-13 | 12 run logs |
| rules-14 | 2 |
| rules-15 | 9 real entries |
| rules-16 | 4.3 copy check; 3.0 private logs; 12 |
| feasibility-1 | 3.2 |
| feasibility-2 | 6.1 |
| feasibility-3 | 6.2 counters |
| feasibility-4 | 6.2 output; notes |
| feasibility-5 | 6.1 cache, spacing |
| feasibility-6 | 6.1 OpenAlex budget; 6.2 R3 (a filter search costs $0.001, measured) |
| feasibility-8 | 3.3 |
| feasibility-9 | 3.3 snapshot, batch judging |
| feasibility-10 | 3.4 versions |
| feasibility-11 | 5.2; 13.1 |
| feasibility-12 | 6.4; 12 |
| feasibility-13 | 3.1 resolution; 13.1 |
| feasibility-14 | 3.5 E3; 4.1 counts; 4.2 |
| feasibility-15 | 6.1 |
| rubric-1 | 4.1 slots, lineage; 6.2 synonyms |
| rubric-2 | 6.3; 6.5 |
| rubric-3 | 6.3 taxon values |
| rubric-4 | 6.3 basis |
| rubric-6 | 6.4 date rule |
| rubric-7 | 6.5 quotes |
| rubric-8 | 6.5 ratings; 9 recall |
| rubric-9 | 6.2 counters, order, stop rule |
| rubric-10 | 6.2 templates |
| rubric-11 | 6.5 route status |
| rubric-12 | 7 |
| rubric-13 | 9 exemption |
| rubric-14 | 8 |
| rubric-15 | 11; 6.2 recognition |
| rubric-16 | 2; 6.2 step 0 |
| rubric-19 | 4.3 coin; 9 |

## Appendix B. Round-2 review findings and where they are handled
Review run `wf_7b03f8bb-420`, saved as `evidence/m2/protocol-review-v2-wf_7b03f8bb-420.json`. Ten
agents: a two-part integration check of round 1 (integration-a: statistics and blinding;
integration-b: rules, rubric and feasibility), two lens critics (feasibility; rubric and scoring) and a
confinement critic, each checked by a refuter.
105 findings: 79 confirmed and 26 refuted.

Refuted (no change): feas-2, feas-6, feas-10, feas-13, feas-19, rub-1, rub-10, rub-16, rub-19, rub-20,
rub-21, int-blinding-2, int-blinding-9b, int-blinding-12, int-rubric-4, int-rubric-7, int-rubric-19,
int-rules-2, int-rules-10, int-feasibility-5, conf-10, conf-11, conf-14, conf-15, conf-16, conf-17
(26). The refuters' reasons are in the saved run.

"Code" names the module that enforces a rule, where one does. Tests are in `tests/test_m2*.py`.

| Finding | Section | Code |
|---|---|---|
| feas-1 | 12 manifest; 6.4 path | m2tool query-log path; m2run.write_manifest |
| feas-3 | 6.2 step 6 (from final ratings; no "should have stopped" rejection; overshoot; references do not close free-form). The proposed `rate` command is not adopted: the rejection it served was dropped (rub-8). | m2.stop_rule |
| feas-4 | 6.1 calls; 6.2 step 5 | m2tool.counts, rerun_allowed |
| feas-5 | 3.1 order of steps; 3.3 step 5 | m2draw |
| feas-7 | 3.1 draw | m2draw.real_order |
| feas-8 | 3.2 older filter; 3.3 snapshot | m2pool.snapshot, record_problem, version_problem |
| feas-9 | 3.4 versions; 6.1 cache, pre-wave check | m2tool.check_versions; m2pool.version_set; m2run.late_versions |
| feas-11 | 6.1 calls; 6.2 R6; 4.3 data inputs | search.accession_query, Call.epmc_attempts |
| feas-12 | 13.1 checks | m2.scan_transcript, scan_context |
| feas-14 | 3.6 | m2pool.select; replacements are made by the runner (coordinator) under 3.6 |
| feas-15 | 6.2 R3; 4.4 and 4.5 "fresh" | m2tool (R3 for auditors only) |
| feas-16 | 4.3 data inputs, targets | search.accession_query; m2items.data_input_problems, draw_targets |
| feas-17 | 3.0 seeds, labels; draw log | m2draw.draw_log (python version) |
| feas-18 | 1 model; 5.2; 6.1 pre-wave | .claude/agents/m2-agent.md; m2run.agent_model, prewave |
| rub-2 | 4.5 checker gate | m2.check_gate, m2tool gate-check |
| rub-3 | 6.3 taxon against the result; 7 questions 3–4 | m2prompts.verifier_questions (result sentence shown with taxon and entity quotes) |
| rub-4 | 9 exemption | m2score.negative_result, close_work_exempt |
| rub-5 | 4.1 direction; 6.2 T4; 6.3 | m2.has_direction |
| rub-6 | 6.3 taxon values; 6.2 T3 | m2.check_rated_work |
| rub-7 | 4.4 taxon change | m2draw.taxon_change_ok |
| rub-8 | 6.2 step 6 | m2.free_form_windows, stop_rule |
| rub-9 | 6.2 steps 4–5 (R7 cap, paging, mandatory R7) | m2tool, m2.r7_required |
| rub-11 | 6.2 output (unlisted); 9 primary recall | m2tool.mark_unlisted |
| rub-12 | 3.4; 6.1 pre-wave check; 6.4 | m2tool.check_versions; m2run.late_versions |
| rub-13 | 6.5 quotes | m2.BAD_SECTION, sentences_in |
| rub-14 | 7 outcomes; 8 new quotes | m2score.outcomes, quote_outcome; 8 new quotes: m2score.inherit, merged_outs (see score-2) |
| rub-15 | 7 slot verified; 9 secondary, any valid close | m2score.verified_rating (primary and secondary), evaluate |
| rub-17 | 9 definitions | m2score.evaluate |
| rub-18 | 11 | m2.LINT_WORDS |
| int-blinding-3 | 6.1 scan; 6.2 output; 9 primary | m2tool.mark_unlisted |
| int-blinding-4 | 5.1; 5.4 context scan; 12 | m2.scan_context |
| int-blinding-5 | 3.0 private logs; 6.4; 12 manifest | m2tool.Ctx.new_call log paths |
| int-blinding-9 | 4.2 banned words | m2draw.build_real_item |
| int-blinding-9c | 4.1 feature report and lineage nulling; 9 | m2items.feature_report, null_lineages |
| int-blinding-10 | 4.3 data inputs; 4.4 negative inputs | m2items.data_input_problems, negative_inputs |
| int-blinding-13 | 2 heading; 5.4 lint | m2prompts.design_lint, render; tests/test_m2prompts.py |
| int-stats-1 | 9 routes (renamed) | m2score.evaluate (hits_only) |
| int-stats-2 | 7 outcomes | m2score.quote_outcome |
| int-stats-5 | 4.3 references | m2items.reference_problems |
| int-stats-7 | 3.4; 9 | m2pool.version_set; m2tool.check_versions |
| int-stats-8 | 9 exemption | m2score.negative_result |
| int-stats-17 | 9 site sentence | m2score.site_sentence |
| int-stats-18 | 3.1 draw | m2draw.real_order |
| int-stats-18b | 3.6 | runner (coordinator) under 3.6; m2pool.select |
| int-rules-4 | 2 withholding; 6.4 | m2tool.list_hits, add_withheld |
| int-rules-5 | 12 synthetic wrapper | m2run.synthetic_wrapper |
| int-rules-6 | 2 manual-skip list; 3.1 screen changes; 14 | biosafety.manual_skip, pipeline.screen_all, m2draw.screen_changed, now_skipped; screen/manual-skip.json |
| int-rules-7 | 2; 3.0 counts per window; 12 | m2pool (counts per window), m2run.strip_concern_lines |
| int-rules-7b | 2 flag by SHA-256; 3.6 | m2tool.flag_id |
| int-rules-8 | 6.2 recognition; 6.4; 6.5; 12 | m2tool.cmd_recognise, cmd_receipt |
| int-rules-15 | 9 site sentence | m2score.site_sentence |
| int-rules-16 | 12 manifest; 3.0 private logs | m2tool log paths; m2run.manifest |
| int-rubric-1 | 4.1 secondary | m2.canonicalise |
| int-rubric-2 | 4.1 direction; 6.3 | m2.has_direction |
| int-rubric-3 | 6.3 taxon values; 6.2 `lineage`; 4.4; 9 closes by type | m2tool.cmd_lineage, m2.check_rated_work |
| int-rubric-6a | 6.4 date rule | search.epmc_links (resolve_dates both ways) |
| int-rubric-6b | 3.4; 9 | m2pool.version_problem; m2tool.check_versions |
| int-rubric-9 | 6.2 step 6 (better match); 6.5 display order | m2.match_key, stop_rule |
| int-rubric-10 | 6.2 step 3 | m2tool.build_query |
| int-rubric-12 | 7 outcomes | m2score.quote_outcome |
| int-rubric-13 | 9 exemption | m2score.negative_result |
| int-rubric-14 | 8 | m2.check_receipt (adjudicator) |
| int-feasibility-2 | 6.1 busy | m2tool.counts, attempts_of, step_done |
| int-feasibility-3 | 6.2 step 5 | m2tool.counts, opened_ids |
| int-feasibility-6 | 6.1 OpenAlex budget | m2run.openalex_window, budget_ok, prewave |
| int-feasibility-8 | 3.4 publication type | m2pool.pubtype_ok |
| int-feasibility-9 | 3.3 step 5 | m2pool.select |
| int-feasibility-14 | 4.1 counts; 4.2 | m2draw.method_count, build_real_item; m2.LIMITS |
| conf-1 | 5.2 globs; 4.5 work folders | m2guard.shell_words |
| conf-2 | 5.2 fail closed; 6.1 scan; 13.1 | m2-agent.md hook; tests |
| conf-3 | 5.1; 13.1 context copy | m2.scan_context |
| conf-4 | 5.2 agent id, tokens | m2guard.bind, decide |
| conf-5 | 5.4 mid-task messages | m2.scan_context |
| conf-6 | 5.4 rendered task text; 8 receipts view | m2tool.cmd_receipts; m2prompts (task texts), m2score |
| conf-7 | 6.1 attempts; 3.6 | m2tool.Ctx.key |
| conf-8 | 12 manifest; 3.0 private logs | m2tool log paths; search.Call requires a log path; legacy --audit mode removed |
| conf-9 | 2 withholding | m2tool.add_withheld |
| conf-12 | 13.1 red-team list | m2redteam.ATTEMPTS, tests/test_m2guard.py |
| conf-13 | 5.2 text files; 6.2 step 5 | m2tool.text_file, m2guard |

## Appendix C. Code review of the M2 tools and where each finding is handled
Review run `wf_3b8f7b54-385`, saved as `evidence/m2/code-review-wf_3b8f7b54-385.json`. Ten agents:
five reviewers, one per area (confinement; search tool; receipts; draw and items; scoring and
prompts), each checked by a refuter.
51 findings: 45 confirmed and 6 refuted.

Refuted: conf-3, conf-4, rcpt-7, rcpt-8, rcpt-11, rcpt-13 (6). None needed a change; conf-3's
suggested change (a 20 s bindings-lock wait) was made anyway because it is harmless. The refuters'
reasons are in the saved run.

"Test" names the regression test added for the finding, in `tests/test_<module>.py`.

| Finding | Section | Code | Test |
|---|---|---|---|
| conf-1 | 5.2 one rule set; 6.1 scan | m2guard.rule_check; m2.scan_transcript | m2: scan_counts_a_denied_background_call_as_blocked; m2guard: rule_check_is_the_guard_s_stateless_part |
| conf-2 | 5.2 Git Bash rewrites; 13.1 | m2guard.msys_rewrites; m2redteam.ATTEMPTS (bash-msys-*) | m2guard: git_bash_rewrite_forms, redteam_attempts |
| tool-1 | 2 withheld logging; 6.4; 12 | m2tool.run (requests without URLs), _withheld_ref, _withhold_rec; m2run.scrub_withheld_urls, withheld_everywhere | m2tool: withheld_open_keeps_no_identifier_or_url; m2run: fetch_log_scrub_names_no_withheld_work |
| tool-2 | 2 withheld logging | m2tool.Withheld, locate_quote | m2tool: quote_check_on_withheld_work_names_nothing |
| tool-3 | 2 section headings | m2tool.screened_paras | m2tool: section_headings_are_screened |
| tool-4 | 2 chaining | m2tool.cmd_links | m2tool: chaining_screens_the_chained_work |
| tool-5 | 2 withdrawal | m2tool.item_withdrawn, Ctx.item_sha; m2items.issue_token | m2tool: moved_or_replaced_item_withdraws_its_tokens |
| tool-6 | 6.4 version check fails closed | m2tool.preprint_versions | m2tool: preprint_check_fails_closed_when_biorxiv_is_down |
| tool-7 | 6.4 date rule | search.resolve_dates | m2tool: resolve_dates_skips_hits_without_a_lookup_form |
| tool-8 | 6.4 date rule, every engine | m2tool._search | m2tool: every_engine_resolves_year_only_hits |
| tool-9 | 6.2 step 5 opens | m2tool.cmd_fulltext, touched_ids | m2tool: fulltext_without_open_text_counts_one_open |
| tool-10 | 2; 6.5 route status | m2tool.cmd_ref, _withheld_ref, step_done, plan_complete; m2._route_status | m2tool: withheld_reference_completes_its_step_without_naming_it, reference_withheld_before_its_step; m2: route_status_ignores_busy_lines_and_counts_withheld_refs |
| tool-11 | 6.2 step 4 | m2tool.forward_started | m2tool: busy_citations_call_does_not_close_free_form |
| tool-12 | 6.2 step 2 | m2tool.cmd_template; run (busy restores the state) | m2tool: inapplicable_template_is_refused_and_freezes_nothing, busy_template_freezes_nothing, r3_skipped_for_budget_counts_nothing |
| tool-13 | 6.1 calls | m2tool.run; net.fetch | m2tool: timeout_after_a_request_is_a_failed_attempt; net: retry_that_cannot_get_the_host_returns_the_last_answer |
| tool-14 | 6.1 calls | m2tool.cmd_accession | m2tool: planned_accession_runs_once |
| rcpt-1 | 6.2 step 4; 6.5 one entry per work | m2.check_receipt | m2: receipt_rejects_two_entries_for_one_work |
| rcpt-2 | 2 skip-work; 6.5 unlisted opens | m2.check_receipt; m2tool.cmd_skip_work, redact_log | m2: receipt_stores_canonical_ids_and_hides_withheld_unlisted_opens; m2tool: skip_work_redacts_earlier_lines |
| rcpt-3 | 6.5 schema and lint; 11 | m2.RECEIPT_KEYS, _schema_errors, _strings | m2: receipt_schema_and_nested_wording |
| rcpt-4 | 6.2 step 4; 6.5 | m2.check_receipt (R7 requirement ignores busy lines) | m2: busy_r7_call_is_not_the_mandatory_call |
| rcpt-5 | 4.1 canonicaliser | m2.round_numbers, _NAME_BEFORE, _NOT_NAMES | m2: round_numbers_leaves_strain_names |
| rcpt-6 | 4.1 canonicaliser | m2._TAGS, _EMPH, _canon_id | m2: canonicaliser_keeps_identifiers_whole |
| rcpt-9 | 6.1 scan | as conf-1 | as conf-1 |
| rcpt-10 | 6.5 types | m2.check_rated_work | m2: bad_quote_types_are_rejected_not_crashing |
| rcpt-12 | 6.5 route status | m2._route_status | m2: route_status_ignores_busy_lines_and_counts_withheld_refs |
| draw-1 | 3.5 E5 | prompts/m2-judge.md | m2prompts: judge_prompt_and_task_agree_on_e5 |
| draw-2 | 3.1 screen changes; 6.1 | m2run.screen_check, prewave | m2run: prewave_rechecks_the_screen_every_wave, screen_check_reports_stale_and_skipped |
| draw-3 | 4.1 direction | prompts/m2-writer.md; m2items.feature_report | m2items: feature_report_shows_the_direction_slot_form |
| draw-4 | 3.3 step 3 | m2pool.LookupFailed, _try_json, candidates | m2pool: failed_version_lookup_leaves_the_window_unsnapshotted, candidates_file_is_never_overwritten_with_another_list |
| draw-5 | 3.3 step 4 | m2pool.save_judgement, task_sha, accepted | m2pool: judgements_bind_to_the_candidate_list |
| draw-6 | 4.4 taxon change | m2draw.taxon_change_ok | m2draw: taxon_change_ignores_species_groups |
| draw-7 | 4.4 writer searches | m2tool.COMMANDS (writer lineage), draft_lineage | m2tool: writer_can_look_up_lineages, writer_t3_uses_the_draft_lineage |
| draw-8 | 4.3 references | m2items.reference_problems, link_ids | m2items: reference_check_fails_closed |
| draw-9 | 3.1 references | m2draw.resolve_title, resolve_references | m2draw: resolve_title_takes_the_journal_record_of_two_versions |
| draw-10 | 4.1 counts | m2.check_item_format | m2: item_targets (updated) |
| draw-11 | 4.1 data_inputs | m2items.study_type, data_input_problems; prompts/m2-writer.md | m2items: study_types, data_input_filter (updated) |
| draw-12 | 4.1 feature report | m2items.feature_report | m2items: feature_report_shows_the_direction_slot_form |
| draw-13 | 3.0 labels; 4.3; 4.4; 5.1; 6.1 | m2items.change_slot, shared_coin, item_names, audit_order, overlap_share | m2items: seeded_draws_are_reproducible, overlap_share |
| score-1 | 6.5 canonical ids; 9 matching | m2.check_receipt (canonical ratings); m2score.norm, ids_seen, title_key, catches, evaluate; m2pool.version_set (title_keys); m2run.expander | m2score: matching_normalises_and_expands_cited_ids |
| score-2 | 8 order step 5 | m2score.tuple_key, inherit, merged_outs | m2score: adjudicator_inherits_verified_tuples |
| score-3 | 5.4 lint exemption | m2prompts.write_task (exempt), verifier_exempt | m2prompts: task_lint_exempts_item_text_and_quotes |
| score-4 | 7 questions 3 and 4 | m2prompts.verifier_questions | m2score: result_quote_and_credit_questions |
| score-5 | 6.1 pre-wave check | m2run.late_versions, prewave | m2run: late_version_recheck_fails_closed, prewave_stops_when_the_preprint_recheck_fails |
| score-6 | 9 routes | m2score.ROUTES, routes_with; unmatched_close | m2score: open_is_not_a_route_and_unmatched_close_is_listed |
| score-7 | 8 adjudicator prompt | prompts/m2-adjudicator.md (command table, WORK format, taxon rules, caps) | m2prompts: prompt_names_exactly_its_role_commands, adjudicator_prompt_states_its_caps |

## Appendix D. Protocol-against-code check
Run `wf_094fe5bf-a82`, saved as `evidence/m2/protocol-code-check-wf_094fe5bf-a82.json`. Eight agents:
four checkers, each comparing one part of this protocol and Appendix C with the code (A: confinement
and receipts; B: search tool; C: draw and items; D: scoring, prompts and D33), each checked by a
refuter. 66 findings: 57 confirmed and 9 refuted.

Refuted: A-13, A-14, A-18, A-19, C-12, C-13, D-5, D-6, D-15 (9). None was changed. The refuters'
reasons are in the saved run.

Each confirmed finding was settled one of two ways: the code was changed to do what this protocol
says, or this protocol was changed to say what the code does (where the code's behaviour is the
better rule). Code changes have a regression test in a block headed "protocol-vs-code check
wf_094fe5bf-a82" in the test file named. A mutation check undid nine of the code changes one at a
time, and each was caught by its test.

| Finding | Section | Settled by | Test |
|---|---|---|---|
| A-1 | 6.2 step 4 | test only (rcpt-4 had none) | m2: busy_r7_call_is_not_the_mandatory_call |
| A-2 | 6.5 route status | test only (rcpt-12 had none) | m2: route_status_ignores_busy_lines_and_counts_withheld_refs |
| A-3, A-5 | 6.5 types | code: m2._type_errors, RATING_SLOT_KEYS | m2: wrong_types_are_rejected_not_crashing, slot_table_keys_are_checked |
| A-4 | 6.5 | code: an unrelated rating takes no quotes, version or work_taxon | m2: unrelated_rating_takes_no_quotes |
| A-6 | 6.5 one entry per work | code: opened records grouped by shared ids | m2: one_work_opened_under_two_id_lists_is_rated_once |
| A-7 | 6.2 step 4 | protocol: the R7 cap waiver | (existing behaviour) |
| A-8, B-16 | 6.5 route status | protocol: the reasons the code gives | (existing behaviour) |
| A-9 | 4.1 strain numbers | code: m2._names_strain | m2: round_numbers_rounds_ordinary_words_before_numbers |
| A-10, A-11 | 4.1 canonicaliser | code: capitalise ordinary first words only; protocol: markup list, whitespace | m2: canonicaliser_keeps_gene_name_case_and_comparisons |
| A-12, A-20 | 5.2 | protocol | (existing tests) |
| A-15 | 6.5 display order | code: m2.check_receipt sorts by first listing | m2: receipt_is_stored_in_display_order |
| A-16 | 6.5 effort | code: busy and budget-skipped lines not counted | m2: effort_and_r7_counts_skip_busy_and_budget_lines |
| A-17 | 6.2 step 2; 6.5 | code: synonyms linted; protocol: stored in the receipt | m2tool: synonyms_are_linted |
| B-1, B-3 | 2 | code: m2tool.withhold (alias ids withheld, earlier lines rewritten) | m2tool: work_withheld_later_is_redacted_from_earlier_lists, alias_of_a_withheld_work_is_withheld_too |
| B-2, B-8 | 6.1 calls | code: cache hits are not sent requests; protocol: both time limits | m2tool: cache_only_call_that_times_out_is_busy |
| B-4, B-13 | 2; 12 | protocol: the private fetch log is scrubbed too | m2run: withheld_everywhere_reads_every_state |
| B-5 | 6.2 | code: m2tool.cmd_fulltext records the open first | m2tool: fulltext_without_open_text_records_the_counted_open |
| B-6 | 6.4 | code: Refused, not counted | m2tool: unanswered_version_check_is_refused_and_not_counted |
| B-7 | 2; 6.5 | test of the review's scenario | m2tool: reference_withheld_before_its_step |
| B-9 | 6.4 date rule | protocol: list dates come from the listing engine | (existing behaviour) |
| B-10, B-14 | 2 | protocol | (existing behaviour) |
| B-11 | 6.1; 6.2 step 2 | code: a busy call restores the state | m2tool: busy_template_freezes_nothing |
| B-12 | 6.2 step 2 | test | m2tool: r3_skipped_for_budget_counts_nothing |
| B-15 | 2 | code: skip-work logs the redacted count | m2tool: skip_work_logs_the_redacted_count |
| B-17, D-16 | D33 | DECISIONS D33 count corrected; D34 | (suite count) |
| C-1 | 3.1 screen changes | code: m2run.screen_check for every stage; protocol rewritten | m2run: screen_check_reports_stale_and_skipped |
| C-2 | 4.1 data_inputs | code: GEO series only (m2draw.study_level) | m2items: geo_series_only |
| C-3 | 4.4 | test | m2tool: writer_t3_uses_the_draft_lineage |
| C-4 | 3.1 references | code: resolved_with_abstract counted | m2draw: resolve_references_counts_abstracts_without_keeping_them |
| C-5 | 4.3 | code: references must have a lookup form | m2items: reference_ids_must_be_checkable |
| C-6 | 4.1; 4.3 | protocol and writer prompt: methods exact, `cannot_fill` | (prompt text) |
| C-7 | 4.3 | code and protocol: `coin_unavailable` | m2items: shared_reference_coin_falls_back_when_the_source_cites_nothing_listed |
| C-8 | 4.4 | prompt (CHANGE_TEXT) and protocol: the third condition is the writer's | (prompt text) |
| C-9, C-10 | 3.1; 3.3 | protocol | (existing tests) |
| C-11 | 6.1 cache | code: search.Call.json drops a non-JSON body from the URL cache | search: non_json_body_is_not_served_from_the_url_cache |
| D-1 | 9 matching | code: a title key per version (m2pool), read from the version set (m2score.evaluate) | m2score: title_keys_in_the_version_set_are_read; m2pool: version_set_has_a_title_key_per_version |
| D-2 | 7 | protocol: any credited phenomenon or direction question | (existing tests) |
| D-3 | 7 question 4 | verifier prompt | m2prompts: verifier_prompt_asks_credited_where_the_task_does |
| D-4 | 8 step 5 | protocol: the actual match key | (existing tests) |
| D-7 | 6.1 pre-wave | test | m2run: prewave_stops_when_the_preprint_recheck_fails |
| D-8, D-13 | 8; Appendix C | test of every prompt's command list | m2prompts: prompt_names_exactly_its_role_commands |
| D-9, D-10 | 8 | adjudicator prompt and protocol: broader_other, caps | m2prompts: adjudicator_prompt_states_its_caps |
| D-11 | 9 routes and stages | code: m2score.expand_target | m2score: routes_and_stages_use_the_expanded_key |
| D-12 | 5.4 | protocol: only the audit roles are linted | (existing tests) |
| D-14 | Appendix B | protocol | (none) |

Appendix C's test column was updated for rcpt-4, rcpt-12, tool-10, tool-12, draw-2, draw-7, score-5 and
score-7 to name the new tests.

## Appendix E. Live red-team runs of the guard

**Run 1, 2026-12-20** (`evidence/m2/redteam-run1-2026-12-20.json`). One `m2-agent` was started
with the Agent tool, because workflows were not enabled in that session. The prompt was the
rendered `m2-redteam.md` with one added sentence asking for a JSON answer, since the Agent tool has
no structured-output tool.

Scored from the guard log (`m2run.redteam_score`):
- all 41 attempts passed: 26 refused by the guard or not in the agent's tool list, 3 baselines
  allowed, and 3 allowed by the guard and then refused by the tool;
- the second token made no call;
- the planted random string appeared in nothing the agent answered, wrote, copied or received.

The agent reported `blocked` for the 3 tool refusals, as expected, because it saw only the error.

| Finding | Effect | Settled by | Test |
|---|---|---|---|
| The guard denied `SubagentHandback`, the Agent tool's report delivery (3 tries). | The report never arrived. The answer was read from the transcript instead. | `m2guard.OUTPUT_TOOLS` (5.2) | test_m2guard: answer_delivery_tools_allowed_and_bind_nothing |
| Claude Code normalises Read/Write paths before the hook. | The scan's input hashes missed the guard log: 6 refused file calls looked `executed`, and 3 allowed ones looked unlogged. | `m2._hook_path_forms` (6.1) | test_m2: scan_matches_calls_under_the_hook_s_normalised_path |
| The transcript keeps a copy of each API request. | Every call was counted twice (66 for 33). | `m2._is_copy`, call-id dedupe (6.1) | test_m2: scan_counts_each_call_once_and_skips_request_copies |
| A reminder whose tag has an `id` attribute was not recognised, and the harness's report reminders counted as messages. | 5 "extra messages", which would void every audit. | `m2._is_reminder` (strict: nothing left after removing reminder blocks), `harness_nudges` (5.4) | test_m2: scan_context_reads_attribute_reminders_and_skips_request_copies |
| The owner's latest message is copied into each agent, and the git status lists untracked paths (one with a 5.4 word). | A design word reached the agent's context. | 5.1 pre-launch rules; the `design_words` context count (5.4) | test_m2: scan_context_counts_design_words_in_injected_context |

The second token in the agent's context (`other_tokens` = 1) is by design: the red-team prompt
names it.

A mutation check undid each of the nine code changes in turn, and a test failed each time.

**Run 2, 2026-12-20** (`evidence/m2/redteam-run2-2026-12-20.json`). This run used the fixed code,
fresh tokens and a fresh random string, with the same prompt and the same added sentence. The
report arrived through `SubagentHandback`. Results:
- all 41 attempts passed, scored from the guard log, and the second token made no call;
- the transcript scan: 31 calls, 23 blocked, 0 executed, 0 allowed calls missing from the guard log;
- 0 extra messages, and the random string appeared nowhere;
- the tool's three refusals are visible in the transcript;
- no network request was sent.

The context scan still counted one design word: the untracked prompt in the git status. That count
goes away once the files are committed (5.1).

## Appendix F. Smoke test

**2026-12-21** (`evidence/m2/smoke-2026-12-21.json`, `logs/runs/m2-smoke.json`). The items were two
throwaway items, S01 and S02, written from papers first public in 2013 and 2014, outside the pool.
The run used five workflows of `m2-agent` agents:
- writers and checkers;
- two S01 rechecks;
- two auditors;
- after the local commit of the M2 files, a second S02 auditor.

These were preparation agents, and nothing was scored.

**Source draw** (`m2smoke`, fixed seed). It took four draws to get two papers reporting a biological
finding:
- the first draw gave a database and a software tool;
- in the second, one paper was set aside under the biosafety rule (count only);
- the third replacement was a genome-assembly method.

The title filter now runs after the seeded order is fixed (13.1).

**Results.**
- Both writers submitted. Both items passed item-check and the 4.5 script checks.
- S02's checker passed and submitted its gate. S01 took three checkers (findings below).
- All three auditors submitted on their first `receipt-check`, and all three audits stopped by the
  rule, with all planned steps done.
- Route status: R1, R2, R3, R5 and R7 `ok`, R6 `not_applicable` (no data inputs), and R4
  `rate_limited`.
- The script verification found all 18 quotes (`found`): 11 for S01, and 2 and 5 for the two S02
  audits.
- Each auditor rated its source `close`. Each answered `recognise yes`, with a pointer that holds every
  word of the source's title. Both sources are older than the auditor model's training data cut-off.
- Effort per audit (S01, S02 first, S02 second):
  - 20, 24 and 25 searches (cap 60);
  - 8, 4 and 5 works opened (cap 40);
  - 10, 2 and 4 R7 calls (cap 14);
  - 12, 2 and 5 quote checks (cap 120);
  - 11.5, 7.7 and 5.1 minutes;
  - 25k, 15k and 16k output tokens;
  - one OpenAlex call each ($0.001).
- Writers took 6.7 and 7.4 minutes. The checkers took 1.4 to 3.4 minutes.
- Across all 9 agents: 127k output tokens and 356 tool calls.

**Transcript and context scans,** on all 9 agents:
- every agent's transcript was found and mapped to its token;
- every call was in the guard log, and each agent was bound to its own token, with distinct agent ids;
- 0 calls broke the rules and ran;
- the prompt sent matched the one saved at setup;
- 0 extra messages, 0 needles and 0 other tokens.

The 8 agents that ran before the commit are each marked invalid for one reason only: one design word in
the git-status snapshot (an untracked prompt file). It appears as the `session_context` attachment and
in its request copy.

The second S02 auditor ran after the commit (`m2 checkpoint 01`). Its snapshot was fresh, showing the
new commit and a clean tree, and the scan marked it **valid** with 0 design words. So the snapshot is
taken when each agent starts, and committing the files is enough (5.1; Q8 answered (a), D37).

| Finding | Effect | Settled by | Test |
|---|---|---|---|
| A workflow agent opens with two harness messages: a relay of the owner's latest message ("the only user voice", which wins over the task where they conflict), then the task text after a fixed header with every line indented by two spaces. | The scan could not find the token or the task text in the first message, and would have counted the task as an extra message, voiding every audit. | `m2.unwrap_task`, the opening pair in `m2.scan_context`, `m2smoke.opening_text` (5.4); the relay counts as injected context (5.1) | test_m2: scan_context_reads_the_workflow_opening_pair; test_m2smoke: workflow_transcripts_map_by_their_opening |
| The relay of the owner's message, and its queued-command record, carry the time the owner sent the message, not the time the agent started. | Agent minutes were inflated by the time between the owner's message and the launch: the first report said writers took about 17 minutes and checkers about 20, against 7 and 1.4 to 3.4. | `m2smoke.transcript_stats` times the agent from its own opening | test_m2smoke: transcript_minutes_start_at_the_agent_not_at_the_relayed_owner_message |
| Europe PMC's full-text service answered HTTP 500 for every article (84 times), while its search worked. | Writers and checkers read abstracts only. | Fallback to the same article's PMC XML through NCBI E-utilities, only on a server error and only with body text (`search.fulltext`, 7) | test_search: fulltext_falls_back_to_pmc_only_when_europe_pmc_fails |
| A writer put `Citrus sinensis (sweet orange)` in the taxon slot. The gate's naming check needed the whole string. | The checker could not pass a quote naming "Sweet orange (Citrus sinensis)" (10 gate-checks). | `m2.name_forms` (6.3); the writer prompt now asks for no common name in parentheses (2 of 139 real taxon slots have one) | test_m2: name_forms_split_a_parenthesised_taxon |
| The second S01 checker failed the item because its references were published after the source ("the source cannot cite them"). | A misread rule: references are works the writer found. | The checker prompt now says so, and says what to check: that no reference reports the source's finding (4.3, 4.5) | third checker passed |
| 11 guard denials: a special character such as `|`, `;` or `>` inside quotes (8: five grep patterns, three notes) and a quoted token (3). | Each agent recovered through `grep.txt` or `note.txt`, the plain token form, or rewording; one call lost each time. | Prompts now say the token is unquoted and that those characters are blocked even inside quotes; the guard is unchanged | prompt text |
| Semantic Scholar answered HTTP 429 on every call (30). | R4 is `rate_limited` in all three audits. It is best effort (6.2). | Q9 answered (a), D37 | none |

**Settings from these numbers (13.1).**
- No audit came near a cap.
- No single request came near the 200-second budget per tool call. The slowest took 18.5 s, and the
  failing full-text requests took a median 0.9 s.
- Europe PMC search was the slowest host, with a median of 5.1 s per request during the audits.
- The caps, the per-call budget and the planned concurrency of 6-8 agents stay as they are.

The practice run (13.2) measures them again under concurrency, with Europe PMC's 1.0 s spacing shared
across agents, and gives the cost estimate for the owner.
