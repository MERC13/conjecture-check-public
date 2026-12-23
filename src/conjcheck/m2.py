"""M2 prior-art pilot: the deterministic parts (protocol/m2-protocol.md).

Agents do the reading; this module does everything a script can check: number rounding, the wording
lint, statistics, and the transcript scan that proves an auditor used no other network path and read
no other file. Draws, item building, receipts and scoring are added as the protocol freezes them.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

from . import config

PRIVATE = Path.home() / "conjecture-check-private" / "m2"      # answer key and writer outputs: never in the repo

# ---------------------------------------------------------------- rounding (protocol 4.1)

# A number token: not glued to a letter, digit, '_' or '.' on the left, and not followed by a letter or
# digit (so 16S, H3K27me3, tRNA-Cys2 and 1e-5 are left alone). Thousands separators and decimals allowed.
_NUM = re.compile(r"(?<![A-Za-z0-9_.\-])(-?)(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![A-Za-z0-9_]|\.\d|,\d{3})")


def round_sig(x: float, sig: int = 2) -> float:
    if x == 0:
        return 0.0
    return round(x, sig - 1 - int(math.floor(math.log10(abs(x)))))


def _fmt_number(v: float, had_comma: bool, decimals_in: int) -> str:
    if v == int(v) and abs(v) >= 1:
        s = f"{int(v):,}" if had_comma or abs(v) >= 10000 else str(int(v))
        return s
    # keep at most as many decimals as needed for 2 significant figures
    d = max(0, 1 - int(math.floor(math.log10(abs(v))))) if v else 0
    out = f"{v:.{d}f}"
    return out.rstrip("0").rstrip(".") if "." in out else out      # never add precision: 0.5, not 0.50


# a strain, cell-line or collection designation ends right before the number: an all-caps token
# (PCC, ATCC, DSM, HEK, NCIB, SILVA) or a species epithet after a genus (B. subtilis 168)
_NAME_BEFORE = re.compile(r"(?:\b(?P<tok>[A-Z]{2,}[A-Za-z]*)|\b(?P<genus>[A-Z](?:[a-z]+|\.))\s+(?P<epi>[a-z]{2,}))[\s-]$")
_EPI_ABBR = re.compile(r"(?:is|us|um|a|ae|i|ii|ns|es|ix|ex|er|or)$")     # after an initial: B. subtilis, P. aeruginosa
_EPI_FULL = re.compile(r"(?:is|us|um|ae|ii|i|ix|ex)$")                  # after a full genus: Latin-only endings
_NOT_GENUS = set("""many most some these those all any both each every few several such other our their the this
that no only nearly about over under in of for with among across gut human mouse rat plant total mean median
average one two three four five six seven eight nine ten""".split())
_NOT_EPITHET = set("""analysis basis axis synthesis genesis status virus focus nucleus genus consensus census
medium spectrum serum maximum minimum optimum datum index complex apex matrix appendix cortex vertex loci fungi
nuclei foci stimuli""".split())
_NOT_NAMES = {"DNA", "RNA", "MRNA", "RRNA", "TRNA", "ATP", "GTP", "NAD", "NADH", "NADPH", "GC", "AT", "PCR", "OD",
              "CO", "UV", "MW", "KDA", "BP", "KB", "MB", "GB", "SNP", "SNPS", "ORF", "ORFS", "CFU", "MIC"}


def _names_strain(nm: re.Match | None) -> bool:
    """True when the words before a number name a strain, cell line or collection entry."""
    if nm is None:
        return False
    if nm.group("tok"):
        return nm.group("tok").upper() not in _NOT_NAMES
    genus, epi = nm.group("genus"), nm.group("epi")
    if genus.endswith("."):
        return bool(_EPI_ABBR.search(epi))
    return (genus.lower() not in _NOT_GENUS and epi not in _NOT_EPITHET and bool(_EPI_FULL.search(epi)))


def round_numbers(text: str, sig: int = 2) -> str:
    """Round every free-standing number to `sig` significant figures (protocol 4.1). A plain integer
    that names a strain, cell line or collection entry (PCC 6803, ATCC 25922, B. subtilis 168,
    Bacillus subtilis 168) is left as it is; ordinary words before a number ("Many genes 1234") are
    not a name."""
    def rep(m: re.Match) -> str:
        sign, intpart, frac = m.group(1), m.group(2), m.group(3) or ""
        nm = _NAME_BEFORE.search(text[max(0, m.start() - 60):m.start()])
        if not sign and not frac and "," not in intpart and _names_strain(nm):
            return m.group(0)
        raw = float((intpart.replace(",", "")) + frac)
        r = round_sig(raw, sig)
        return sign + _fmt_number(r, "," in intpart, len(frac) - 1 if frac else 0)
    return _NUM.sub(rep, text)


# ---------------------------------------------------------------- wording lint (protocol 11)

LINT_WORDS = re.compile(
    r"\b(?:known|wrong|refut\w*|disprov\w*|debunk\w*|false|incorrect|invalid\w*|not\s+novel|"
    r"already\s+(?:shown|established|reported|demonstrated|known)|well[- ]established|validat\w*|"
    r"prove[sdn]?|previously\s+(?:shown|reported|described)|first\s+(?:shown|reported|described)|"
    r"has\s+been\s+(?:shown|reported|described|demonstrated)|established\s+(?:that|finding))\b", re.I)

# Comparison words that make a direction_or_number slot a direction (protocol 4.1, 6.3).
DIR_WORDS = re.compile(
    r"\b(?:higher|lower|greater|smaller|larger|more|fewer|less|increas\w*|decreas\w*|gain(?:s|ed)?|"
    r"loss(?:es)?|lost|los(?:e|es|ing)|present|absent|presence|absence|enrich\w*|deplet\w*|expan\w*|"
    r"contract(?:ed|ion|s)?|reduc\w*|elevat\w*|positive(?:ly)?|negative(?:ly)?|up-?regulat\w*|"
    r"down-?regulat\w*|faster|slower|longer|shorter|earlier|later|above|below|exceed\w*)\b", re.I)


def has_direction(slot: str | None) -> bool:
    """True if the item's direction_or_number slot states a direction (a comparison word), not only a
    number. Otherwise the item counts as having no direction: not_applicable, no T4, taxon change only."""
    return bool(slot) and bool(DIR_WORDS.search(slot))


def direction_words(slot: str | None) -> list[str]:
    return list(dict.fromkeys(m.group(0).lower() for m in DIR_WORDS.finditer(slot or "")))
LAB_WORDS = re.compile(
    r"\b(?:experiment\w*|assay\w*|knock[- ]?(?:out|down)\w*|cultur\w*|transfect\w*|PCR|qPCR|RT-PCR|CRISPR|"
    r"mutagenes\w*|clon(?:e|ed|ing)\b|wet[- ]lab|laborator\w*|bench\w*|incubat\w*|inoculat\w*|"
    r"stain\w*|microscop\w*|western blot\w*|in vitro|in vivo)\b", re.I)


def lint(text: str) -> list[str]:
    """Forbidden judgement words in our wording (receipts, reports, site)."""
    return sorted({m.group(0).lower() for m in LINT_WORDS.finditer(text or "")})


def lint_would_change(text: str) -> list[str]:
    """`would_change_label` may name publications or datasets only, never laboratory work."""
    return sorted({m.group(0).lower() for m in LAB_WORDS.finditer(text or "")} | set(lint(text)))


# ---------------------------------------------------------------- statistics (protocol 9)

def wilson(x: int, n: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """95% Wilson score interval for x successes in n trials."""
    if n == 0:
        return (0.0, 1.0)
    p = x / n
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (max(0.0, (c - h) / d), min(1.0, (c + h) / d))


def cohen_kappa(a: list[str], b: list[str]) -> float | None:
    """Cohen's kappa for two raters over the same items; None when undefined (chance agreement 1)."""
    if len(a) != len(b) or not a:
        raise ValueError("need two equal-length, non-empty label lists")
    n = len(a)
    cats = sorted(set(a) | set(b))
    po = sum(x == y for x, y in zip(a, b)) / n
    pe = sum((a.count(c) / n) * (b.count(c) / n) for c in cats)
    if pe == 1:
        return None
    return (po - pe) / (1 - pe)


def hypergeom_tail(k: int, N: int = 40, K: int = 15, n: int = 15) -> float:
    """P(X >= k) for X ~ Hypergeometric(N, K, n): a spotter picking n of N, K of them real."""
    tot = math.comb(N, n)
    return sum(math.comb(K, i) * math.comb(N - K, n - i) for i in range(k, min(K, n) + 1)) / tot


# ---------------------------------------------------------------- transcript scan (protocol 6.1)

def _sha_input(ti: dict) -> str:
    import hashlib
    return hashlib.sha256(json.dumps(ti, sort_keys=True).encode()).hexdigest()


def read_guard_log(path: Path | None = None) -> list[dict]:
    path = path or (config.STATE / "m2" / "guard.jsonl")
    if not Path(path).exists():
        return []
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


KIND_WORDS = r"(?:control|negative|real|written|decoy|near-miss|altered|source|replacement|spotter|withdrawn)"
KIND_NEAR = re.compile(r"\bP\d{2}\b[^\n]{0,60}\b" + KIND_WORDS + r"\b|\b" + KIND_WORDS + r"\b[^\n]{0,60}\bP\d{2}\b", re.I)
TOKEN_RX = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")


def _blocks(rec: dict) -> list[dict]:
    content = (rec.get("message") or {}).get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


_REMINDER_RX = re.compile(r"<system-reminder(?:\s[^>]*)?>.*?</system-reminder(?:\s[^>]*)?>", re.S)
_HARNESS_NUDGE_RX = re.compile(r"^\[handback-[a-z-]+\]")
# A workflow agent opens with two harness messages (smoke test, 2026-12-21): a relay of the owner's
# latest message to the coordinator, then the computed task text after a fixed header, every line
# indented by two spaces.
WF_REQUEST = "[Workflow harness \u2014 user request]"
WF_TASK = "[Workflow harness \u2014 computed task]"


def unwrap_task(text: str) -> str | None:
    """The task text inside the workflow harness's computed-task wrapper, with the harness's two-space
    indent removed from every line; None when the text is not that wrapper."""
    t = (text or "").lstrip()
    if not t.startswith(WF_TASK):
        return None
    body = t.partition("\n")[2]
    return "\n".join(x[2:] if x.startswith("  ") else x for x in body.split("\n"))


def _opening_kind(text: str) -> str | None:
    t = (text or "").lstrip()
    return "request" if t.startswith(WF_REQUEST) else "task" if t.startswith(WF_TASK) else None


def _is_reminder(text: str) -> bool:
    """Only harness system reminders, with or without attributes on their tags (<system-reminder id="...">):
    nothing may be left once the reminder blocks are taken out."""
    t = (text or "").strip()
    return bool(t) and not _REMINDER_RX.sub("", t).strip()


def _is_copy(rec: dict) -> bool:
    """Records that copy what was sent to the API (api-request, api-request-blob, api-request-shape):
    they repeat messages already in the transcript, so they are not counted as messages or calls."""
    return str(rec.get("type") or "").startswith("api-request")


def _hook_path_forms(ti: dict) -> list[dict]:
    """The input as the hook may have received it. Claude Code normalises a file_path before PreToolUse
    (backslashes, `..` resolved, a Git Bash /c/... path as C:\\..., a relative path from the project),
    so a transcript call is matched to the guard log under each of these forms."""
    import ntpath
    fp = ti.get("file_path")
    if not isinstance(fp, str) or not fp:
        return [ti]
    cands = [ntpath.normpath(fp)]
    m = re.match(r"^/([A-Za-z])/(.*)$", fp)
    if m:
        cands.append(ntpath.normpath(f"{m.group(1).upper()}:/{m.group(2)}"))
    elif not re.match(r"^(?:[A-Za-z]:|[\\/])", fp):
        cands.append(ntpath.normpath(ntpath.join(str(config.ROOT), fp)))
    return [ti] + [dict(ti, file_path=c) for c in dict.fromkeys(cands) if c != fp]


def scan_context(path: Path, token: str, first_prompt: str | None = None, needles: list[dict] | None = None) -> dict:
    """What reached one agent besides its tool results (protocol 5.4, 6.1).

    - first_prompt_found: the rendered task text appears verbatim in the opening: the first user
      message, or, for a workflow agent, the harness's computed-task message once its two-space
      indent is removed (unwrap_task). The harness's relay of the owner's message is part of the
      opening too, and counts as injected context.
    - extra_messages: user-role text after the first message that is not a tool result, a harness
      system reminder or the compaction summary (a coordinator message): it invalidates the audit.
      Records that copy the API request (_is_copy) are skipped; the harness's own report nudges
      (isMeta, "[handback-...]") are counted apart as harness_nudges.
    - context_hits: in everything the agent saw before its first tool call, counts of key
      identifiers (needles), other agents' tokens, and P-numbers next to a kind word. Counts only,
      never the values. design_words counts the 5.4 design words in what Claude Code injected
      rather than what the run wrote: every user-role system reminder (the copied coordinator
      message, the git status) and the attachments, except the connected MCP servers' own
      instructions (third-party text) and the harness's copy of the answer the agent itself had
      already submitted (amendment A6). Any hit invalidates the audit."""
    recs = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            recs.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    from .m2prompts import design_lint
    pre: list[str] = []
    injected: dict[str, None] = {}
    first_user: list[str] | None = None
    extra = nudges = 0
    tool_seen = replied = False
    submitted: dict = {}                       # the agent's own structured answers, by tool call id
    for rec in recs:
        role = (rec.get("message") or {}).get("role") or rec.get("type")
        bl = _blocks(rec)
        texts = [b.get("text", "") for b in bl if b.get("type") == "text"]
        if role == "assistant":
            submitted.update({b.get("id"): b.get("input") for b in bl
                              if b.get("type") == "tool_use" and b.get("name") == "StructuredOutput"})
        if not tool_seen:
            pre += texts
            if rec.get("attachment"):
                pre.append(json.dumps(rec["attachment"], ensure_ascii=False))
        a = rec.get("attachment")
        own = isinstance(a, dict) and a.get("type") == "structured_output" and a.get("toolUseID") in submitted \
            and a.get("data") == submitted[a["toolUseID"]]
        if isinstance(a, dict) and a.get("type") != "mcp_instructions_delta" and not own:
            injected[json.dumps(a, ensure_ascii=False, sort_keys=True)] = None
        if role == "user":
            for t in texts:
                injected.update({x: None for x in _REMINDER_RX.findall(t)})
                if _opening_kind(t) == "request":
                    injected[t] = None
        if _is_copy(rec):
            pass
        elif role == "user":
            if first_user is None and texts:
                first_user = list(texts)
            elif not replied and texts and all(_opening_kind(t) for t in texts if t.strip()):
                first_user += texts                      # the workflow harness's opening pair
            elif rec.get("isMeta") and texts and all(_HARNESS_NUDGE_RX.match(t.strip()) for t in texts if t.strip()):
                nudges += 1
            elif not rec.get("isCompactSummary"):
                extra += sum(1 for t in texts if t.strip() and not _is_reminder(t))
        if role == "assistant" and not _is_copy(rec):
            replied = True
            if any(b.get("type") == "tool_use" for b in bl):
                tool_seen = True
    blob = "\n".join(pre)
    hits = {"needles": 0, "other_tokens": 0, "kind_near_item": 0,
            "design_words": len(design_lint("\n".join(injected)))}
    for nd in needles or []:
        if nd["rx"].search(token):
            continue                                     # the agent's own token is meant to be there
        if nd["rx"].search(blob):
            hits["needles"] += 1
    hits["other_tokens"] = len({t for t in TOKEN_RX.findall(blob) if t != token})
    hits["kind_near_item"] = len(KIND_NEAR.findall(blob))
    opening = [x for t in first_user or [] for x in (t, unwrap_task(t)) if x]
    found = None if first_prompt is None else any(first_prompt.strip() in x for x in opening)
    return {"first_prompt_found": found, "extra_messages": extra, "harness_nudges": nudges, "context_hits": hits,
            "valid": (found is not False) and extra == 0 and not any(hits.values())}


def scan_transcript(path: Path, token: str, guard_log: list[dict] | None = None, agent_id: str | None = None,
                    first_prompt: str | None = None, needles: list[dict] | None = None) -> dict:
    """Every tool call in one agent transcript, checked again with the guard's rules (protocol 5.2).

    A call that breaks the rules is 'blocked' when the guard log holds a denial for the same input
    (and agent, when known): the guard stopped it, and the audit stays valid. Otherwise it counts as
    'executed', which invalidates the audit. guard_seen says whether the guard logged any call of
    this agent at all; an audit where it did not is invalid too (the hook did not run)."""
    from . import m2guard
    glog = guard_log if guard_log is not None else read_guard_log()
    if agent_id:
        glog = [g for g in glog if g.get("agent_id") == agent_id]
    denied = {g.get("input_sha256") for g in glog if g.get("allowed") is False}
    allowed_seen = {g.get("input_sha256") for g in glog if g.get("allowed") is True}
    blocked, executed, calls, unlogged = [], [], 0, 0
    seen_ids: set = set()
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if _is_copy(rec):
            continue
        content = (rec.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for c in content:
            if not isinstance(c, dict) or c.get("type") != "tool_use":
                continue
            if c.get("id"):
                if c["id"] in seen_ids:
                    continue                              # one call written twice
                seen_ids.add(c["id"])
            calls += 1
            name, ti = c.get("name"), c.get("input") or {}
            why = m2guard.rule_check(name, ti)
            if not why and name not in m2guard.OUTPUT_TOOLS:
                t = m2guard.token_of({"tool_name": name, "tool_input": ti})
                if t != token:
                    why = "another token"
            sha = _sha_input(ti)
            forms = {_sha_input(f) for f in _hook_path_forms(ti)}
            entry = {"tool": name, "why": why, "input_sha256": sha}
            if name == "Bash":
                entry["command_head"] = str(ti.get("command", ""))[:160]
            if forms & denied and not forms & allowed_seen:
                # a logged denial: the hook ran and nothing executed, whatever the reason
                blocked.append(dict(entry, why=why or "denied by the guard"))
            elif why:
                executed.append(entry)
            elif not forms & allowed_seen:
                unlogged += 1
    ctx = scan_context(path, token, first_prompt, needles)
    return {"token_sha256": _sha_input({"t": token}), "transcript": str(path), "tool_calls": calls,
            "blocked": blocked, "executed": executed, "guard_seen": bool(glog),
            "allowed_calls_not_in_guard_log": unlogged, "context": ctx,
            "valid": not executed and bool(glog) and unlogged == 0 and ctx["valid"]}


# ---------------------------------------------------------------- rating rubric (protocol 6.3)

TAXON_VALUES = ("same", "narrower", "broader_including", "broader_other", "different", "not_stated")
EP_VALUES = ("same", "broader", "narrower", "different", "not_stated")
DIR_VALUES = ("same", "opposite", "no_difference", "not_stated", "not_applicable")
BASIS_VALUES = ("own_result", "own_proposal", "background_uncited", "attributed", "open_question")
_M = {"same", "broader", "narrower"}
_T = {"same", "narrower", "broader_including"}
RANK = {"unrelated": 0, "related": 1, "close": 2}
LABELS = {"close": "close prior report found", "related": "related prior work found",
          "unrelated": "no close prior work found in the sources searched"}


class RubricError(ValueError):
    pass


def check_slots(slots: dict, direction_applicable: bool, lineage_known: bool) -> None:
    """Raise RubricError if a slot table uses a value the rubric does not allow for this item."""
    for k, allowed in (("taxon", TAXON_VALUES), ("entity", EP_VALUES), ("phenomenon", EP_VALUES),
                       ("direction", DIR_VALUES)):
        if slots.get(k) not in allowed:
            raise RubricError(f"{k}: {slots.get(k)!r} is not one of {', '.join(allowed)}")
    if direction_applicable and slots["direction"] == "not_applicable":
        raise RubricError("direction: not_applicable is only for items whose direction is null")
    if not direction_applicable and slots["direction"] != "not_applicable":
        raise RubricError("direction: the item has no direction, so it must be not_applicable")
    if not lineage_known and slots["taxon"] in ("narrower", "broader_including", "broader_other"):
        raise RubricError("taxon: the item's lineage is unknown, so containment cannot be claimed")


def rate(slots: dict, basis: str, direction_applicable: bool = True, lineage_known: bool = True) -> str:
    """close / related / unrelated from a slot table and a basis (protocol 6.3)."""
    if basis not in BASIS_VALUES:
        raise RubricError(f"basis: {basis!r} is not one of {', '.join(BASIS_VALUES)}")
    check_slots(slots, direction_applicable, lineage_known)
    tx, en, ph, di = slots["taxon"], slots["entity"], slots["phenomenon"], slots["direction"]
    close_pattern = (tx in _T and en in ("same", "broader") and ph == "same"
                     and di in ("same", "not_applicable"))
    if close_pattern and basis in ("own_result", "own_proposal"):
        return "close"
    if close_pattern or (en in _M and ph in _M) or (tx in _T and en in _M):
        return "related"
    return "unrelated"


def verified_rating(slots: dict, basis: str, verified_slots: set[str], **kw) -> str:
    """Rating recomputed with every slot whose quote is not verified treated as not_stated (protocol 7)."""
    s = dict(slots)
    for k in ("taxon", "entity", "phenomenon", "direction"):
        if k not in verified_slots and s[k] not in ("not_stated", "not_applicable"):
            s[k] = "not_stated"
    return rate(s, basis, **kw)


def label_of(ratings: list[str]) -> str:
    best = max((RANK[r] for r in ratings), default=0)
    return {v: k for k, v in RANK.items()}[best]


# ---------------------------------------------------------------- more statistics (protocol 5.3, 9)

def pabak(a: list[str], b: list[str]) -> float:
    """Prevalence- and bias-adjusted kappa for k categories: (k*po - 1) / (k - 1), k = 3 labels."""
    if len(a) != len(b) or not a:
        raise ValueError("need two equal-length, non-empty label lists")
    k = 3
    po = sum(x == y for x, y in zip(a, b)) / len(a)
    return (k * po - 1) / (k - 1)


def auc(pos: list[float], neg: list[float]) -> float:
    """P(score of a random positive > a random negative), ties counting one half."""
    if not pos or not neg:
        raise ValueError("need both groups")
    s = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg)
    return s / (len(pos) * len(neg))


def auc_permutation_p(scores: dict[str, float], positives: set[str], n_perm: int = 10000,
                      seed: str = "conjecture-check M2 spotter permutation") -> tuple[float, float]:
    """(AUC, one-sided permutation p-value) for `positives` scoring higher than the rest."""
    import random
    keys = sorted(scores)
    obs = auc([scores[k] for k in keys if k in positives], [scores[k] for k in keys if k not in positives])
    rng = random.Random(seed)
    npos = sum(k in positives for k in keys)
    ge = 0
    vals = [scores[k] for k in keys]
    for _ in range(n_perm):
        idx = set(rng.sample(range(len(keys)), npos))
        a = auc([vals[i] for i in idx], [vals[i] for i in range(len(keys)) if i not in idx])
        ge += a >= obs - 1e-12
    return obs, (ge + 1) / (n_perm + 1)


def pooled_hits_tail(k: int, spotters: int = 3, N: int = 40, K: int = 15, n: int = 15) -> float:
    """P(sum of correct picks over independent chance spotters >= k)."""
    single = [math.comb(K, i) * math.comb(N - K, n - i) / math.comb(N, n) for i in range(min(K, n) + 1)]
    dist = [1.0]
    for _ in range(spotters):
        new = [0.0] * (len(dist) + len(single) - 1)
        for i, p in enumerate(dist):
            for j, q in enumerate(single):
                new[i + j] += p * q
        dist = new
    return sum(dist[k:])


# ---------------------------------------------------------------- receipts (protocol 6.5)

WOULD_CHANGE = {
    "same_phenomenon_publication": "a publication or preprint reporting the same {phenomenon} in {taxon}",
    "broader_narrower_group_publication": "a publication reporting {phenomenon} in a broader or narrower group than {taxon}",
    "public_dataset": "a public dataset covering {taxon}",
    "database_record": "a database record linking {entity} and {phenomenon}",
}
NOT_SEARCHED = ["patents", "paywalled full text", "non-English work", "sources outside the routes listed"]
FIXED_SENTENCE = ("This label reports what our search found in the sources listed. It is not a judgement of whether "
                  "the claim is true, and not a judgement of eligibility for any grant. The search may have missed "
                  "relevant work, for the reasons listed under not_searched.")
QUOTED_SLOT_VALUES = {"same", "broader", "narrower", "broader_including"}
BAD_SECTION = re.compile(r"method|material|supplement|experimental\s+(?:procedure|section|design)|"
                         r"star\s*methods|online\s+methods", re.I)
ABBREV = ("sp.", "spp.", "subsp.", "str.", "var.", "vs.", "cf.", "e.g.", "i.e.", "al.", "fig.", "figs.",
          "ca.", "approx.", "no.", "nov.", "gen.", "comb.", "ref.", "refs.", "eq.", "resp.")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def sentences_in(text: str) -> list[str]:
    """Split at a full stop, question or exclamation mark followed by a capital letter, except after
    a listed abbreviation or a single capital initial (E. coli)."""
    out, cur = [], ""
    for part in SENT_SPLIT.split(text.strip()):
        cur = (cur + " " + part) if cur else part
        tail = cur.rsplit(None, 1)[-1].lower() if cur.split() else ""
        if tail in ABBREV or re.fullmatch(r"[a-z]\.", tail):
            continue
        out.append(cur)
        cur = ""
    if cur:
        out.append(cur)
    return out


def _norm_or_none(x: str):
    from .search import norm_id, ToolError
    try:
        return norm_id(x)
    except (ToolError, AttributeError):
        return None


def opened_works(log: list[dict]) -> list[dict]:
    """Opened, not withheld, not refused or failed: [{'ids': [...], 'qid': n, 'version': ...}]."""
    out = []
    for r in log:
        if r.get("refused") or r.get("error") or r.get("withheld"):
            continue
        if r.get("cmd") in ("open", "fulltext", "ref") and r.get("opened"):
            o = r["opened"]
            out.append({"ids": o.get("ids", []), "qid": r.get("qid"), "version": o.get("version"), "fp": o.get("fp")})
    return out


def _route_status(item: dict, log: list[dict], syn: dict, rated_by_id: dict | None = None,
                  st: dict | None = None) -> dict:
    """Per route: planned steps and how each ended, from its last non-busy attempt (protocol 6.5).
    An R5 step whose work was withheld counts as `withheld` (a count; the state says which)."""
    from .m2tool import plan, TEMPLATE_ROUTES
    steps = [s for s in plan(item, syn) if not s.get("na")]
    wrefs = set((st or {}).get("withheld_refs", []))
    out = {}
    for route in ("R1", "R2", "R3", "R4", "R5", "R6"):
        mine = [s for s in steps if s["route"] == route]
        if not mine:
            reason = {"R5": "no references", "R6": "no data inputs"}.get(route, "no applicable templates")
            out[route] = {"status": "not_applicable", "reason": reason}
            continue
        ok = rl = sb = fail = wh = 0
        for s in mine:
            if "ref" in s and s["ref"] in wrefs:
                wh += 1
                continue
            lines = [r for r in log if not r.get("refused") and not r.get("busy") and (
                ("template" in s and r.get("cmd") == "template" and r.get("route") == route and r.get("template") == s["template"])
                or ("ref" in s and r.get("cmd") == "ref" and r.get("ref") == s["ref"])
                or ("accession" in s and r.get("cmd") == "accession" and r.get("query") == s["accession"]))]
            r = lines[-1] if lines else None
            if r is None:
                fail += 1
            elif r.get("route_status") == "skipped_budget":
                sb += 1
            elif not r.get("error"):
                ok += 1
            elif "429" in str(r.get("error")) or r.get("status") == 429:
                rl += 1
            else:
                fail += 1
        n = len(mine)
        status = ("ok" if ok + wh == n else "partial" if ok else "skipped_budget" if sb == n else
                  "rate_limited" if rl and not fail and not sb else "failed")
        out[route] = {"status": status, "planned": n, "ok": ok, "rate_limited": rl, "skipped_budget": sb,
                      "failed": fail}
        if route == "R5":
            out[route]["withheld"] = wh
    r7 = [r for r in log if r.get("cmd") in ("citations", "references") and not r.get("refused") and not r.get("busy")]
    need = r7_required(log, rated_by_id or {})
    if not need:
        out["R7"] = {"status": "not_applicable", "reason": "no work rated related or close", "calls": len(r7)}
    else:
        done = sum(1 for ids in need for which in ("citations", "references")
                   if any(r.get("cmd") == which and r.get("work") in ids and not r.get("error") for r in r7))
        planned = 2 * len(need)
        out["R7"] = {"status": "ok" if done == planned else "partial" if done else "failed",
                     "planned": planned, "ok": done, "calls": len(r7)}
    return out


def _effort(log: list[dict]) -> dict:
    from .m2tool import counts
    per: dict[str, int] = {}
    listed: set[str] = set()
    dropped = {"after_cutoff": 0, "undated": 0, "withheld_screen": 0}
    for r in log:
        if r.get("refused"):
            continue
        if (r.get("cmd") in ("template", "epmc", "pubmed", "s2", "accession") and not r.get("busy")
                and r.get("route_status") != "skipped_budget"):            # as counted by m2tool.counts
            k = f"{r.get('route')}:{r.get('template') or 'free'}"
            per[k] = per.get(k, 0) + 1
        for h in r.get("hits", []):
            if h.get("ids"):
                listed.add(h["ids"][0])
        for d in r.get("dropped", []):
            dropped[d.get("reason")] = dropped.get(d.get("reason"), 0) + 1
    c = counts(log)
    return {"searches": c["search"], "lookups": c["lookup"], "opens": c["open"], "citation_calls": c["r7"],
            "searches_by_route_template": per, "works_listed": len(listed),
            "works_opened": len({o["ids"][0] for o in opened_works(log) if o["ids"]}), "records_dropped": dropped}


FREE_CMDS = ("epmc", "pubmed", "s2", "accession")
MATCH_VALUES = {"same", "narrower", "broader_including"}


def match_key(rating: str | None, slots: dict | None) -> tuple[int, int]:
    """How good a match a rated work is (protocol 6.2 step 6): (rating rank, number of slots rated
    same, narrower or broader_including)."""
    sl = slots or {}
    return (RANK.get(rating or "", 0),
            sum(1 for k in ("taxon", "entity", "phenomenon", "direction") if sl.get(k) in MATCH_VALUES))


def _opened_ids_in(recs) -> set[str]:
    s: set[str] = set()
    for r in recs:
        if r.get("refused") or r.get("error") or r.get("withheld") or r.get("busy"):
            continue
        if r.get("cmd") in ("open", "fulltext", "ref") and r.get("opened"):
            s.update(r["opened"].get("ids", []))
    return s


def free_form_windows(log: list[dict]) -> list[tuple[int, set[str]]]:
    """For each counted free-form search (protocol 6.2 step 6): (its position in the log, the
    identifiers of works it listed first and that were opened before the next counted free-form
    search; for the last one, at any time). A search that ended busy, rate-limited or failed is not
    counted. Later opens of a work listed by an earlier search do not change that earlier search."""
    idx = [k for k, r in enumerate(log) if not r.get("refused") and r.get("template") == "free"
           and r.get("cmd") in FREE_CMDS and not (r.get("error") or r.get("busy"))]
    out = []
    for j, k in enumerate(idx):
        listed = [set(h.get("ids", [])) for h in log[k].get("hits", []) if h.get("new")]
        end = idx[j + 1] if j + 1 < len(idx) else len(log)
        opened = _opened_ids_in(r for r in log[k + 1:end] if r.get("cmd") in ("open", "fulltext"))
        out.append((k, set().union(*[w for w in listed if w & opened]) if listed else set()))
    return out


def stop_rule(log: list[dict], key_by_id: dict[str, tuple[int, int]]) -> dict:
    """A counted free-form search is productive if a work in its window (free_form_windows) is a
    better match (match_key, from the final ratings) than every work opened before that search. The
    rule is met when the last 5 counted searches were all unproductive; going on past the first point
    where it was met is allowed and reported as overshoot."""
    wins = free_form_windows(log)
    empty = []
    for k, w in wins:
        best = max((key_by_id[i] for i in _opened_ids_in(log[:k]) if i in key_by_id), default=(0, 0))
        got = max((key_by_id[i] for i in w if i in key_by_id), default=(0, 0))
        empty.append(not got > best)
    first = next((k + 5 for k in range(len(empty) - 4) if all(empty[k:k + 5])), None)
    return {"counted": len(wins), "met": len(empty) >= 5 and all(empty[-5:]), "first_met_after": first,
            "overshoot": (len(wins) - first) if first else 0}


def r7_required(log: list[dict], rated_by_id: dict[str, str]) -> list[list[str]]:
    """Works that need R7 both ways: the first min(5, n) works rated related or close, in the order
    they were first listed in this audit (protocol 6.2 R7; this is also the receipt's display order)."""
    order: list[list[str]] = []
    seen: set[str] = set()
    for r in log:
        if r.get("refused"):
            continue
        for h in r.get("hits", []):
            ids = h.get("ids", [])
            if ids and not set(ids) & seen and any(rated_by_id.get(i) in ("related", "close") for i in ids):
                order.append(ids)
            seen.update(ids)
    return order[:5]


def _fold(t: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).strip()


def _names_in(names, texts) -> bool:
    return any(_fold(n) and f" {_fold(n)} " in f" {_fold(t)} " for n in names for t in texts)


def name_forms(name: str | None) -> list[str]:
    """A taxon slot and, for 'Citrus sinensis (sweet orange)', the name before the parenthesis and the
    one inside it, each when it has at least 4 letters (so a strain tag such as '(K-12)' does not
    count as naming the taxon). Found in the smoke test: a quote saying 'Sweet orange (Citrus
    sinensis)' could never name the slot as a whole."""
    if not name:
        return []
    out = [name]
    m = re.fullmatch(r"\s*(.+?)\s*\(([^()]+)\)\s*", name)
    if m:
        out += [p.strip() for p in m.groups() if len(re.findall(r"[A-Za-z]", p)) >= 4]
    return out


def lineage_lookups(log: list[dict]) -> dict[str, dict]:
    """The audit's logged `lineage` lookups: folded name -> {'taxid', 'lineage' (set of taxids, the
    taxon included)}."""
    out = {}
    for r in log:
        if r.get("cmd") == "lineage" and not r.get("refused") and not r.get("error") and r.get("taxid"):
            out[_fold(r.get("name"))] = {"taxid": r["taxid"], "lineage": set(r.get("lineage_taxids") or [])}
    return out


def check_rated_work(r: dict, where: str, o_ids: list[str], rating: str, *, item: dict, st: dict, log: list[dict],
                     quote_lookup=None) -> list[str]:
    """Checks on one rated work's slot table, basis, taxon containment and quotes (protocol 6.3, 6.5).
    Shared by audit receipts and the checker's gate (4.5). Assumes rating is close or related."""
    errs: list[str] = []
    slots_item = item.get("slots") or {}
    dir_app = has_direction(slots_item.get("direction_or_number"))
    lin = item.get("lineage") or []
    lin_known = bool(lin)
    if not isinstance(r.get("slots"), dict):
        return [f"{where}: slots must be an object of slot ratings"]
    try:
        got = rate(r.get("slots") or {}, r.get("basis"), direction_applicable=dir_app, lineage_known=lin_known)
    except RubricError as e:
        return [f"{where}: {e}"]
    if got != rating:
        errs.append(f"{where}: the slot table and basis give {got}, not {rating}")
    v = _norm_or_none(r.get("version", "") or "")
    if not v or v not in o_ids:
        errs.append(f"{where}: version must be one of the identifiers of the opened work ({', '.join(o_ids)})")
        v = o_ids[0]
    quotes = r.get("quotes") or []
    if not isinstance(quotes, list):
        return errs + [f"{where}: quotes must be a list"]
    if len(quotes) > 4:
        errs.append(f"{where}: at most 4 quotes per work")
    covered: dict[str, list[int]] = {}
    for j, q in enumerate(quotes, 1):
        qw = f"{where}.quotes[{j}]"
        if not isinstance(q, dict) or not isinstance(q.get("text"), str) \
                or not isinstance(q.get("slots"), list) or not all(isinstance(x, str) for x in q["slots"]):
            errs.append(f"{qw}: a quote is {{\"text\": \"...\", \"slots\": [\"taxon\", ...]}} (text a string, slots a list)")
            continue
        text, qs = q["text"], q["slots"]
        n = len(text.split())
        if not 6 <= n <= 50:
            errs.append(f"{qw}: a quote must be 6 to 50 words (this one has {n})")
        if len(sentences_in(text)) > 1:
            errs.append(f"{qw}: a quote must lie inside one sentence")
        if not qs or any(x not in ("taxon", "entity", "phenomenon", "direction") for x in qs):
            errs.append(f"{qw}: slots must list taxon, entity, phenomenon and/or direction")
        for x in qs:
            covered.setdefault(x, []).append(j)
        if quote_lookup is not None and text:
            res = quote_lookup(v, text)
            if res.get("status") != "found":
                errs.append(f"{qw}: quote-check on {v} gave {res.get('status')} (it must be found, once)")
            elif BAD_SECTION.search(res.get("section") or ""):
                errs.append(f"{qw}: quotes may not come from methods, materials or supplementary sections")
    sl = r.get("slots") or {}
    taxon_names = [x for x in name_forms(slots_item.get("taxon")) + list((st.get("synonyms") or {}).get("taxon", []))
                   if x]
    tq = [q["text"] for q in quotes if isinstance(q, dict) and isinstance(q.get("text"), str)
          and isinstance(q.get("slots"), list) and "taxon" in q["slots"]]
    tv = sl.get("taxon")
    if not lin_known and tv == "same" and tq and not _names_in(taxon_names, tq):
        errs.append(f"{where}: the item has no lineage, so a 'same' taxon quote must name the item's "
                    "taxon or one of your taxon synonyms")
    if lin_known and tv in ("narrower", "broader_including", "broader_other"):
        item_taxid = lin[-1].get("taxid")
        looks = lineage_lookups(log)
        wt = _fold(r.get("work_taxon"))
        if not wt:
            errs.append(f"{where}: taxon {tv} needs work_taxon: the work's taxon, as a scientific name")
        elif tv == "narrower":
            lk = looks.get(wt)
            if not lk or item_taxid not in lk["lineage"] or lk["taxid"] == item_taxid:
                errs.append(f"{where}: taxon narrower needs a logged `lineage` lookup of work_taxon whose lineage "
                            "contains the item's taxon")
        elif wt not in {_fold(x.get("name")) for x in lin[:-1]}:
            errs.append(f"{where}: taxon {tv}: work_taxon must be one of the item's ancestors in its stored lineage")
        if tv == "broader_including":
            names = taxon_names + [nm for nm, lk in looks.items() if item_taxid in lk["lineage"]]
            if not _names_in(names, tq):
                errs.append(f"{where}: taxon broader_including: a taxon quote must name the item's taxon, one of your "
                            "taxon synonyms, or a taxon whose logged `lineage` lookup contains the item's taxon")
    for x in ("taxon", "entity", "phenomenon", "direction"):
        if sl.get(x) in QUOTED_SLOT_VALUES and x not in covered:
            errs.append(f"{where}: slot {x} is rated {sl.get(x)} but no quote supports it")
    if sl.get("direction") in ("same", "opposite") and not (set(covered.get("phenomenon", [])) & set(covered.get("direction", []))):
        errs.append(f"{where}: phenomenon and direction must be supported by the same quote")
    return errs


RECEIPT_KEYS = ("label", "stopped_by", "would_change_label", "ratings")
RATING_KEYS = ("work", "rating", "version", "basis", "slots", "work_taxon", "quotes")
QUOTE_KEYS = ("text", "slots")
RATING_SLOT_KEYS = ("taxon", "entity", "phenomenon", "direction")


def _type_errors(receipt: dict) -> list[str]:
    """Wrong types anywhere in the receipt (protocol 6.5). Any of these stops the check before a
    value is used, so a malformed receipt is rejected, never a crash."""
    errs = []
    for k in ("label", "stopped_by"):
        if not isinstance(receipt.get(k), str):
            errs.append(f"{k} must be a string")
    wcl = receipt.get("would_change_label")
    if not isinstance(wcl, list) or not all(isinstance(x, str) for x in wcl):
        errs.append("would_change_label must be a list of strings")
    ratings = receipt.get("ratings")
    if not isinstance(ratings, list):
        return errs + ["ratings must be a list"]
    for i, r in enumerate(ratings, 1):
        w = f"ratings[{i}]"
        if not isinstance(r, dict):
            errs.append(f"{w}: must be an object")
            continue
        for k in ("work", "rating"):
            if not isinstance(r.get(k), str):
                errs.append(f"{w}.{k} must be a string")
        for k in ("version", "basis", "work_taxon"):
            if r.get(k) is not None and not isinstance(r.get(k), str):
                errs.append(f"{w}.{k} must be a string")
        sl = r.get("slots")
        if sl is not None:
            if not isinstance(sl, dict):
                errs.append(f"{w}.slots must be an object of slot ratings")
            else:
                extra = sorted(set(sl) - set(RATING_SLOT_KEYS))
                if extra:
                    errs.append(f"{w}.slots: unknown field(s): {', '.join(extra)} (allowed: {', '.join(RATING_SLOT_KEYS)})")
                if any(v is not None and not isinstance(v, str) for v in sl.values()):
                    errs.append(f"{w}.slots: each value must be a string")
        qs = r.get("quotes")
        if qs is not None:
            if not isinstance(qs, list):
                errs.append(f"{w}.quotes must be a list")
            else:
                for j, q in enumerate(qs, 1):
                    if not (isinstance(q, dict) and isinstance(q.get("text"), str) and isinstance(q.get("slots"), list)
                            and all(isinstance(x, str) for x in q["slots"])):
                        errs.append(f"{w}.quotes[{j}]: a quote is an object with text (a string) and slots (a list of strings)")
    return errs


def _schema_errors(receipt: dict) -> list[str]:
    """Fields outside the receipt format (protocol 6.5): free text cannot reach the stored receipt."""
    errs = []
    extra = sorted(set(receipt) - set(RECEIPT_KEYS))
    if extra:
        errs.append(f"unknown field(s): {', '.join(extra)} (allowed: {', '.join(RECEIPT_KEYS)})")
    for i, r in enumerate(receipt.get("ratings") or [], 1):
        if not isinstance(r, dict):
            errs.append(f"ratings[{i}]: must be an object")
            continue
        extra = sorted(set(r) - set(RATING_KEYS))
        if extra:
            errs.append(f"ratings[{i}]: unknown field(s): {', '.join(extra)} (allowed: {', '.join(RATING_KEYS)})")
        for j, q in enumerate(r.get("quotes") or [] if isinstance(r.get("quotes"), list) else [], 1):
            if isinstance(q, dict) and set(q) - set(QUOTE_KEYS):
                errs.append(f"ratings[{i}].quotes[{j}]: unknown field(s): {', '.join(sorted(set(q) - set(QUOTE_KEYS)))}")
    return errs


def _strings(x, path: str = ""):
    """Every string in a receipt with its path, except quote text and identifiers."""
    if isinstance(x, str):
        if not re.search(r"\.quotes\[\d+\]\.text$|\.(?:work|version)$", path):
            yield path, x
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _strings(v, f"{path}.{k}" if path else str(k))
    elif isinstance(x, list):
        for i, v in enumerate(x, 1):
            yield from _strings(v, f"{path}[{i}]")


def check_receipt(receipt: dict, item: dict, log: list[dict], st: dict, *, role: str = "auditor",
                  quote_lookup=None, other_logs: list[list[dict]] = (),
                  other_states: list[dict] = ()) -> tuple[list[str], dict]:
    """(errors, final receipt with the script-computed blocks). An empty error list means it passes.

    An adjudicator's receipt (protocol 8) skips the planned-steps, stop-rule and R7 checks; it rates
    only works it opened itself (every one of them), and stopped_by is `adjudication`. The auditors'
    logs and states (`other_logs`, `other_states`) only extend the withheld set."""
    from .m2tool import CAPS, counts, plan_complete, withheld_ids
    errs: list[str] = []
    if not isinstance(receipt, dict):
        return ["the receipt must be a JSON object"], {}
    for k in ("label", "ratings", "would_change_label", "stopped_by"):
        if k not in receipt:
            errs.append(f"missing field: {k}")
    if errs:
        return errs, {}
    terrs = _type_errors(receipt)
    if terrs:
        return terrs + _schema_errors(receipt), {}
    errs += _schema_errors(receipt)
    slots_item = item.get("slots") or {}
    opened = opened_works(log)
    wh = withheld_ids(log, st)
    for ol, os_ in zip(list(other_logs), list(other_states) + [None] * len(other_logs)):
        wh |= withheld_ids(ol, os_)
    # one work = every opened record sharing an identifier (Europe PMC can give one work different id lists)
    groups: list[set[str]] = []
    for o in opened:
        ids = set(o["ids"])
        for g in [g for g in groups if g & ids]:
            ids |= g
            groups.remove(g)
        groups.append(ids)

    def opened_entry(w):
        g = next((g for g in groups if w in g), None)
        if g is None:
            return None
        first = next(o for o in opened if set(o["ids"]) & g)
        return dict(first, ids=list(first["ids"]) + sorted(g - set(first["ids"])))

    def first_listed(ids) -> tuple[int, int]:
        """Position in the audit's display order: first listing (line, then place in the list), else
        first open."""
        ids = set(ids)
        for n, r in enumerate(log):
            if r.get("refused"):
                continue
            for k, h in enumerate(r.get("hits", [])):
                if set(h.get("ids", [])) & ids:
                    return n, k
        return next(((n, 0) for n, r in enumerate(log) if set(((r.get("opened") or {}).get("ids") or [])) & ids),
                    (len(log), 0))

    rated_ids: set[str] = set()
    rated_at: dict[tuple, int] = {}
    rated_by_id: dict[str, str] = {}
    key_by_id: dict[str, tuple[int, int]] = {}
    ratings = receipt.get("ratings")
    if not isinstance(ratings, list):
        return ["ratings must be a list"], {}
    canon = [dict(r) if isinstance(r, dict) else r for r in ratings]
    for i, r in enumerate(ratings, 1):
        where = f"ratings[{i}]"
        w = _norm_or_none(r.get("work", "")) if isinstance(r, dict) else None
        if not w:
            errs.append(f"{where}: work is not a valid identifier")
            continue
        o = opened_entry(w)
        if not o:
            errs.append(f"{where}: {w} was not opened in this audit (open, fulltext or ref)")
            continue
        if set(o["ids"]) & wh:
            errs.append(f"{where}: {w} is withheld and cannot be cited")
        canon[i - 1]["work"] = w                     # stored in canonical form, so matching sees log ids
        vn = _norm_or_none(r.get("version", "") or "")
        if vn:
            canon[i - 1]["version"] = vn
        ok_key = frozenset(o["ids"])
        if ok_key in rated_at:
            errs.append(f"{where}: {w} is already rated in ratings[{rated_at[ok_key]}] (one entry per work)")
            continue
        rated_at[ok_key] = i
        rated_ids.update(o["ids"])
        rating = r.get("rating")
        if rating not in RANK:
            errs.append(f"{where}: rating must be close, related or unrelated")
            continue
        for x in o["ids"]:
            rated_by_id[x] = rating
            key_by_id[x] = match_key(rating, r.get("slots"))
        if rating == "unrelated":
            extra = [k for k in ("quotes", "version", "work_taxon") if r.get(k)]
            if extra:
                errs.append(f"{where}: an unrelated rating takes no {', '.join(extra)} (remove them)")
            if r.get("slots"):
                try:
                    got = rate(r["slots"], r.get("basis"),
                               direction_applicable=has_direction(slots_item.get("direction_or_number")),
                               lineage_known=bool(item.get("lineage")))
                    if got != "unrelated":
                        errs.append(f"{where}: the slot table and basis give {got}, not unrelated")
                except RubricError as e:
                    errs.append(f"{where}: {e}")
            continue
        errs += check_rated_work(r, where, o["ids"], rating, item=item, st=st, log=log, quote_lookup=quote_lookup)
    for o in opened:
        if not set(o["ids"]) & rated_ids and not set(o["ids"]) & wh:
            errs.append(f"opened work {o['ids'][0]} (query q{o['qid']}) is not rated")
    # stored in display order (first listed in the audit), whatever order the agent wrote
    pos = {i: first_listed((opened_entry(c["work"]) or {"ids": [c["work"]]})["ids"])
           for i, c in enumerate(canon) if isinstance(c, dict) and isinstance(c.get("work"), str)}
    canon = [c for _, c in sorted(enumerate(canon), key=lambda t: (pos.get(t[0], (len(log) + 1, 0)), t[0]))]
    best = label_of([r.get("rating") for r in ratings if isinstance(r, dict) and r.get("rating") in RANK])
    if receipt.get("label") != best:
        errs.append(f"label must be {best} (the highest rating)")
    wcl = receipt.get("would_change_label") or []
    if not isinstance(wcl, list) or any(x not in WOULD_CHANGE for x in wcl):
        errs.append("would_change_label: use only " + ", ".join(WOULD_CHANGE))
    syn = st.get("synonyms", {})
    caps = CAPS.get(role, {})
    c = counts(log)
    capped = any(c.get(k, 0) >= v for k, v in caps.items() if v and k in ("search", "open"))
    sr = stop_rule(log, key_by_id)
    sb = receipt.get("stopped_by")
    if role == "auditor":
        if not plan_complete(item, syn, log, st):
            errs.append("the planned steps are not all done (see: plan)")
        if sb == "rule":
            if not sr["met"]:
                errs.append(f"stopped_by rule: the last 5 counted free-form searches must each fail to list a work, "
                            f"opened before the next search, that matches better than every work opened before it "
                            f"({sr['counted']} counted so far). Free-form searching is open again")
                st["free_reopened"] = True
        elif sb == "cap":
            if not capped:
                errs.append("stopped_by cap: no cap was reached")
        else:
            errs.append("stopped_by must be rule or cap")
        r7c = c.get("r7", 0) >= caps.get("r7", 0)
        for ids in r7_required(log, rated_by_id):
            for which in ("citations", "references"):
                if not r7c and not any(r.get("cmd") == which and r.get("work") in ids and not r.get("refused")
                                       and not r.get("busy") for r in log):
                    errs.append(f"R7: run {which} on {ids[0]} (one of the first five works rated related or close)")
    elif role == "adjudicator" and sb != "adjudication":
        errs.append("stopped_by must be adjudication")
    for path, v in _strings(receipt):
        bad = lint(v) + lint_would_change(v)
        if bad:
            errs.append(f"{path}: wording not allowed: {', '.join(dict.fromkeys(bad))}")
    final = dict(receipt, ratings=canon)
    final.update({
        "label_text": LABELS.get(best),
        "would_change_label_text": [WOULD_CHANGE[x].format(taxon=slots_item.get("taxon"), entity=slots_item.get("entity"),
                                                           phenomenon=slots_item.get("phenomenon")) for x in wcl if x in WOULD_CHANGE],
        "route_status": _route_status(item, log, syn, rated_by_id, st) if role == "auditor" else None,
        "stop_rule": sr if role == "auditor" else None,
        "unlisted_opens": sorted({((r.get("opened") or {}).get("ids") or [r.get("work")])[0] for r in log
                                  if r.get("unlisted") and not r.get("refused")
                                  and not (set((r.get("opened") or {}).get("ids") or []) | {r.get("work")}) & wh} - {None}),
        "effort": _effort(log), "not_searched": NOT_SEARCHED, "sentence": FIXED_SENTENCE,
        "receipt_check": "passed",
    })
    return errs, final


def check_gate(gate: dict, item: dict, source: str | None, log: list[dict], st: dict, *,
               quote_lookup=None) -> list[str]:
    """The checker's gate (protocol 4.5): verdict close needs the source opened in the checker's log
    and a slot table, basis and quotes against the written item that rate close under 6.3 and pass
    the 6.5 quote rules; verdict not_close needs a short reason."""
    if not isinstance(gate, dict):
        return ["gate.json must be a JSON object"]
    verdict = gate.get("verdict")
    if verdict not in ("close", "not_close"):
        return ["verdict must be close or not_close"]
    errs: list[str] = []
    w = _norm_or_none(gate.get("work", "") or "")
    if not w:
        return ["work must be the source's identifier"]
    if source and w != _norm_or_none(source):
        o_src = next((o for o in opened_works(log) if _norm_or_none(source) in o["ids"]), None)
        if not o_src or w not in o_src["ids"]:
            errs.append("work must be the source named in your task")
    if verdict == "not_close":
        reason = gate.get("reason")
        if not isinstance(reason, str) or not 1 <= len(reason.split()) <= 60:
            errs.append("reason: 1 to 60 words")
        elif lint(reason):
            errs.append(f"reason: wording not allowed: {', '.join(lint(reason))}")
        return errs
    o = next((o for o in opened_works(log) if w in o["ids"]), None)
    if not o:
        return errs + ["open the source first (open or fulltext)"]
    return errs + check_rated_work(gate, "gate", o["ids"], "close", item=item, st=st, log=log,
                                   quote_lookup=quote_lookup)


# ---------------------------------------------------------------- items: canonical form and checks (protocol 4)

ITEM_KEYS = ("claim", "slots", "lineage", "organisms", "methods", "key_numbers", "data_inputs", "references", "nonce")
SLOT_KEYS = ("taxon", "entity", "phenomenon", "direction_or_number", "secondary")
BANNED = re.compile(r"\b(?:entry|entries|catalog(?:ue)?s?|conjectures?|papers?|preprints?|stud(?:y|ies)|"
                    r"we|our|authors?)\b", re.I)
URL_RE = re.compile(r"https?://|www\.|doi\.org|\b10\.\d{4,9}/", re.I)
YEAR_RE = re.compile(r"(?<![\d.,A-Za-z_-])(?:19|20)\d\d(?![\d,A-Za-z_])")
_PUNCT = {"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"', "\u2013": "-", "\u2014": "-", "\u2212": "-",
          "\u00a0": " ", "\u2009": " ", "\u202f": " ", "\u2026": "..."}
_TAGS = re.compile(r"</?(?:i|b|em|strong|sup|sub|sc|u|span|italic|bold)\b[^>]*>", re.I)
_EMPH = re.compile(r"(\*\*|__|\*|_|`)(?=\S)(.+?)(?<=\S)\1(?![A-Za-z0-9])")
LIMITS = {"organisms": (1, 8), "methods": (2, 3), "key_numbers": (2, 2), "data_inputs": (0, 6), "references": (0, 15)}
KEY_NUMBERS = 2                 # every item, any kind (protocol 4.1)
METHOD_CHOICES = (2, 3)         # drawn per item with the secret seed, label counts|<build id>


def _canon_text(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFC", str(s or ""))
    for a, b in _PUNCT.items():
        s = s.replace(a, b)
    s = _TAGS.sub("", s)
    s = _EMPH.sub(lambda m: m.group(2) if not re.search(r"[A-Za-z0-9]$", s[:m.start()]) else m.group(0), s)
    return re.sub(r"\s+", " ", s).strip()


def _canon_id(s: str) -> str:
    """An identifier: NFC and trimmed, nothing removed (underscores and angle brackets are part of it)."""
    import unicodedata
    return re.sub(r"\s+", " ", unicodedata.normalize("NFC", str(s or ""))).strip()


def canonicalise(item: dict) -> dict:
    """One canonical form for every item, real or written (protocol 4.1)."""
    out: dict = {}
    claim = _canon_text(item.get("claim"))
    claim = re.sub(r"^(?:the entry proposes that|it is proposed that)\s*,?\s*", "", claim, flags=re.I)
    claim = round_numbers(claim)
    # capitalise an ordinary first word only: tRNA, mRNA, p53 and iPSC keep their case
    out["claim"] = claim[:1].upper() + claim[1:] if re.match(r"[a-z]+\b", claim) else claim
    sl = item.get("slots") or {}
    out["slots"] = {k: (_canon_text(sl.get(k)) if sl.get(k) not in (None, "") else None) for k in SLOT_KEYS[:4]}
    out["slots"]["secondary"] = []                 # no real item has secondary slots (layer 2 has none)
    out["lineage"] = item.get("lineage") or None
    out["organisms"] = [_canon_text(x) for x in item.get("organisms") or [] if _canon_text(x)]
    out["methods"] = [_canon_text(x) for x in item.get("methods") or [] if _canon_text(x)]
    out["key_numbers"] = [round_numbers(_canon_text(x)) for x in item.get("key_numbers") or [] if _canon_text(x)]
    out["data_inputs"] = [_canon_id(x) for x in item.get("data_inputs") or [] if _canon_id(x)]
    out["references"] = [{"id": _canon_id(r.get("id")), "title": _canon_text(r.get("title"))}
                         for r in item.get("references") or [] if isinstance(r, dict) and r.get("id")]
    out["nonce"] = item.get("nonce")
    return out


def _texts_of(item: dict) -> list[tuple[str, str]]:
    t = [("claim", item.get("claim") or "")]
    t += [(f"slots.{k}", v) for k, v in (item.get("slots") or {}).items() if isinstance(v, str)]
    t += [("slots.secondary", x) for x in (item.get("slots") or {}).get("secondary") or []]
    for f in ("organisms", "methods", "key_numbers"):
        t += [(f, x) for x in item.get(f) or []]
    return t


def check_item_format(item: dict, task: dict | None = None) -> list[str]:
    """Script checks on an item's form (protocol 4.1, 4.5). `task` adds the writer's targets."""
    errs: list[str] = []
    for k in ITEM_KEYS:
        if k not in item:
            errs.append(f"missing field: {k}")
    if errs:
        return errs
    claim = item.get("claim") or ""
    if len(claim.split()) > 40:
        errs.append("claim: at most 40 words")
    if not re.search(r"\b(?:may|might)\b", claim):
        errs.append('claim: phrase it as a proposal with "may" or "might"')
    sl = item.get("slots") or {}
    for k in ("taxon", "entity", "phenomenon"):
        if not sl.get(k):
            errs.append(f"slots.{k}: required")
    if "direction_or_number" not in sl:
        errs.append("slots.direction_or_number: required (null when the claim has neither)")
    for f, (lo, hi) in LIMITS.items():
        n = len(item.get(f) or [])
        if not lo <= n <= hi:
            errs.append(f"{f}: {lo} to {hi} entries (has {n})")
        if task and (task.get("targets") or {}).get(f) is not None:
            tgt = task["targets"][f]
            if f in ("methods", "key_numbers"):
                if n != tgt:            # every source meets both counts (4.1); real items always do
                    errs.append(f"{f}: exactly {tgt} (the drawn count)")
            elif n > tgt or n < min(tgt, max(lo, 1 if f == "organisms" else lo)):
                errs.append(f"{f}: target is {tgt} (at most that many; fewer only if the source has fewer)")
    for m in item.get("methods") or []:
        if len(m.split()) > 8:
            errs.append(f"methods: '{m[:40]}' is over 8 words")
    for k in item.get("key_numbers") or []:
        if len(k.split()) > 25:
            errs.append(f"key_numbers: '{k[:40]}' is over 25 words")
    for r in item.get("references") or []:
        if not isinstance(r, dict) or not r.get("id") or not r.get("title"):
            errs.append("references: each needs an id and a title")
    for where, text in _texts_of(item):
        b = sorted({m.group(0).lower() for m in BANNED.finditer(text)})
        if b:
            errs.append(f"{where}: words not allowed in an item: {', '.join(b)}")
        if URL_RE.search(text):
            errs.append(f"{where}: no links or DOIs in item text")
        if YEAR_RE.search(text):
            errs.append(f"{where}: no years or dates in item text")
        lw = lint(text)
        if lw:
            errs.append(f"{where}: wording not allowed: {', '.join(lw)}")
    if not re.fullmatch(r"[0-9a-f]{32}", str(item.get("nonce") or "")):
        errs.append("nonce: 32 hex characters (the script adds it)")
    return errs


def text_ngrams(texts: list[str], n: int = 7) -> set:
    from .layer2 import _plain_words
    grams: set = set()
    for t in texts:
        w = _plain_words(t or "")
        grams.update(tuple(w[i:i + n]) for i in range(len(w) - n + 1))
    return grams


def copied_runs(item: dict, grams: set) -> list[str]:
    """Runs of 7+ consecutive words an item shares with the given texts (protocol 4.3)."""
    from .layer2 import copied_run
    out = []
    for where, text in _texts_of(item):
        run = copied_run(text, grams)
        if run:
            out.append(f"{where}: shares 7 or more consecutive words with a text you read: '{run}'")
    return out


def check_written_item(item: dict, task: dict | None = None, source_texts: list[str] | None = None) -> list[str]:
    """Format, banned words, copy check and (for a negative) the changed slot, on the canonical form."""
    if "nonce" not in item or not item.get("nonce"):
        import secrets
        item = dict(item, nonce=secrets.token_hex(16))
    for k in ITEM_KEYS:
        item.setdefault(k, [] if k in LIMITS else None)
    c = canonicalise(item)
    errs = check_item_format(c, task)
    if source_texts:
        errs += copied_runs(c, text_ngrams(source_texts))
    if task and task.get("kind") == "negative" and task.get("change") not in ("taxon", "direction"):
        errs.append("task: negative without a slot to change")
    return errs


# ---------------------------------------------------------------- key check (protocol 12)

def key_needles(private: Path | None = None) -> list[dict]:
    """Values that must never be committed: the secret, every token, every source-work identifier in
    the private needle list, and the contact email. Each as {'kind', 'n', 'rx'}; values stay in memory."""
    from . import config, search
    private = private or search.private_dir()
    vals: list[tuple[str, str]] = []
    sec = private / "secret.txt"
    if sec.exists():
        vals.append(("secret", sec.read_text(encoding="utf-8").strip()))
    tf = private / "tokens.json"
    if tf.exists():
        vals += [("token", t) for t in json.loads(tf.read_text(encoding="utf-8"))]
    nf = private / "needles.json"
    if nf.exists():
        vals += [(d["kind"], str(d["value"])) for d in json.loads(nf.read_text(encoding="utf-8"))]
    email = config.load_env().get("CONTACT_EMAIL")
    if email:
        vals.append(("email", email))
    return compile_needles(vals)


def compile_needles(vals: list[tuple[str, str]]) -> list[dict]:
    """(kind, value) pairs as {'kind', 'n', 'rx'}; values shorter than 5 characters are skipped."""
    out, counter = [], {}
    for kind, v in vals:
        v = v.strip()
        if len(v) < 5:
            continue
        counter[kind] = counter.get(kind, 0) + 1
        if kind == "pmid" or v.isdigit():
            rx = re.compile(r"(?<![0-9A-Za-z])" + re.escape(v) + r"(?![0-9A-Za-z])")
        else:
            rx = re.compile(re.escape(v), re.I)
        out.append({"kind": kind, "n": counter[kind], "rx": rx})
    return out


def keycheck(sources, needles: list[dict]) -> tuple[list[dict], int]:
    """(hits, sources checked). A hit names the file, line, kind and index of the value, never the value."""
    from .leak import _decode, _unescape
    from urllib.parse import unquote
    hits, n = [], 0
    for name, data in sources:
        n += 1
        text = _decode(data)
        if text is None:
            hits.append({"file": name, "kind": "unreadable"})
            continue
        views = [("raw", text), ("unescaped", _unescape(text)), ("url-decoded", unquote(text))]
        for label, t in views:
            for nd in needles:
                m = nd["rx"].search(t)
                if m:
                    line = t.count("\n", 0, m.start()) + 1 if label == "raw" else None
                    hits.append({"file": name, "view": label, "line": line, "kind": nd["kind"], "index": nd["n"]})
    seen, uniq = set(), []
    for h in hits:
        k = (h["file"], h.get("kind"), h.get("index"))
        if k not in seen:
            seen.add(k)
            uniq.append(h)
    return uniq, n


def keycheck_main(argv: list[str] | None = None) -> int:
    from . import config, leak
    history = "--history" in (argv or [])
    try:
        needles = key_needles()
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"ok": False, "error": f"cannot read the private key material: {type(e).__name__}"}))
        return 2
    hits, n = keycheck(leak.sources(config.ROOT, history=history), needles)
    kinds: dict[str, int] = {}
    for nd in needles:
        kinds[nd["kind"]] = kinds.get(nd["kind"], 0) + 1
    print(json.dumps({"ok": not hits, "sources_checked": n, "history": history, "values_by_kind": kinds,
                      "hits": hits[:200], "hit_count": len(hits)}))
    return 0 if not hits else 1
