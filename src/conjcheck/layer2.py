"""Layer 2: agent extractions of the claim, organisms, methods and key numbers, checked by script.

Agents (prompts/layer2-extract.md) read one entry's raw JSON and write data/layer2/extract/NNNN.json.
Every extracted item rests on a verbatim quote from the entry. This module checks, deterministically:

  - the file has the expected shape (a small hand-written validator; the project is stdlib-only);
  - each quote is found, exactly once and on word boundaries, in the block it names (the shared
    normaliser, textnorm), and has at least 8 words (a quote of the whole title may be shorter);
  - every number in our own wording ("ours") and every listed value occurs among the numbers of the
    entry text the quote matched (not the agent's copy of it, which could carry an invented marker);
  - each organism name (or its abbreviated form "E. coli") occurs in its quote, and the claim's
    taxon occurs in its quote; the entity shares at least one word with its quote;
  - no free-text field we publish (claim, entity, phenomenon, direction, method and organism names,
    key-number sentences) shares 7 or more consecutive words with the entry, and each stays within
    the prompt's word limit; each value is a number or range with no words but "fold".

Semantic checks (is the organism really focal, is this the headline number) are a second agent's job
(prompts/layer2-verify.md), whose verdicts go to data/layer2/verify/NNNN.json.

data/layer2/ holds quotes (catalog text) and is gitignored. derived_view() is the committable part:
our wording, roles, kinds, values, and the raw offsets of each quote, with no quote text.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import config, textnorm

L2 = config.DATA / "layer2"
EXTRACT = L2 / "extract"
CHECK = L2 / "check"
VERIFY = L2 / "verify"
MIN_WORDS = 8

ROLES = ("focal", "comparison", "control", "background", "data_source")
METHOD_KINDS = ("sequencing_reanalysis", "comparative_genomics", "phylogenetics", "proteomics",
                "structure_prediction", "structure_comparison", "statistics", "transcriptomics",
                "metagenomics", "literature", "wet_lab", "other")
NUMBER_ROLES = ("headline", "supporting", "control", "sample_size")

# ---------- JSON Schema (for the workflow's structured output) ----------

_Q = {"type": "object", "properties": {"block": {"type": "integer", "minimum": -1},
                                       "text": {"type": "string", "minLength": 10}},
      "required": ["block", "text"], "additionalProperties": False}
_SLOT = lambda key: {"type": "object", "properties": {key: {"type": "string", "minLength": 1}, "quote": _Q},  # noqa: E731
                     "required": [key, "quote"], "additionalProperties": False}
CLAIM_SCHEMA = {
    "type": "object",
    "properties": {
        "ours": {"type": "string", "minLength": 10},
        "taxon": _SLOT("name"),
        "entity": _SLOT("text"),
        "phenomenon": _SLOT("text"),
        "direction_or_number": {"anyOf": [_SLOT("text"), {"type": "null"}]},
    },
    "required": ["ours", "taxon", "entity", "phenomenon", "direction_or_number"],
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "number": {"type": "integer"},
        "version": {"type": "integer"},
        "snapshot": {"type": "string"},
        "biosafety_concern": {"type": "boolean"},
        "claim": {"anyOf": [CLAIM_SCHEMA, {"type": "null"}]},
        "organisms": {"type": "array", "items": {
            "type": "object", "properties": {"name": {"type": "string"}, "role": {"enum": list(ROLES)}, "quote": _Q},
            "required": ["name", "role", "quote"], "additionalProperties": False}},
        "methods": {"type": "array", "items": {
            "type": "object", "properties": {"name": {"type": "string"}, "kind": {"enum": list(METHOD_KINDS)},
                                             "quote": _Q},
            "required": ["name", "kind", "quote"], "additionalProperties": False}},
        "key_numbers": {"type": "array", "items": {
            "type": "object", "properties": {"ours": {"type": "string"}, "values": {"type": "array", "items": {"type": "string"}},
                                             "role": {"enum": list(NUMBER_ROLES)}, "quote": _Q},
            "required": ["ours", "values", "role", "quote"], "additionalProperties": False}},
        "uncertain": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["number", "version", "snapshot", "biosafety_concern", "claim", "organisms", "methods",
                 "key_numbers", "uncertain"],
    "additionalProperties": False,
}


def _validate(obj, schema, path="$") -> list[str]:
    """Just enough JSON Schema for SCHEMA: type, properties, required, additionalProperties, items,
    enum, anyOf, minLength, minimum."""
    errs: list[str] = []
    if "anyOf" in schema:
        if not any(not _validate(obj, s, path) for s in schema["anyOf"]):
            errs.append(f"{path}: matches no allowed form")
        return errs
    if "enum" in schema:
        if obj not in schema["enum"]:
            errs.append(f"{path}: {obj!r} not in {schema['enum']}")
        return errs
    t = schema.get("type")
    py = {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool, "null": type(None)}[t]
    if not isinstance(obj, py) or (t == "integer" and isinstance(obj, bool)):
        return [f"{path}: expected {t}"]
    if t == "string" and len(obj) < schema.get("minLength", 0):
        errs.append(f"{path}: shorter than {schema['minLength']}")
    if t == "integer" and "minimum" in schema and obj < schema["minimum"]:
        errs.append(f"{path}: below {schema['minimum']}")
    if t == "object":
        props = schema.get("properties", {})
        for k in schema.get("required", []):
            if k not in obj:
                errs.append(f"{path}.{k}: missing")
        for k, v in obj.items():
            if k in props:
                errs.extend(_validate(v, props[k], f"{path}.{k}"))
            elif schema.get("additionalProperties") is False:
                errs.append(f"{path}.{k}: unexpected key")
    if t == "array":
        for i, v in enumerate(obj):
            errs.extend(_validate(v, schema["items"], f"{path}[{i}]"))
    return errs


# ---------- deterministic checks ----------

WORD_LIMITS = {"claim.ours": 40, "phenomenon": 12, "entity": 8, "direction": 15, "method": 8,
               "key_number": 25, "name": 10}
VERDICTS = ("supported", "unsupported", "wrong_role", "not_own_words")
_VALUE_REST = re.compile(r"^[\s%\u2030\u2013\u2014\u2212\-:/\u00d7x~<>\u2264\u2265\u00b1^()+=]*(?:-?fold)?[\s%]*$")


def _haystacks(raw: dict) -> list[tuple[int, str, str]]:
    """(block, field, text): the title is block -1; each block offers its markdown and its heading."""
    out = [(-1, "title", raw.get("title") or "")]
    for i, b in enumerate(raw.get("blocks", [])):
        out.append((i, "markdown", b.get("markdown") or ""))
        if b.get("heading"):
            out.append((i, "heading", b["heading"]))
    return out


def _field_text(raw: dict, block: int, field: str) -> str:
    if block == -1:
        return raw.get("title") or ""
    return raw["blocks"][block].get(field) or ""


def matched_text(raw: dict, qr: dict) -> str:
    """The entry's own text at a found quote's offsets, normalised (markers and tags removed)."""
    if qr.get("start") is None or qr.get("field") is None:
        return ""
    return textnorm.canon(_field_text(raw, qr["block"], qr["field"])[qr["start"]:qr["end"]])


def check_quote(raw: dict, q: dict) -> dict:
    """Offsets are into the named field (markdown, heading or title) of the block where the quote is."""
    hays = _haystacks(raw)
    block = q["block"]
    nwords = len(textnorm.canon(q["text"]).split())
    res = {"block": block, "field": None, "words": nwords, "status": "absent", "start": None, "end": None,
           "folded": False, "block_corrected": False}

    def search(cands):
        found = [(bi, f, textnorm.locate(q["text"], h)) for bi, f, h in cands]
        return [(bi, f, r) for bi, f, r in found if r[0] != "absent"]

    found = search([h for h in hays if h[0] == block])
    corrected = False
    if not found:
        found = search(hays)
        corrected = bool(found)
    if len(found) == 1:
        bi, f, (st, a, b, folded) = found[0]
        res.update(block=bi, field=f, status=st, start=a, end=b, folded=folded, block_corrected=corrected)
    elif len(found) > 1:
        res["status"] = "ambiguous"
    whole_title = res["block"] == -1 and textnorm.canon(q["text"], True) == textnorm.canon(raw.get("title") or "", True)
    res["ok"] = res["status"] == "unique" and (nwords >= MIN_WORDS or whole_title)
    if res["status"] == "unique" and not res["ok"]:
        res["status"] = f"too_short ({nwords} words; need {MIN_WORDS})"
    return res


def _canon_low(s: str) -> str:
    return textnorm.canon(s, fold=True).lower()


def name_in(name: str, text: str) -> bool:
    """The name, or its abbreviated binomial ("E. coli", "Ca. P. ubique"), occurs in text as whole words."""
    c = _canon_low(text)
    n = _canon_low(name).strip()
    if not n:
        return False
    forms = {n}
    parts = n.split()
    prefix = []
    if parts and parts[0] in ("candidatus", "ca."):
        prefix, parts = [parts[0]], parts[1:]
        forms.update(" ".join(p + parts) for p in (["candidatus"], ["ca."], []))
    if len(parts) >= 2 and len(parts[0]) > 2:
        short = parts[0][0] + ". " + " ".join(parts[1:])
        forms.update({short, "ca. " + short, "candidatus " + short} if prefix else {short})
    return any(re.search(r"(?<![a-z0-9])" + re.escape(f) + r"(?![a-z0-9])", c) for f in forms)


OWN_WORDS_MAX = 6   # our wording may share at most 6 consecutive words with the entry


_LINK_TARGET = re.compile(r"\]\([^)\s]*\)")
_TOKEN = re.compile(r"[a-z0-9]+(?:[.,'][a-z0-9]+)*")


def _plain_words(text: str) -> list[str]:
    """Words for the copied-wording check, tokenised the same way on both sides whatever the
    formatting: link targets, emphasis, code marks, dashes and slashes never join or split words."""
    t = textnorm.canon(_LINK_TARGET.sub("]", text), fold=True).lower()
    return _TOKEN.findall(re.sub(r"[_`*/\\|\-]", " ", t))


def entry_ngrams(raw: dict, n: int = OWN_WORDS_MAX + 1) -> set[tuple[str, ...]]:
    grams: set[tuple[str, ...]] = set()
    texts = [t for _, _, t in _haystacks(raw)] + ([str(raw["change_note"])] if raw.get("change_note") else [])
    for text in texts:
        w = _plain_words(text)
        grams.update(tuple(w[i:i + n]) for i in range(len(w) - n + 1))
    return grams


def copied_run(ours: str, grams: set, n: int = OWN_WORDS_MAX + 1) -> str | None:
    """The first run of n consecutive words of `ours` that also occurs in the entry, else None."""
    w = _plain_words(ours)
    for i in range(len(w) - n + 1):
        if tuple(w[i:i + n]) in grams:
            return " ".join(w[i:i + n])
    return None


def numbers_missing(ours: str, quote_text: str) -> list[str]:
    """Numbers in our text that the quote does not contain. The quote's numbers are read as written
    (245,248 is one number there); ours may write a list in comma form if each part is in the quote."""
    have = set(textnorm.numbers(quote_text))
    return [j for j, parts in textnorm.number_tokens(ours)
            if j not in have and not (parts and all(x in have for x in parts))]


def value_problems(v: str, quote_text: str) -> list[str]:
    """A value is a number or a range or ratio of numbers ("18-72%", "482:3", "2.5-fold"), all in the quote."""
    toks = textnorm.number_tokens(v)
    if not toks or len(toks) > 3:
        return [f"value {v!r} is not a number or range"]
    rest = textnorm.NUM_RE.sub(" ", textnorm.prepare_numbers(v))
    if not _VALUE_REST.match(rest):
        return [f"value {v!r} carries words"]
    return [f"value {v} not in quote" for _ in numbers_missing(v, quote_text)[:1]]


def _too_long(text: str, kind: str) -> list[str]:
    n = len(text.split())
    return [f"{kind} has {n} words; limit {WORD_LIMITS[kind]}"] if n > WORD_LIMITS[kind] else []


def check_record(rec: dict, raw: dict) -> dict:
    """Return {"schema_errors": [...], "items": [{path, ok, problems, quote}], "ok": bool}."""
    if not isinstance(rec, dict):
        return {"number": None, "schema_errors": ["$: expected object"], "items": [], "ok": False, "failed": []}
    out = {"number": rec.get("number"), "schema_errors": _validate(rec, SCHEMA), "items": []}
    if out["schema_errors"]:
        out["ok"] = False
        out["failed"] = []
        return out
    if rec["number"] != int(raw["number"]) or rec["version"] != raw["version"]:
        out["schema_errors"].append("number/version do not match the snapshot")
        out["ok"] = False
        out["failed"] = []
        return out

    grams = entry_ngrams(raw)

    def copied(text):
        run = copied_run(text, grams)
        return [f"copies {OWN_WORDS_MAX + 1}+ consecutive words from the entry: '{run}'"] if run else []

    def located(q):
        qr = check_quote(raw, q)
        return qr, (matched_text(raw, qr) if qr["ok"] else "")

    def item(path, qr, problems):
        if not qr["ok"]:
            problems = [f"quote {qr['status']}"] + problems
        out["items"].append({"path": path, "ok": not problems, "problems": problems, "quote": qr})

    c = rec["claim"]
    if c is not None:
        slots = {k: located(c[k]["quote"]) for k in ("taxon", "entity", "phenomenon", "direction_or_number") if c.get(k)}
        slot_text = " ".join(t for _, t in slots.values())
        probs = [f"number {m} not in any claim-slot quote" for m in numbers_missing(c["ours"], slot_text)]
        probs += copied(c["ours"]) + _too_long(c["ours"], "claim.ours")
        out["items"].append({"path": "claim.ours", "ok": not probs, "problems": probs, "quote": None})
        qr, t = slots["taxon"]
        item("claim.taxon", qr, ([] if name_in(c["taxon"]["name"], t or c["taxon"]["quote"]["text"])
                                 else ["taxon name not in its quote"]) + _too_long(c["taxon"]["name"], "name"))
        qr, t = slots["entity"]
        words = re.findall(r"[A-Za-z0-9]{3,}", c["entity"]["text"])
        low = _canon_low(t or c["entity"]["quote"]["text"])
        ent_ok = any(w.lower() in low for w in words) if words else True
        item("claim.entity", qr, ([] if ent_ok else ["entity shares no word with its quote"])
             + copied(c["entity"]["text"]) + _too_long(c["entity"]["text"], "entity"))
        qr, _ = slots["phenomenon"]
        item("claim.phenomenon", qr, copied(c["phenomenon"]["text"]) + _too_long(c["phenomenon"]["text"], "phenomenon"))
        if c["direction_or_number"]:
            d = c["direction_or_number"]
            qr, t = slots["direction_or_number"]
            item("claim.direction_or_number", qr, [f"number {m} not in quote" for m in numbers_missing(d["text"], t)]
                 + copied(d["text"]) + _too_long(d["text"], "direction"))
    for i, o in enumerate(rec["organisms"]):
        qr, t = located(o["quote"])
        item(f"organisms[{i}]", qr, ([] if name_in(o["name"], t or o["quote"]["text"]) else ["name not in quote"])
             + _too_long(o["name"], "name"))
    for i, m in enumerate(rec["methods"]):
        qr, _ = located(m["quote"])
        item(f"methods[{i}]", qr, copied(m["name"]) + _too_long(m["name"], "method"))
    for i, k in enumerate(rec["key_numbers"]):
        qr, t = located(k["quote"])
        probs = [f"number {x} not in quote" for x in numbers_missing(k["ours"], t)]
        probs += copied(k["ours"]) + _too_long(k["ours"], "key_number")
        for v in k["values"]:
            probs += value_problems(v, t)
        if not k["values"]:
            probs.append("no values")
        item(f"key_numbers[{i}]", qr, probs)
    if rec["biosafety_concern"]:
        out["biosafety_concern"] = True
    out["ok"] = all(x["ok"] for x in out["items"]) and not out["schema_errors"]
    out["failed"] = [x["path"] for x in out["items"] if not x["ok"]]
    return out


# ---------- files and CLI ----------

def _raw_for(rec_or_n) -> tuple[dict, Path]:
    from . import pipeline
    n = rec_or_n if isinstance(rec_or_n, int) else rec_or_n["number"]
    raw, _, p = pipeline.load_raw(n)
    return raw, p


def check_file(n: int, write: bool = True) -> dict:
    p = EXTRACT / f"{n:04d}.json"
    if not p.exists():
        return {"number": n, "ok": False, "schema_errors": [f"missing {p.name}"], "items": []}
    try:
        rec = json.loads(p.read_text(encoding="utf-8-sig"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return {"number": n, "ok": False, "schema_errors": [f"not JSON: {e}"], "items": []}
    raw, snap = _raw_for(n)
    res = check_record(rec, raw)
    res["snapshot"] = snap.name
    if rec.get("snapshot") and rec["snapshot"] != snap.name:
        res["schema_errors"].append(f"extraction read {rec['snapshot']}, latest is {snap.name}")
        res["ok"] = False
    if write:
        CHECK.mkdir(parents=True, exist_ok=True)
        (CHECK / f"{n:04d}.json").write_text(json.dumps(res, ensure_ascii=True, indent=1) + "\n",
                                            encoding="utf-8", newline="\n")
    return res


def brief(res: dict) -> dict:
    """What an agent needs to fix its file: failing paths and reasons, no quote text."""
    return {"number": res["number"], "ok": res["ok"], "schema_errors": res["schema_errors"][:20],
            "failed": [{"path": x["path"], "problems": x["problems"],
                        "found_in_block": x["quote"]["block"] if x["quote"] else None}
                       for x in res["items"] if not x["ok"]],
            "items_checked": len(res["items"])}


def item_paths(rec: dict) -> list[str]:
    paths = []
    if rec.get("claim"):
        paths.append("claim.ours")
        paths += [f"claim.{k}" for k in ("taxon", "entity", "phenomenon", "direction_or_number") if rec["claim"].get(k)]
    for key in ("organisms", "methods", "key_numbers"):
        paths += [f"{key}[{i}]" for i in range(len(rec.get(key) or []))]
    return paths


def verdicts_bound(rec: dict, verdicts: dict | None, extract_mtime: float | None = None,
                   verify_mtime: float | None = None) -> bool:
    """Verdicts belong to this extraction: they cover exactly its item paths and were written after
    it (a repair that changes the extraction makes the old verdicts stale until re-verification)."""
    if not isinstance(verdicts, dict) or not isinstance(verdicts.get("items"), list):
        return False
    paths = [x.get("path") for x in verdicts["items"] if isinstance(x, dict)]
    if sorted(paths) != sorted(item_paths(rec)):
        return False
    if extract_mtime is not None and verify_mtime is not None and verify_mtime < extract_mtime:
        return False
    return True


def derived_view(rec: dict, chk: dict, verdicts: dict | None, bound: bool = True) -> dict:
    """Committable: our wording, roles, kinds, values, quote offsets and verdicts; never quote text.

    Wording is published only for items that pass the script check (which includes the copied-words
    check); a failing item shows its path and status but no text. Verdicts are published only when
    bound to this extraction, as one of the allowed labels; the verifier's free-text notes are not."""
    qpos = {x["path"]: x["quote"] for x in chk["items"] if x["quote"]}
    passed = {x["path"]: x["ok"] for x in chk["items"]}

    def where(path):
        q = qpos.get(path)
        return ({"block": q["block"], "field": q["field"], "start": q["start"], "end": q["end"]}
                if q and q["ok"] else None)

    v = {}
    if bound and verdicts:
        for x in verdicts.get("items", []):
            if isinstance(x, dict) and isinstance(x.get("path"), str):
                v[x["path"]] = x.get("verdict") if x.get("verdict") in VERDICTS else "invalid"

    def status(path):
        return {"script_check": "pass" if passed.get(path) else "fail",
                "agent_verdict": v.get(path, "not_verified")}

    def text(path, value):
        return value if passed.get(path) else None

    c = rec["claim"]
    claim = None
    if c:
        claim = {"ours": text("claim.ours", c["ours"]), **status("claim.ours"),
                 "slots": {k: ({"value": text(f"claim.{k}", c[k].get("name") or c[k].get("text")),
                                "quote_at": where(f"claim.{k}"), **status(f"claim.{k}")} if c.get(k) else None)
                           for k in ("taxon", "entity", "phenomenon", "direction_or_number")}}
    ent = (verdicts or {}).get("entry") if bound else None
    entry_verdict = None
    if isinstance(ent, dict):
        cf = ent.get("claim_faithful")
        entry_verdict = {"claim_faithful": cf if isinstance(cf, bool) else None,
                         "missing_count": len(ent["missing"]) if isinstance(ent.get("missing"), list) else None}
    return {
        "number": rec["number"], "version": rec["version"], "snapshot": rec["snapshot"],
        "biosafety_concern": rec["biosafety_concern"],
        "verdicts_bound": bool(bound and verdicts),
        "claim": claim,
        "organisms": [{"name": text(f"organisms[{i}]", o["name"]), "role": o["role"],
                       "quote_at": where(f"organisms[{i}]"), **status(f"organisms[{i}]")}
                      for i, o in enumerate(rec["organisms"])],
        "methods": [{"name": text(f"methods[{i}]", m["name"]), "kind": m["kind"], "quote_at": where(f"methods[{i}]"),
                     **status(f"methods[{i}]")} for i, m in enumerate(rec["methods"])],
        "key_numbers": [{"ours": text(f"key_numbers[{i}]", k["ours"]),
                         "values": k["values"] if passed.get(f"key_numbers[{i}]") else None, "role": k["role"],
                         "quote_at": where(f"key_numbers[{i}]"), **status(f"key_numbers[{i}]")}
                        for i, k in enumerate(rec["key_numbers"])],
        "uncertain_count": len(rec["uncertain"]),
        "entry_verdict": entry_verdict,
    }


def main_check(numbers: list[int]) -> int:
    bad = 0
    for n in numbers:
        res = check_file(n)
        print(json.dumps(brief(res), ensure_ascii=False))
        bad += not res["ok"]
    return 1 if bad else 0
