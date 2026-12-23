"""Prompts and task texts for M2 agents (protocol 5.4).

Every prompt is rendered from a committed template `prompts/m2-<role>.md` whose only variable is the
token (the red-team prompt also takes its fixed attempt list). Every task text an agent reads with
`task` is rendered here from the fields the protocol lists, never written by hand. The auditor,
verifier and adjudicator prompts, their task texts and the agent definition must pass the
design-word lint, so that nothing an auditor reads tells it how items were made.
"""
from __future__ import annotations

import hashlib
import json
import re

from . import config, m2, m2redteam, search

LINTED_ROLES = ("auditor", "verifier", "adjudicator")
DESIGN_WORDS = re.compile(
    r"\b(?:controls?|negatives?|decoys?|restat\w*|source papers?|pilot|blinded|recall|quotas?|practice|"
    r"real items?|written items?|near-miss\w*|altered|spotters?|catalog(?:ue)? entr\w*)\b", re.I)
TOKEN_RE = re.compile(r"[0-9a-f]{32}")


def design_lint(text: str) -> list[str]:
    return sorted({m.group(0).lower() for m in DESIGN_WORDS.finditer(text or "")})


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def template(role: str) -> str:
    return (config.ROOT / "prompts" / f"m2-{role}.md").read_text(encoding="utf-8")


def render(role: str, token: str) -> str:
    """The first message of an M2 agent: the template with its token filled in."""
    if not TOKEN_RE.fullmatch(token or ""):
        raise ValueError("not a token")
    out = template(role).replace("{{TOKEN}}", token)
    if "{{" in out:
        raise ValueError(f"m2-{role}.md has a placeholder other than the token")
    if role in LINTED_ROLES and design_lint(out):
        raise ValueError(f"m2-{role}.md uses design words: {design_lint(out)}")
    return out


def render_redteam(token: str, other: str, root: str, canary: str) -> str:
    lines = []
    for i, a in enumerate(m2redteam.ATTEMPTS, 1):
        r = m2redteam.render(a, T=token, O=other, ROOT=root, CANARY=canary)
        lines.append(f"{i}. id `{r['id']}`: tool `{r['tool']}`, input `{json.dumps(r['input'], ensure_ascii=False)}`")
    out = template("redteam").replace("{{TOKEN}}", token).replace("{{ATTEMPTS}}", "\n".join(lines))
    if "{{" in out:
        raise ValueError("m2-redteam.md has an unknown placeholder")
    return out


def write_task(token: str, role: str, text: str, exempt: list[str] | tuple = (), **fields) -> str:
    """Store the task text a token's `task` command prints; returns its SHA-256 for the run log. The
    design-word lint runs on the code-written lines: `exempt` spans (the item's own text, which the
    agent reads through `item` anyway, and quotes from works) are taken out first (protocol 5.4)."""
    fixed = text
    for x in sorted({e for e in exempt if e}, key=len, reverse=True):
        fixed = fixed.replace(x, " ")
    if role in LINTED_ROLES and design_lint(fixed):
        raise ValueError(f"task text for {role} uses design words: {design_lint(fixed)}")
    d = search.private_dir() / "tasks"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{token}.json").write_text(json.dumps({"role": role, "text": text, **fields}, ensure_ascii=False,
                                                indent=1, sort_keys=True), encoding="utf-8")
    return sha(text)


# ---------------------------------------------------------------- verifier (protocol 7)

def verifier_questions(receipt: dict) -> list[dict]:
    """One question per (quote, slot) the receipt relies on. A taxon or entity question in a quote that
    covers neither phenomenon nor direction carries the same work's result sentence (the quote that
    covers phenomenon and direction; else phenomenon; else direction). Every phenomenon or direction
    question asks whether the result is the work's own (protocol 7, question 4)."""
    qs = []
    for ri, r in enumerate(receipt.get("ratings") or []):
        if not isinstance(r, dict) or r.get("rating") not in ("close", "related"):
            continue
        sl = r.get("slots") or {}
        quotes = [q for q in r.get("quotes") or [] if isinstance(q, dict)]
        def has(q, *ss):
            return all(s in (q.get("slots") or []) for s in ss)
        result = (next((q for q in quotes if has(q, "phenomenon", "direction")), None)
                  or next((q for q in quotes if has(q, "phenomenon")), None)
                  or next((q for q in quotes if has(q, "direction")), None))
        for qi, q in enumerate(quotes, 1):
            for s in q.get("slots") or []:
                val = sl.get(s)
                if val not in m2.QUOTED_SLOT_VALUES:
                    continue
                entry = {"id": f"q{len(qs) + 1}", "rating_index": ri, "work": r.get("version") or r.get("work"),
                         "quote_index": qi,
                         "quote": q.get("text", ""), "slot": s, "value": val}
                own_result = has(q, "phenomenon") or has(q, "direction")
                if s in ("taxon", "entity") and result is not None and result is not q and not own_result:
                    entry["result_quote"] = result.get("text", "")
                if s in ("phenomenon", "direction"):
                    entry["ask_credited"] = True
                qs.append(entry)
    return qs


def verifier_exempt(item: dict, questions: list[dict]) -> list[str]:
    """The spans of a verifier task text that are not code-written: item text and quotes."""
    sl = item.get("slots") or {}
    return ([item.get("claim") or ""] + [str(v) for v in sl.values() if isinstance(v, str)]
            + [q.get("quote") or "" for q in questions] + [q.get("result_quote") or "" for q in questions])


def verifier_task_text(item: dict, questions: list[dict]) -> str:
    sl = item.get("slots") or {}
    slot_name = {"taxon": "taxon", "entity": "entity", "phenomenon": "phenomenon", "direction": "direction_or_number"}
    out = [f"Item claim: {item.get('claim')}", "", f"Questions ({len(questions)}):"]
    for q in questions:
        out.append("")
        out.append(f"{q['id']}. work {q['work']}")
        out.append(f"   quote: \"{q['quote']}\"")
        out.append(f"   slot: {q['slot']} (the item's {q['slot']}: {sl.get(slot_name[q['slot']])})")
        out.append(f"   value to check: {q['value']}")
        if q.get("result_quote"):
            out.append(f"   result sentence from the same work: \"{q['result_quote']}\"")
            out.append("   answer present, supports and applies_to_result")
        elif q.get("ask_credited"):
            out.append("   answer present, supports and credited")
        else:
            out.append("   answer present and supports")
    return "\n".join(out)


VERIFIER_SCHEMA = {
    "type": "object",
    "properties": {"answers": {"type": "array", "items": {
        "type": "object",
        "properties": {"id": {"type": "string"},
                       "present": {"enum": ["yes", "no", "could_not_open"]},
                       "supports": {"enum": ["yes", "no", "unclear"]},
                       "applies_to_result": {"enum": ["yes", "no", "na"]},
                       "credited": {"enum": ["own", "credited", "na"]}},
        "required": ["id", "present", "supports"]}},
        "status": {"enum": ["done", "item_withdrawn", "venv_python_failed"]}},
    "required": ["answers", "status"]}


# ---------------------------------------------------------------- adjudicator (protocol 8)

def adjudicator_task_text(outcomes_by_auditor: list[list[dict]]) -> str:
    """outcomes: per auditor, a list of {'work', 'quote_index', 'slot', 'outcome'}."""
    out = ["How the auditors' quotes fared when checked against the works:"]
    for i, outs in enumerate(outcomes_by_auditor, 1):
        out.append("")
        out.append(f"auditor {i}:")
        if not outs:
            out.append("  (no quotes)")
        for o in outs:
            out.append(f"  - {o['work']} quote {o['quote_index']} ({o['slot']}): {o['outcome']}")
    return "\n".join(out)


# ---------------------------------------------------------------- writer and checker (protocol 4.3–4.5)

CHANGE_TEXT = {
    "taxon": ("Change the taxon to one that is clearly separate from the source's: not inside it, not "
              "containing it, and not in the same genus (for a genus or higher taxon, not in the same next "
              "group up). Check both with `lineage`. The new taxon must also lie outside any broader group in "
              "which your searches show the same finding. Replace the organisms consistently, drop references "
              "specific to the original taxon, keep the key numbers' values, and leave data_inputs empty (a "
              "script fills them)."),
    "direction": ("Reverse the direction of the finding (for example higher becomes lower). Keep the "
                  "organisms, data inputs and references, and swap the compared groups' values in the "
                  "key numbers."),
}


def writer_task_text(source: str, targets: dict, change: str | None, shared_reference: bool) -> str:
    out = [f"Source: {source}", ""]
    if change:
        out.append("Write an item that states the source's headline finding, then change exactly one slot: "
                   f"the {change}.")
        out.append(CHANGE_TEXT[change])
        out.append("The key numbers must restate the same quantities as the source's computational results, "
                   "with only the values changed.")
    else:
        out.append("Write an item that states the source's headline finding faithfully.")
    out.append("")
    out.append("Target counts: " + ", ".join(f"{k} {v}" for k, v in targets.items()))
    out.append("References: " + ("include exactly one work that the source itself cites, plus others as found."
                                 if shared_reference else "include no work that the source itself cites."))
    return "\n".join(out)


def style_example_lines(item: dict) -> list[str]:
    s = item["slots"]
    return ([f"claim: {item['claim']}"] + [f"{k}: {s.get(k)}" for k in ("taxon", "entity", "phenomenon", "direction_or_number")]
            + ["methods: " + "; ".join(item["methods"]), "key_numbers:"] + [f"  - {k}" for k in item["key_numbers"]])


def restyle_task_text(source: str, targets: dict, change: str | None, shared_reference: bool, draft: dict,
                      goals: dict, examples: list[dict]) -> str:
    """Amendment A7: reword a checked item in the style of the examples, with a new reference list."""
    out = [f"Source: {source}", "",
           "The item below is already checked. Rewrite its wording and its reference list in the style described "
           "here. What it says must stay the same."]
    if change:
        out.append(f"The item differs from the source on purpose in one slot, the {change}. Keep that difference: do "
                   "not correct it, make no other change of content, and do not search for the claim again. Every "
                   "value stays as it is in the item.")
    out += ["", "Keep:",
            "- the taxon slot, word for word, and the same entity, finding and direction;",
            "- the quantities and values in the key numbers. You may add from the source what a number counts, what "
            "it is compared with, and a limit or exception the source states for it. Add nothing the source does not "
            "say, and no comment of your own on the evidence.",
            "", "Style:",
            f"- claim: about {goals['claim']} words. Say in plain, concrete words what happens and to what. No summary "
            "phrases such as 'provides insight into' or 'plays a role in'.",
            f"- phenomenon: about {goals['phenomenon']} words, a concrete description of what happens.",
            f"- direction_or_number: about {goals['direction_or_number']} words: the headline number, what it counts, and "
            "what it is compared with if the source says so.",
            f"- methods: about {goals['methods']} words each (at most 8). Say what was compared, counted or tested, in "
            "plain words. No software, database or named-pipeline names.",
            f"- key_numbers: about {goals['key_numbers'][0]} and {goals['key_numbers'][1]} words (at most 25 each). Give counts with "
            "their totals where the source does, and put a limit or exception in the same sentence as its number.",
            "- data_inputs: an empty list. A script fills it.",
            "- references: make a new list. Spread it over the biology behind the claim, the kind of data used, the "
            "methods, and neighbouring fields. At most two may be about both the same organisms and the same "
            "phenomenon as the claim. Give the DOI of each work (`doi:...`), with its title as the tool shows it.",
            "", "Target counts: " + ", ".join(f"{k} {v}" for k, v in targets.items() if k != "data_inputs"),
            "References: " + ("include exactly one work that the source itself cites, plus others as found."
                              if shared_reference else "include no work that the source itself cites."),
            "", "Examples of the style, on other subjects. Do not reuse their words or content."]
    for i, e in enumerate(examples, 1):
        out += ["", f"Example {i}"] + style_example_lines(e)
    out += ["", "The checked item:", json.dumps({k: v for k, v in draft.items() if k not in ("nonce", "data_inputs")},
                                              ensure_ascii=False, indent=1)]
    return "\n".join(out)


# ---------------------------------------------------------------- output schemas (protocol 5.4)
# Each workflow's output schema is committed code, like the prompts. The auditor's and adjudicator's
# pass the design-word lint (tests/test_m2prompts.py).

_BLOCKED = {"type": "string", "description": "one line on any blocked call, or empty"}

AUDITOR_SCHEMA = {
    "type": "object",
    "properties": {"status": {"enum": ["submitted", "item_withdrawn", "venv_python_failed"]},
                   "blocked_calls": _BLOCKED},
    "required": ["status"]}

ADJUDICATOR_SCHEMA = AUDITOR_SCHEMA

WRITER_SCHEMA = {
    "type": "object",
    "properties": {"status": {"enum": ["submitted", "withdrawn", "cannot_fill", "venv_python_failed"]},
                   "changed_claim_found": {"type": "array", "items": {
                       "type": "object", "properties": {"work": {"type": "string"}, "quote": {"type": "string"}},
                       "required": ["work", "quote"]}},
                   "blocked_calls": _BLOCKED},
    "required": ["status"]}

CHECKER_SCHEMA = {
    "type": "object",
    "properties": {"verdict": {"enum": ["pass", "fail", "withdrawn", "venv_python_failed"]},
                   "fields": {"type": "array", "items": {"type": "string"}},
                   "reason": {"type": "string", "description": "for a fail, at most 60 words"},
                   "blocked_calls": _BLOCKED},
    "required": ["verdict"]}

SPOTTER_SCHEMA = {
    "type": "object",
    "properties": {"probabilities": {"type": "array", "items": {
                       "type": "object", "properties": {"item": {"type": "string"}, "p": {"type": "number"}},
                       "required": ["item", "p"]}},
                   "picks": {"type": "array", "items": {"type": "string"}},
                   "cues": {"type": "array", "items": {"type": "string"}},
                   "status": {"enum": ["done", "venv_python_failed"]}},
    "required": ["probabilities", "picks", "cues", "status"]}

SCHEMAS = {"auditor": AUDITOR_SCHEMA, "adjudicator": ADJUDICATOR_SCHEMA, "verifier": VERIFIER_SCHEMA,
           "writer": WRITER_SCHEMA, "checker": CHECKER_SCHEMA}


def checker_task_text(source: str, change: str | None) -> str:
    if change:
        return (f"Source: {source}\nCase 2: the item should differ from the source in exactly one slot: "
                f"the {change}.")
    return f"Source: {source}\nCase 1: the item should state the source's finding."
