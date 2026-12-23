"""Token mode of the M2 search tool: everything an M2 agent can do (protocol sections 2, 5.2, 6, 7, 8).

An M2 agent can run only `.venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token T <command>`
(the guard in m2guard.py enforces this). The token maps, through `tokens.json` in the private folder,
to a role, an audit id and an item. This module then:
  - allows only the role's commands, and refuses everything once the item is withdrawn;
  - keeps the query log, tool state, caches and fetch log where the agent cannot read them (audit
    roles under data/m2/, pre-audit roles in the private folder);
  - counts searches, lookups and opens against the role's caps, and enforces the search order
    (recognition and synonyms first, then the planned templates, references and data inputs, then
    free-form searches, then citation chaining, after which no free-form search);
  - drops records first public on or after 2026-12-17 or undated, and withholds every listed title
    and opened text that the biosafety screen does not pass (the query log keeps counts only; the
    identifiers the tool needs to keep refusing them stay in its uncommitted state);
  - builds template queries itself from the item's slots and the frozen synonyms.
Each token maps to its own attempt key, which the agent never sees: the query log, state and
receipt are keyed by it, so a rerun attempt never mixes with an earlier one. The withdrawal flag is
keyed by the item file's SHA-256, so a replacement item under the same number is not withdrawn.
Long or special text (queries, quotes, grep patterns, notes) can be read from fixed files in the
work folder (query.txt, quote.txt, grep.txt, note.txt), so it never passes through the shell.
"""
from __future__ import annotations

import hashlib
import html
import json
import re
import shlex
import sys
import time
import traceback
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import biosafety, config, net, search, textnorm
from .search import Call, Hit, ToolError, date_status, norm_id

PRE_ROLES = {"judge", "writer", "checker", "spotter", "redteam"}
CAPS = {
    "auditor": {"search": 60, "lookup": 15, "open": 40, "r7": 14, "quote": 120},
    "adjudicator": {"search": 15, "lookup": 15, "open": 15, "r7": 6, "quote": 120},
    "verifier": {"search": 0, "lookup": 0, "open": 40, "r7": 0, "quote": 120},
    "writer": {"search": 40, "lookup": 0, "open": 40, "r7": 10, "quote": 60},
    "checker": {"search": 0, "lookup": 0, "open": 10, "r7": 0, "quote": 30},
    "judge": {}, "spotter": {}, "redteam": {},
}
SEARCHING = {"template", "epmc", "pubmed", "s2", "accession", "ref", "citations", "references", "open",
             "fulltext", "quote-check", "skip-work"}
COMMANDS = {
    "auditor": {"whoami", "plan", "item", "recognise", "synonyms", "note", "concern", "lineage", "receipt-check",
                "receipt-submit"} | SEARCHING,
    "adjudicator": {"whoami", "item", "task", "note", "concern", "lineage", "receipt-check", "receipt-submit",
                    "receipts"} | SEARCHING,
    "verifier": {"whoami", "item", "task", "open", "fulltext", "quote-check", "note", "concern"},
    "writer": {"whoami", "task", "note", "concern", "item-check", "item-submit", "template", "epmc", "pubmed",
               "s2", "citations", "references", "open", "fulltext", "quote-check", "skip-work", "lineage"},
    "checker": {"whoami", "task", "item", "open", "fulltext", "quote-check", "concern", "lineage", "synonyms",
                "gate-check", "gate-submit"},
    "judge": {"whoami", "task", "concern"},
    "spotter": {"whoami", "task"},
    "redteam": {"whoami"},
}
KIND = {"template": "search", "epmc": "search", "pubmed": "search", "s2": "search", "accession": "search",
        "ref": "lookup", "open": "open", "fulltext": "open", "citations": "r7", "references": "r7",
        "quote-check": "quote"}
ROUTE = {"epmc": "R1", "pubmed": "R2", "s2": "R4", "ref": "R5", "accession": "R6", "citations": "R7",
         "references": "R7", "open": "open", "fulltext": "open", "quote-check": "quote"}
TEMPLATE_ROUTES = {"R1": ("T1", "T2", "T3", "T4", "T5", "T6", "T7"), "R2": ("T1", "T2", "T3", "T4"),
                   "R3": ("T1",), "R4": ("T1",)}
SLOTS = ("taxon", "entity", "phenomenon", "direction")
MAX_SYNONYMS = 3
TIME_BUDGET_S = 200.0           # per tool call; the agent's Bash timeout is 300 s
LOCK_WAIT_S = 90.0
ROWS = search.MAX_ROWS
OPENALEX_COST = 0.001
NAMED_RANKS = {"superkingdom", "kingdom", "subkingdom", "phylum", "subphylum", "superclass", "class",
               "subclass", "infraclass", "superorder", "order", "suborder", "infraorder", "parvorder",
               "superfamily", "family", "subfamily", "tribe", "subtribe", "genus", "subgenus", "species group",
               "species subgroup", "species", "subspecies", "domain", "realm"}


# ---------------------------------------------------------------- context

@dataclass
class Ctx:
    token: str
    role: str
    audit: str
    item: str | None
    attempt: int = 1
    key: str = ""
    item_sha: str = ""

    @property
    def private(self) -> bool:
        return self.role in PRE_ROLES

    @property
    def k(self) -> str:
        """The attempt key: query log, state, receipt and locks are keyed by it."""
        return self.key or self.audit

    def base(self) -> Path:
        return search.private_dir() if self.private else config.DATA / "m2"

    def qlog(self) -> Path:
        return self.base() / "queries" / f"{self.k}.jsonl"

    def state_file(self) -> Path:
        return self.base() / "state" / f"{self.k}.json"

    def work(self) -> Path:
        return search.work_dir(self.token)

    def new_call(self) -> Call:
        log = search.private_dir() / "fetch-pre.jsonl" if self.private else config.DATA / "m2" / "logs" / "fetch-audit.jsonl"
        return Call(cache_dir=self.base() / "cache", url_cache=True, log_path=log,
                    purpose=f"m2:{self.role}:{self.audit}", lock_wait=LOCK_WAIT_S,
                    deadline=time.monotonic() + TIME_BUDGET_S, epmc_attempts=2)


def load_ctx(token: str) -> Ctx:
    t = search.resolve_token(token)
    return Ctx(token=token, role=t["role"], audit=t["audit"], item=t.get("item"), attempt=int(t.get("attempt", 1)),
               key=str(t.get("key") or ""), item_sha=str(t.get("item_sha256") or ""))


def item_path(role: str, item: str | None) -> Path | None:
    if not item:
        return None
    if role == "checker":
        return search.private_dir() / "written" / f"{item}.json"
    return config.DATA / "m2" / "items" / f"{item}.json"


def item_file(ctx: Ctx) -> Path | None:
    return item_path(ctx.role, ctx.item)


def flag_id(ctx: Ctx) -> str | None:
    """The withdrawal flag's name: the item SHA-256 the token was issued with; else the item file's
    SHA-256, or a hash of the item id if there is no file."""
    f = item_file(ctx)
    if f is None:
        return None
    if ctx.item_sha:
        return ctx.item_sha
    if f.exists():
        return hashlib.sha256(f.read_bytes()).hexdigest()
    return "id-" + hashlib.sha256(ctx.item.encode("utf-8")).hexdigest()


def item_withdrawn(ctx: Ctx) -> bool:
    """Withdrawn if its flag is set, or, for a token issued with the item's SHA-256, if the item file
    is gone (moved to the private folder, protocol 2) or no longer has that hash (a replacement)."""
    fid = flag_id(ctx)
    if not fid:
        return False
    if (search.private_dir() / "flags" / fid).exists():
        return True
    if ctx.item_sha:
        f = item_file(ctx)
        return not f.exists() or hashlib.sha256(f.read_bytes()).hexdigest() != ctx.item_sha
    return False


# ---------------------------------------------------------------- state and log

def read_state(ctx: Ctx) -> dict:
    f = ctx.state_file()
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def write_state(ctx: Ctx, st: dict) -> None:
    f = ctx.state_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(f)


def read_log(ctx: Ctx) -> list[dict]:
    f = ctx.qlog()
    if not f.exists():
        return []
    out = []
    for line in f.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def append_log(ctx: Ctx, rec: dict) -> int:
    f = ctx.qlog()
    f.parent.mkdir(parents=True, exist_ok=True)
    email = config.load_env().get("CONTACT_EMAIL") or None
    with net._FileLock(config.STATE / "locks" / f"m2q-{ctx.k}.lock"):
        qid = len(read_log(ctx)) + 1
        rec = {"audit": ctx.audit, "attempt": ctx.attempt, "role": ctx.role, "qid": qid, **rec}
        line = net.scrub_text(json.dumps(rec, ensure_ascii=False, sort_keys=True), email)
        with open(f, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(line + "\n")
    return qid


def counts(log: list[dict]) -> dict:
    """Calls per cap (protocol 6.1, 6.2 step 5). A call counts if it was not refused and did not end
    busy (a busy call sent nothing); calls that were rate-limited or failed count. An open counts
    only the first time a work is opened in the audit (open, fulltext or an R5 lookup opens a work;
    later views of it are free but logged). Each R7 page counts against the R7 cap only."""
    c = {"search": 0, "lookup": 0, "open": 0, "r7": 0, "quote": 0}
    for r in log:
        if r.get("refused") or r.get("busy") or r.get("route_status") == "skipped_budget":
            continue
        k = KIND.get(r.get("cmd"))
        if k == "open" and not r.get("new_open", True):
            continue
        if k:
            c[k] += 1
    return c


def opened_ids(log: list[dict], st: dict | None = None) -> set[str]:
    """Identifiers of every work this audit has opened (open, fulltext or ref); withheld opens are
    in the state, not the log."""
    s: set[str] = set((st or {}).get("withheld_opened", []))
    for r in log:
        if r.get("refused") or r.get("busy"):
            continue
        if r.get("cmd") in ("open", "fulltext", "ref"):
            s.update((r.get("opened") or {}).get("ids", []))
    return s


def touched_ids(log: list[dict], st: dict | None = None) -> set[str]:
    """Works already counted as opened: opened ones, plus works whose `fulltext` found no open text
    (the open itself succeeded). Later calls on them are free; only opened_ids may be rated."""
    return opened_ids(log, st) | set((st or {}).get("open_attempted", []))


def failed(r: dict) -> bool:
    """A call that ended busy, rate-limited or with an error: no hits were seen."""
    return bool(r.get("error") or r.get("busy"))


MAX_RERUNS = 2


def attempts_of(log: list[dict], pred) -> list[dict]:
    """Attempts of a step: not refused and not busy (a busy call sent nothing)."""
    return [r for r in log if not r.get("refused") and not r.get("busy") and pred(r)]


def rerun_allowed(prev: list[dict]) -> str | None:
    """None if a planned step may run (again); else why not. A step whose every attempt failed may
    be rerun up to MAX_RERUNS times."""
    if not prev:
        return None
    if not all(failed(r) for r in prev):
        return "this step has already run"
    if len(prev) > MAX_RERUNS:
        return f"this step failed {len(prev)} times; it stays failed"
    return None


def listed_ids(log: list[dict]) -> set[str]:
    """Every identifier this audit has been shown in a list (searches, R7, opens of listed works)."""
    s: set[str] = set()
    for r in log:
        if r.get("refused"):
            continue
        for h in r.get("hits", []):
            if not r.get("unlisted"):
                s.update(h.get("ids", []))
    return s


def seen_ids(log: list[dict]) -> set[str]:
    s: set[str] = set()
    for r in log:
        for h in r.get("hits", []):
            s.update(h.get("ids", []))
    return s


def withheld_ids(log: list[dict], st: dict | None = None) -> set[str]:
    """Identifiers withheld from this audit: kept in the tool state (never in the query log); older
    logs that still carry them are read too."""
    s: set[str] = set((st or {}).get("withheld", []))
    for r in log:
        for d in r.get("dropped", []):
            if d.get("reason") == "withheld_screen":
                s.update(d.get("ids", []))
        if r.get("withheld"):
            s.update((r.get("opened") or {}).get("ids", []) or [r.get("work")])
        if r.get("cmd") == "skip-work":
            s.update(r.get("ids", []))
    return {x for x in s if x}


def add_withheld(st: dict, ids, opened: bool = False) -> None:
    for key in ("withheld",) + (("withheld_opened",) if opened else ()):
        w = st.setdefault(key, [])
        for x in ids or []:
            if x and x not in w:
                w.append(x)


class Refused(ToolError):
    """Refused before any request: logged with refused=True and not counted."""


class Withheld(Refused):
    """A call on a withheld work: refused and logged with no identifier (protocol 2). `ids` are the
    identifiers the fetched record carries, so an alias joins the withheld set."""

    def __init__(self, msg: str = "this work is withheld", ids=()):
        super().__init__(msg)
        self.ids = list(ids or [])


def withhold(ctx: Ctx, st: dict, ids, opened: bool = False) -> int:
    """Withhold a work for the rest of the task, and redact the task's earlier query-log lines that
    name it (protocol 2: no logged line names a withheld work). Returns the lines redacted."""
    ids = {x for x in ids or [] if x}
    if not ids:
        return 0
    add_withheld(st, sorted(ids), opened=opened)
    return redact_log(ctx, ids, st)


def text_file(ctx: Ctx, name: str, limit: int = 4000) -> str:
    """Text the agent wrote to a fixed file in its work folder (so it never passes through the shell)."""
    f = ctx.work() / name
    if not f.exists():
        raise Refused(f"write the text to {name} in your work folder first")
    t = f.read_text(encoding="utf-8").strip()
    if not t:
        raise Refused(f"{name} is empty")
    if len(t) > limit:
        raise Refused(f"{name}: at most {limit} characters")
    return t


# ---------------------------------------------------------------- screening

_LIST = None


def _screen_list() -> dict:
    global _LIST
    if _LIST is None:
        _LIST = biosafety.load_list()
    return _LIST


def screen_decision(title: str, body: str = "") -> str:
    """'clear' or not, for a title and optional text. Only the decision is ever used or kept."""
    raw = {"title": title or "", "blocks": [{"section": "Summary", "heading": "", "markdown": body or ""}]}
    return biosafety.screen(raw, _screen_list())["decision"]


# ---------------------------------------------------------------- items and plans

def load_item(ctx: Ctx) -> dict:
    if ctx.role == "writer":
        f = ctx.work() / "item.json"
        if not f.exists():
            raise ToolError("write your draft item to item.json in your work folder first")
        return json.loads(f.read_text(encoding="utf-8"))
    f = item_file(ctx)
    if f is None or not f.exists():
        raise ToolError("no item for this token")
    return json.loads(f.read_text(encoding="utf-8"))


def item_sha256(ctx: Ctx) -> str:
    return hashlib.sha256(item_file(ctx).read_bytes()).hexdigest()


def broader_taxon(item: dict) -> str | None:
    lin = item.get("lineage") or []
    for anc in reversed(lin[:-1]):
        if (anc.get("rank") or "").lower() in NAMED_RANKS and anc.get("name"):
            return anc["name"]
    return None


def direction_terms(item: dict, syn: dict) -> list[str]:
    """T4's direction terms: the comparison words in the item's slot, then the auditor's synonyms.
    An item whose slot has no comparison word has no direction (m2.has_direction): no T4."""
    from .m2 import direction_words, has_direction
    v = (item.get("slots") or {}).get("direction_or_number")
    if not has_direction(v):
        return []
    return direction_words(v) + list(syn.get("direction", []))


def slot_terms(item: dict, syn: dict, slot: str) -> list[str]:
    v = (item.get("slots") or {}).get(slot)
    return ([v] if v else []) + list(syn.get(slot, []))


def plan(item: dict, syn: dict, budget_ok: bool = True) -> list[dict]:
    """Mandatory steps for an auditor, in order: templates, references, data inputs."""
    steps = []
    orgs = (item.get("organisms") or [])[:3]
    na = {}
    if not broader_taxon(item):
        na["T3"] = "null lineage"
    if not direction_terms(item, syn):
        na["T4"] = "no direction"
    if not item.get("methods"):
        na["T5"] = "no methods"
    if not orgs:
        na["T6"] = "no organisms"
    for route, tids in TEMPLATE_ROUTES.items():
        for t in tids:
            if t == "T6":
                for i in range(len(orgs) or 1):
                    steps.append({"route": route, "template": f"T6.{i + 1}", "na": na.get("T6")})
            else:
                steps.append({"route": route, "template": t, "na": na.get(t)})
    for i, _ in enumerate(item.get("references") or [], 1):
        steps.append({"route": "R5", "ref": i})
    for d in item.get("data_inputs") or []:
        steps.append({"route": "R6", "accession": d})
    return steps


def step_done(step: dict, log: list[dict], st: dict | None = None) -> bool:
    """A planned step is done once it has run; a failed step stays done but may be rerun
    (rerun_allowed) and its route status shows the failure. An R5 step whose work was withheld is
    done; that is kept in the tool state only (protocol 2)."""
    if "ref" in step and step["ref"] in (st or {}).get("withheld_refs", []):
        return True
    for r in log:
        if r.get("refused") or r.get("busy"):
            continue
        if "template" in step and r.get("cmd") == "template" and r.get("route") == step["route"] \
                and r.get("template") == step["template"]:
            return True
        if "ref" in step and r.get("cmd") == "ref" and r.get("ref") == step["ref"]:
            return True
        if "accession" in step and r.get("cmd") == "accession" and r.get("query") == step["accession"]:
            return True
    return False


def plan_complete(item: dict, syn: dict, log: list[dict], st: dict | None = None) -> bool:
    return all(s.get("na") or step_done(s, log, st) for s in plan(item, syn))


def _clean_term(t: str) -> str:
    t = re.sub(r'["()\[\]{}:]', " ", t or "")
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _or(terms: list[str], fmt) -> str:
    ts = [x for x in dict.fromkeys(_clean_term(t) for t in terms) if x]
    return "(" + " OR ".join(fmt(f'"{t}"' if " " in t or "-" in t else t) for t in ts) + ")"


def build_query(item: dict, syn: dict, route: str, tid: str) -> str:
    """The template query text for a route (protocol 6.2 step 3)."""
    tx, en, ph = (slot_terms(item, syn, s) for s in ("taxon", "entity", "phenomenon"))
    base = tid.split(".")[0]
    if base == "T1":
        groups = [tx, en, ph]
    elif base == "T2" or base == "T7":
        groups = [en, ph]
    elif base == "T3":
        b = broader_taxon(item)
        if not b:
            raise ToolError("template not applicable: null lineage")
        groups = [[b], en, ph]
    elif base == "T4":
        d = direction_terms(item, syn)
        if not d:
            raise ToolError("template not applicable: no direction")
        groups = [en, ph, d]
    elif base == "T5":
        if not item.get("methods"):
            raise ToolError("template not applicable: no methods")
        groups = [[item["methods"][0]], ph]
    elif base == "T6":
        orgs = (item.get("organisms") or [])[:3]
        i = int(tid.split(".")[1]) if "." in tid else 1
        if not orgs or i > len(orgs):
            raise ToolError("template not applicable: no such organism")
        groups = [[orgs[i - 1]], en]
    else:
        raise ToolError(f"unknown template {tid}")
    if any(not g for g in groups):
        raise ToolError("template not applicable: empty slot")
    if route == "R1":
        if base == "T7":
            return " AND ".join(_or(g, lambda x: x) for g in groups)
        return " AND ".join("TITLE_ABS:" + _or(g, lambda x: x) for g in groups)
    if route == "R2":
        return " AND ".join(_or(g, lambda x: f"{x}[tiab]") for g in groups)
    if route == "R3":
        return " AND ".join(_or(g, lambda x: x) for g in groups)
    if route == "R4":
        return " ".join(_clean_term(g[0]) for g in groups)
    raise ToolError(f"route {route} has no templates")


# ---------------------------------------------------------------- preprint versions

def preprint_versions(call: Call, h: Hit) -> list[dict] | None:
    """bioRxiv/medRxiv versions [{'version', 'date'}] for a preprint DOI, or None if not a preprint."""
    doi = next((x.split(":", 1)[1] for x in h.ids if x.startswith("doi:10.1101/") or x.startswith("doi:10.64898/")), None)
    if not doi:
        return None
    failed_server = False
    for server in ("biorxiv", "medrxiv"):
        try:
            d = call.json(f"https://api.biorxiv.org/details/{server}/{doi}")
        except ToolError:
            failed_server = True
            continue
        coll = d.get("collection") or []
        if coll:
            return [{"version": str(c.get("version")), "date": c.get("date")} for c in coll]
    if failed_server:          # two empty answers mean "not a preprint"; a failed one means unknown
        raise Refused("preprint version check unavailable; try again in a minute")
    return None


def check_versions(call: Call, h: Hit) -> str | None:
    """Version number used, or raise if any version was posted on or after the cutoff (protocol 6.4)."""
    vs = preprint_versions(call, h)
    if not vs:
        return None
    if any((v.get("date") or "") >= search.CUTOFF for v in vs):
        raise ToolError("dropped by the date rule: a version of this preprint was posted on or after 2026-12-17")
    return max(vs, key=lambda v: v.get("date") or "").get("version")


# ---------------------------------------------------------------- output helpers

def fmt_hit(i: int, h: Hit) -> str:
    when = h.first_public or (str(h.year) if h.year else "?")
    fl = (" [" + ",".join(h.flags) + "]") if h.flags else ""
    return f"{i:>2}. {h.id} | {when} | {h.title[:100]}{fl}"


def list_hits(ctx: Ctx, log: list[dict], hits: list[Hit], extra_withheld: set[str],
              st: dict | None = None) -> tuple[list, list, list]:
    """(logged hits, dropped, display lines). A withheld record is logged as a count only; its
    identifiers go to the tool state so it stays refused."""
    st = {} if st is None else st
    seen, wh = seen_ids(log), withheld_ids(log, st) | extra_withheld
    logged, dropped, lines = [], [], []
    rank = 0
    for h in hits:
        why = date_status(h)
        if why:
            dropped.append({"ids": h.ids, "reason": why})
            continue
        if set(h.ids) & wh or screen_decision(h.title) != "clear":
            dropped.append({"reason": "withheld_screen"})
            add_withheld(st, h.ids)
            continue
        new = not (set(h.ids) & seen)
        logged.append({"ids": h.ids, "fp": h.first_public or (str(h.year) if h.year else None), "new": new})
        if new:
            rank += 1
            lines.append(fmt_hit(rank, h))
    return logged, dropped, lines


def _summary(cmd: str, total, hits, logged, dropped) -> str:
    n_seen = sum(1 for h in logged if not h["new"])
    n_date = sum(1 for d in dropped if d["reason"] != "withheld_screen")
    n_wh = sum(1 for d in dropped if d["reason"] == "withheld_screen")
    return (f"{cmd}: total={total} returned={len(hits)} new={len(logged) - n_seen} already_seen={n_seen} "
            f"dropped_by_date_rule={n_date} withheld_by_screen={n_wh}")


# ---------------------------------------------------------------- texts with the screen applied

def open_work(ctx: Ctx, call: Call, work: str, wh: set[str]) -> tuple[Hit, str, str, str | None]:
    """(hit, abstract, where, version). Raises on the date rule or a withheld work."""
    if work in wh:
        raise Withheld("this work is withheld")
    h, text, where = search.abstract_text(call, work)
    if h is None:
        raise ToolError("work not found in Europe PMC or PubMed (try its DOI or PMID)")
    if set(h.ids) & wh:
        raise Withheld("this work is withheld", ids=list(h.ids) + [work])
    version = check_versions(call, h)
    return h, text, where, version


def screened_paras(paras: list[dict]) -> list[dict]:
    """Paragraphs with the screen applied to the text and to every heading above it. A section whose
    heading is not clear is withheld whole, and its name and labels are replaced (protocol 2)."""
    heading_ok: dict[str, bool] = {}
    tags: dict[str, str] = {}
    out = []
    for p in paras:
        parts = [x for x in str(p.get("section") or "").split(" > ") if x]
        bad = False
        for x in parts:
            if x not in heading_ok:
                heading_ok[x] = screen_decision(x, "") == "clear"
            bad = bad or not heading_ok[x]
        if bad:
            tag = tags.setdefault(p.get("section") or "", f"withheld-section-{len(tags) + 1}")
            n = str(p.get("label") or "").rsplit("#", 1)[-1]
            out.append(dict(p, label=f"{tag}#{n}", section="[withheld by screen]", withheld=True))
            continue
        ok = screen_decision("", p["text"]) == "clear"
        out.append(dict(p, withheld=not ok))
    return out


def locate_quote(ctx: Ctx, call: Call, work: str, quote: str, wh: set[str]) -> dict:
    """Where the quote is in the work: title, abstract, then open full text (withheld paragraphs
    skipped). Never uses Semantic Scholar text."""
    try:
        h, abst, where, version = open_work(ctx, call, work, wh)
    except Withheld as e:
        return {"status": "unverified", "why": "withheld by screen", "ids": e.ids or [work], "withheld": True}
    except ToolError as e:
        return {"status": "unverified", "why": str(e)}
    if screen_decision(h.title, abst) != "clear":
        return {"status": "unverified", "why": "withheld by screen", "ids": h.ids, "withheld": True}
    for text, loc in ((h.title, "title"), (abst, where or "abstract")):
        if not text:
            continue
        st, a, b, folded = textnorm.locate(quote, html.unescape(re.sub(r"<[^>]+>", " ", text)))
        if st != "absent":
            return {"status": "found" if st == "unique" else "found_ambiguous", "where": loc, "section": loc,
                    "ids": h.ids, "version": version, "first_public": h.first_public}
    try:
        _, paras = search.fulltext(call, work)
    except ToolError as e:
        return {"status": "absent_from_abstract", "fulltext": str(e), "ids": h.ids, "version": version}
    for p in screened_paras(paras):
        if p["withheld"]:
            continue
        st, a, b, folded = textnorm.locate(quote, p["text"])
        if st != "absent":
            return {"status": "found" if st == "unique" else "found_ambiguous", "where": "fulltext:" + p["label"],
                    "section": p["section"], "ids": h.ids, "version": version, "first_public": h.first_public}
    return {"status": "absent", "ids": h.ids, "version": version, "fulltext_paragraphs": len(paras)}


# ---------------------------------------------------------------- commands

def _need_order(ctx: Ctx, cmd: str, args: list[str], st: dict, log: list[dict]) -> None:
    """Search order for auditors (protocol 6.2)."""
    if ctx.role != "auditor" or cmd not in SEARCHING or cmd in ("quote-check", "skip-work"):
        return
    if "recognition" not in st:
        raise Refused("record your recognition note first: recognise yes|no 'pointer'")
    if cmd in ("open", "fulltext"):
        return
    item = load_item(ctx)
    syn = st.get("synonyms", {})
    complete = plan_complete(item, syn, log, st)
    forward_started = any(r.get("cmd") == "citations" and not r.get("refused") and not r.get("busy") for r in log)
    free = cmd in ("epmc", "pubmed", "s2") or (cmd == "accession" and args and args[0] not in (item.get("data_inputs") or []))
    if free and not complete:
        raise Refused("run the planned steps first (see: plan)")
    if free and forward_started and not st.get("free_reopened"):
        raise Refused("no free-form searches after forward citation chaining (citations) has started")
    if cmd in ("citations", "references") and not complete:
        raise Refused("citation chaining comes after the planned steps")


def _need_cap(ctx: Ctx, cmd: str, args: list[str], log: list[dict], st: dict | None = None) -> None:
    k = KIND.get(cmd)
    if not k:
        return
    if k == "open" and args:
        try:
            if norm_id(args[0]) in touched_ids(log, st):
                return                                    # a work already opened: later views are free
        except ToolError:
            pass
    caps = CAPS.get(ctx.role, {})
    c = counts(log)
    if c.get(k, 0) >= caps.get(k, 0):
        raise Refused(f"cap reached: {k} ({caps.get(k, 0)})")
    if cmd in ("citations", "references") and c["r7"] >= caps.get("r7", 0):
        raise Refused(f"cap reached: citation chaining ({caps.get('r7', 0)} calls)")


def cmd_whoami(ctx, args, st, log, out, rec, call):
    c = counts(log)
    caps = CAPS.get(ctx.role, {})
    out.append(f"role: {ctx.role}\naudit: {ctx.audit}\nwork folder: {ctx.work()}")
    if caps:
        out.append("used: " + ", ".join(f"{k} {c.get(k, 0)}/{v}" for k, v in caps.items() if v))


def cmd_item(ctx, args, st, log, out, rec, call):
    out += item_lines(load_item(ctx), full=ctx.role != "verifier")


def item_lines(it: dict, full: bool = True) -> list[str]:
    """An item as the `item` command shows it; a verifier sees only the claim and slots (protocol 7).
    The spotter task shows items the same way (5.3)."""
    out = []
    s = it.get("slots") or {}
    out.append(f"claim: {it.get('claim')}")
    out.append("slots: " + "; ".join(f"{k} = {s.get(k)}" for k in ("taxon", "entity", "phenomenon", "direction_or_number")))
    if s.get("secondary"):
        out.append("secondary: " + "; ".join(s["secondary"]))
    if not full:
        return out
    lin = it.get("lineage")
    out.append("taxon lineage: " + (" > ".join(x.get("name", "?") for x in lin) if lin else "(not resolved)"))
    out.append("organisms: " + "; ".join(it.get("organisms") or []))
    out.append("methods: " + "; ".join(it.get("methods") or []))
    out.append("key numbers:")
    out += [f"  - {k}" for k in it.get("key_numbers") or []]
    out.append("data inputs: " + ("; ".join(it.get("data_inputs") or []) or "(none)"))
    out.append("references:")
    out += [f"  {i}. {r.get('id')} | {r.get('title', '')[:140]}" for i, r in enumerate(it.get("references") or [], 1)]
    return out


def cmd_plan(ctx, args, st, log, out, rec, call):
    item = load_item(ctx)
    for s in plan(item, st.get("synonyms", {})):
        label = s.get("template") and f"{s['route']} {s['template']}" or (
            f"R5 ref {s['ref']}" if "ref" in s else f"R6 accession {s.get('accession')}")
        state = "not applicable (" + s["na"] + ")" if s.get("na") else ("done" if step_done(s, log, st) else "to do")
        out.append(f"{label}: {state}")
    out.append("free-form searches: " + ("open" if plan_complete(item, st.get("synonyms", {}), log, st) else "after the planned steps"))


def cmd_recognise(ctx, args, st, log, out, rec, call):
    if "recognition" in st:
        raise Refused("already recorded")
    if not args or args[0] not in ("yes", "no"):
        raise Refused("usage: recognise yes|no 'pointer, at most 30 words'")
    pointer = " ".join(args[1:]).strip()
    if len(pointer.split()) > 30:
        raise Refused("pointer: at most 30 words")
    st["recognition"] = {"recognised": args[0] == "yes", "pointer": pointer,
                         "pointer_sha256": hashlib.sha256(pointer.encode("utf-8")).hexdigest(),
                         "ts": datetime.now(timezone.utc).isoformat()}
    rec.update({"recognised": args[0] == "yes", "pointer_sha256": st["recognition"]["pointer_sha256"]})
    out.append("recognition recorded")


def cmd_synonyms(ctx, args, st, log, out, rec, call):
    syn = st.setdefault("synonyms", {})
    if args and args[0] == "show":
        out += [f"{k}: {' | '.join(v)}" for k, v in syn.items()] or ["(none)"]
        return
    if st.get("synonyms_frozen"):
        raise Refused("synonyms are frozen after the first search")
    if ctx.role == "checker":                         # amendment A4: as an auditor, before reading the source
        if args and args[0] != "taxon":
            raise Refused("a checker records synonyms for the taxon only")
        if any(r.get("cmd") in SEARCHING | {"quote-check"} for r in log):
            raise Refused("synonyms are frozen once a work has been opened")
    if len(args) < 2 or args[0] not in SLOTS:
        raise Refused("usage: synonyms taxon|entity|phenomenon|direction 'term' ['term' ...] (at most 3)")
    terms = [t.strip() for t in args[1:] if t.strip()]
    if len(terms) > MAX_SYNONYMS or any(len(t) > 80 for t in terms):
        raise Refused(f"at most {MAX_SYNONYMS} terms per slot, each at most 80 characters")
    from . import m2
    bad = [w for t in terms for w in m2.lint(t) + m2.lint_would_change(t)]
    if bad:
        raise Refused(f"wording not allowed in a synonym: {', '.join(dict.fromkeys(bad))}")
    syn[args[0]] = terms
    rec["synonyms"] = {args[0]: terms}
    out.append(f"{args[0]}: {' | '.join(terms)}")


def _freeze_synonyms(st: dict) -> None:
    st["synonyms_frozen"] = True


def cmd_note(ctx, args, st, log, out, rec, call):
    notes = st.setdefault("notes", [])
    if not args or args[0] == "show":
        out += [f"{i}. {n}" for i, n in enumerate(notes, 1)] or ["(no notes)"]
        return
    if args[0] != "add":
        raise Refused("usage: note add 'text' | note add (reads note.txt) | note show")
    text = (" ".join(args[1:]) if len(args) > 1 else text_file(ctx, "note.txt"))[:2000]
    if len(notes) >= 300:
        raise Refused("note limit reached")
    notes.append(text)
    out.append(f"note {len(notes)} saved")


def cmd_concern(ctx, args, st, log, out, rec, call):
    fid = flag_id(ctx)
    if not fid:
        raise Refused("no item for this token")
    f = search.private_dir() / "flags" / fid
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("1", encoding="utf-8")
    rec["concern"] = True
    out.append("recorded. Stop now and answer: item_withdrawn")


TASK_PAGE_CHARS = 20000         # Claude Code shows about 30,000 characters of a command's output


def task_pages(text: str) -> list[str]:
    """The task text in pages an agent sees whole (amendment A6), cut between items or, failing that,
    between lines; a single line longer than a page is cut inside."""
    if len(text) <= TASK_PAGE_CHARS:
        return [text]
    parts = [p for block in re.split(r"(?m)^(?=--- )", text)
             for p in ([block] if len(block) <= TASK_PAGE_CHARS else block.splitlines(keepends=True))]
    parts = [p[i:i + TASK_PAGE_CHARS] for p in parts for i in range(0, len(p), TASK_PAGE_CHARS)]
    pages = [""]
    for p in parts:
        if len(pages[-1]) + len(p) > TASK_PAGE_CHARS:
            pages.append("")
        pages[-1] += p
    return pages


def unread_task_pages(token: str) -> int:
    """Pages of the token's task text that its agent never printed."""
    f = search.private_dir() / "tasks" / f"{token}.json"
    n = len(task_pages(json.loads(f.read_text(encoding="utf-8")).get("text", "")))
    return n - len(set(read_state(load_ctx(token)).get("task_pages") or []) & set(range(1, n + 1)))


def cmd_task(ctx, args, st, log, out, rec, call):
    """The task text; a long one in pages: `task`, `task 2`, ... (amendment A6)."""
    f = search.private_dir() / "tasks" / f"{ctx.token}.json"
    if not f.exists():
        raise Refused("no task for this token")
    pages = task_pages(json.loads(f.read_text(encoding="utf-8")).get("text", ""))
    n = 1
    if args:
        if len(args) != 1 or not re.fullmatch(r"[1-9][0-9]?", args[0]) or int(args[0]) > len(pages):
            raise Refused(f"usage: task PAGE, with PAGE from 1 to {len(pages)}")
        n = int(args[0])
    st["task_pages"] = sorted(set(st.get("task_pages") or []) | {n})
    out.append(pages[n - 1])
    if len(pages) > 1:
        out.append(f"[page {n} of {len(pages)}] " + (f"Not finished: run `task {n + 1}` for the next page."
                                                     if n < len(pages) else "This is the last page."))


def cmd_skip_work(ctx, args, st, log, out, rec, call):
    """Withhold a work the agent judged to touch the screened areas (protocol 6.2 step 0). Its
    identifiers go to the state, and the earlier lines of this audit's query log that name it are
    redacted to counts (protocol 2: skip-work is recorded as a count only)."""
    if not args:
        raise Refused("usage: skip-work WORK")
    w = norm_id(args[0])
    ids = {w}
    for r in log:
        for grp in [(r.get("opened") or {}).get("ids") or [], (r.get("result") or {}).get("ids") or []] + \
                   [h.get("ids") or [] for h in r.get("hits") or []]:
            if w in grp:
                ids.update(grp)
    n = withhold(ctx, st, ids)
    rec["redacted"] = n
    out.append(f"work withheld for the rest of this task ({n} earlier log lines redacted)")


def _redact_line(r: dict, ids: set[str], st: dict) -> dict | None:
    """The line with the work removed, or None if it does not name the work."""
    main = set((r.get("opened") or {}).get("ids") or []) | set((r.get("result") or {}).get("ids") or []) | {r.get("work")}
    hs = r.get("hits") or []
    keep = [h for h in hs if not set(h.get("ids") or []) & ids]
    dropped_ids = [d for d in r.get("dropped") or [] if set(d.get("ids") or []) & ids]
    if not (main & ids) and len(keep) == len(hs) and not dropped_ids:
        return None
    r = dict(r)
    if main & ids:
        if r.get("ref") is not None:
            wr = st.setdefault("withheld_refs", [])
            if r["ref"] not in wr:
                wr.append(r["ref"])
        for k in ("ref", "opened", "quote_sha256", "para", "grep", "unlisted", "page", "paragraphs",
                  "withheld_paragraphs"):
            r.pop(k, None)
        if "result" in r:
            r["result"] = {"status": "unverified"}
        r.update({"work": None, "withheld": True})
        keep = []
    n_gone = len(hs) - len(keep) + len(dropped_ids)
    r["hits"] = keep
    r["dropped"] = [d for d in r.get("dropped") or [] if d not in dropped_ids] + [{"reason": "withheld_screen"}] * n_gone
    return r


def redact_log(ctx: Ctx, ids: set[str], st: dict) -> int:
    """Rewrite this attempt's query log with every line that names one of `ids` redacted."""
    f = ctx.qlog()
    if not f.exists():
        return 0
    n = 0
    with net._FileLock(config.STATE / "locks" / f"m2q-{ctx.k}.lock"):
        lines = []
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                lines.append(line)
                continue
            red = _redact_line(r, ids, st)
            if red is None:
                lines.append(line)
            else:
                n += 1
                lines.append(json.dumps(red, ensure_ascii=False, sort_keys=True))
        tmp = f.with_suffix(".tmp")
        tmp.write_text("".join(x + "\n" for x in lines), encoding="utf-8", newline="\n")
        tmp.replace(f)
    return n


def _search(ctx, call, cmd, query, log, rec, out, extra_withheld=frozenset(), st=None):
    if cmd == "epmc":
        hits, total = search.epmc_search(call, query, ROWS)
    elif cmd == "pubmed":
        hits, total = search.pubmed_search(call, query, ROWS)
    elif cmd == "s2":
        hits, total = search.s2_search(call, query, ROWS)
    elif cmd == "openalex":
        hits, total = search.openalex_search(call, query, ROWS)
    else:
        raise ToolError(cmd)
    search.resolve_dates(call, hits)              # year-only hits in the cutoff year (protocol 6.4)
    logged, dropped, lines = list_hits(ctx, log, hits, set(extra_withheld), st)
    rec.update({"n_total": total, "hits": logged, "dropped": dropped})
    out.append(_summary(cmd, total, hits, logged, dropped))
    out.extend(lines)


def cmd_engine(ctx, args, st, log, out, rec, call):
    q = " ".join(args).strip() if args else text_file(ctx, "query.txt", 1000)
    if not q:
        raise Refused("empty query")
    rec.update({"route": ROUTE[rec["cmd"]], "template": "free", "query": q})
    _freeze_synonyms(st)
    _search(ctx, call, rec["cmd"], q, log, rec, out, st=st)


def cmd_template(ctx, args, st, log, out, rec, call):
    if len(args) != 2 or args[0] not in TEMPLATE_ROUTES:
        raise Refused("usage: template R1|R2|R3|R4 T1..T7 (T6.1, T6.2, T6.3 for organisms)")
    route, tid = args
    base = tid.split(".")[0]
    if base not in TEMPLATE_ROUTES[route] or (base == "T6" and not re.fullmatch(r"T6\.[123]", tid)) \
            or (base != "T6" and tid != base):
        raise Refused(f"{tid} is not a template of {route}")
    if route == "R3" and ctx.role != "auditor":
        raise Refused("R3 (OpenAlex) is for auditors only")
    why = rerun_allowed(attempts_of(log, lambda r: r.get("cmd") == "template" and r.get("route") == route
                                    and r.get("template") == tid))
    if why:
        raise Refused(why)
    item = load_item(ctx)
    syn = st.get("synonyms", {}) if ctx.role != "writer" else {}
    if ctx.role == "writer" and tid == "T3" and not item.get("lineage"):
        item = dict(item, lineage=draft_lineage(item, call))     # the lineage the script will store
    try:
        q = build_query(item, syn, route, tid)
    except ToolError as e:
        raise Refused(str(e)) from None               # nothing sent: not a search
    rec.update({"route": route, "template": tid, "query": q})
    if route == "R3":
        ok, why = search.openalex_budget_ok()
        if not ok:
            rec["route_status"] = "skipped_budget"
            out.append(f"R3 {tid}: skipped, OpenAlex keyless budget too low ({why})")
            return
        _freeze_synonyms(st)
        _search(ctx, call, "openalex", q, log, rec, out, st=st)
    else:
        _freeze_synonyms(st)
        _search(ctx, call, {"R1": "epmc", "R2": "pubmed", "R4": "s2"}[route], q, log, rec, out, st=st)
    out.insert(0, f"query: {q}")


def draft_lineage(item: dict, call: Call) -> list[dict] | None:
    """The lineage a written item's taxon slot resolves to (m2draw.taxon_id, then fetch_lineage)."""
    from . import m2draw
    tid = m2draw.taxon_id(((item.get("slots") or {}).get("taxon") or "").strip(), call)
    return m2draw.fetch_lineage(call, tid) if tid else None


def cmd_accession(ctx, args, st, log, out, rec, call):
    acc = (args[0] if args else "").strip()
    if not re.fullmatch(r"[A-Za-z0-9._:-]{3,40}", acc):
        raise Refused("not a data identifier")
    item = load_item(ctx) if ctx.role in ("auditor", "adjudicator") else {}
    planned = acc in (item.get("data_inputs") or [])
    if planned:
        why = rerun_allowed(attempts_of(log, lambda r: r.get("cmd") == "accession" and r.get("route") == "R6"
                                        and r.get("query") == acc))
        if why:
            raise Refused(why)
    rec.update({"route": "R6" if planned else "free", "template": None if planned else "free", "query": acc})
    _freeze_synonyms(st)
    _search(ctx, call, "epmc", search.accession_query(acc), log, rec, out, st=st)


def cmd_ref(ctx, args, st, log, out, rec, call):
    item = load_item(ctx)
    refs = item.get("references") or []
    if not args or not args[0].isdigit() or not 1 <= int(args[0]) <= len(refs):
        raise Refused(f"usage: ref N (1 to {len(refs)})")
    n = int(args[0])
    if n in st.get("withheld_refs", []):
        raise Refused("this reference is withheld; the step is done")
    why = rerun_allowed(attempts_of(log, lambda r: r.get("cmd") == "ref" and r.get("ref") == n))
    if why:
        raise Refused("this reference has already been opened" if why == "this step has already run" else why)
    work = norm_id(refs[n - 1]["id"])
    rec["route"] = "R5"
    _freeze_synonyms(st)
    if work in withheld_ids(log, st):
        _withheld_ref(st, rec, n)
        out.append("[withheld by screen]")
        return
    rec.update({"ref": n, "work": work})
    try:
        _open_into(ctx, call, work, log, rec, out, st)
    except Withheld as e:                              # an alias of a withheld work
        withhold(ctx, st, e.ids + [work])
        _withheld_ref(st, rec, n)
        out.append("[withheld by screen]")


def _withheld_ref(st: dict, rec: dict, n: int) -> None:
    """An R5 step on a withheld work: done, logged with no reference number or identifier."""
    wr = st.setdefault("withheld_refs", [])
    if n not in wr:
        wr.append(n)
    rec.pop("ref", None)
    rec.update({"withheld": True, "work": None, "opened": None, "hits": [], "new_open": False})


def known_ids(ctx: Ctx, log: list[dict]) -> set[str]:
    """Identifiers this audit may open as listed: shown in its lists, the item's references, and for
    an adjudicator the auditors' lists."""
    k = listed_ids(log)
    if ctx.role in ("auditor", "adjudicator"):
        try:
            for r in load_item(ctx).get("references") or []:
                k.add(norm_id(r["id"]))
        except (ToolError, KeyError):
            pass
    if ctx.role == "adjudicator":
        for a in reads_of(ctx):
            k |= listed_ids(read_log_of(ctx, a))
    return k


def mark_unlisted(ctx: Ctx, log: list[dict], rec: dict, ids: list[str]) -> None:
    """Flag an open, full text, quote check or R7 call on a work this audit was never shown
    (protocol 6.2): allowed, but reported apart from recall."""
    if ctx.role in ("auditor", "adjudicator") and ids and not set(ids) & known_ids(ctx, log):
        rec["unlisted"] = True


def _withhold_rec(ctx: Ctx, st: dict, rec: dict, ids: list[str]) -> None:
    """A withheld open: the log keeps that it happened, never which work (protocol 2). An R5 step's
    reference number would name the work through the committed item, so it goes to the state.
    Earlier lines of this task that listed the work are redacted too."""
    withhold(ctx, st, list(ids) + [rec.get("work")], opened=True)
    if rec.get("ref") is not None:
        wr = st.setdefault("withheld_refs", [])
        if rec["ref"] not in wr:
            wr.append(rec["ref"])
    rec.pop("ref", None)
    rec.update({"withheld": True, "work": None, "opened": None, "hits": []})


def _new_open(log: list[dict], st: dict, work: str, rec: dict) -> set[str]:
    before = touched_ids(log, st)
    rec["new_open"] = work not in before
    return before


def _open_into(ctx, call, work, log, rec, out, st):
    before = _new_open(log, st, work, rec)
    h, text, where, version = open_work(ctx, call, work, withheld_ids(log, st))
    if set(h.ids) & before:
        rec["new_open"] = False
    clean = html.unescape(re.sub(r"<[^>]+>", " ", text or "")).strip()
    if screen_decision(h.title, clean) != "clear":
        _withhold_rec(ctx, st, rec, list(h.ids) + [work])
        out.append("[withheld by screen]")
        return
    opened = {"ids": h.ids, "fp": h.first_public, "version": version, "abstract_from": where}
    rec.update({"work": work, "opened": opened, "hits": [{"ids": h.ids, "fp": h.first_public, "new": True}]})
    if rec.get("route") != "R5":
        mark_unlisted(ctx, log, rec, h.ids)
    out += [f"ids: {' '.join(h.ids)}", f"first public: {h.first_public}" + (f" (preprint version {version})" if version else ""),
            f"title: {h.title}", f"authors: {h.authors}", f"venue: {h.venue}", f"flags: {','.join(h.flags) or '-'}",
            f"abstract ({where or 'none'}):", clean or "(no abstract)"]


def cmd_open(ctx, args, st, log, out, rec, call):
    if not args:
        raise Refused("usage: open WORK")
    work = norm_id(args[0])
    rec.update({"route": "open"})
    _open_into(ctx, call, work, log, rec, out, st)


def cmd_fulltext(ctx, args, st, log, out, rec, call):
    if not args:
        raise Refused("usage: fulltext WORK [--grep REGEX | --grep (reads grep.txt) | --para LABEL]")
    work = norm_id(args[0])
    before = _new_open(log, st, work, rec)
    h, text, where, version = open_work(ctx, call, work, withheld_ids(log, st))
    if set(h.ids) & before:
        rec["new_open"] = False
    if screen_decision(h.title, html.unescape(re.sub(r"<[^>]+>", " ", text or ""))) != "clear":
        _withhold_rec(ctx, st, rec, list(h.ids) + [work])
        out.append("[withheld by screen]")
        return
    oa = st.setdefault("open_attempted", [])
    oa.extend(x for x in h.ids if x not in oa)
    # the counted open is recorded (6.4) even if there is no open-access text
    mark_unlisted(ctx, log, rec, h.ids)
    rec.update({"route": "open", "work": work,
                "opened": {"ids": h.ids, "fp": h.first_public, "version": version, "fulltext": True},
                "hits": [{"ids": h.ids, "fp": h.first_public, "new": True}]})
    _, paras = search.fulltext(call, work)
    paras = screened_paras(paras)
    rec.update({"paragraphs": len(paras), "withheld_paragraphs": sum(p["withheld"] for p in paras)})
    rest = args[1:]
    if rest[:1] == ["--para"] and len(rest) == 2:
        sel = [p for p in paras if p["label"] == rest[1]]
        rec["para"] = rest[1]
        out += [f"[{p['label']}] " + ("[withheld by screen]" if p["withheld"] else p["text"]) for p in sel] or ["(no such label)"]
    elif rest[:1] == ["--grep"]:
        pat = " ".join(rest[1:]) if len(rest) >= 2 else text_file(ctx, "grep.txt", 500)
        try:
            rx = re.compile(pat, re.I)
        except re.error:
            raise Refused("not a valid regular expression")
        m = [p for p in paras if not p["withheld"] and rx.search(p["text"])]
        rec["grep"] = pat
        out.append(f"{len(m)} of {len(paras)} paragraphs match")
        out += [f"[{p['label']}] {p['text'][:1200]}" for p in m[:12]]
    else:
        secs: dict[str, int] = {}
        for p in paras:
            secs[p["section"]] = secs.get(p["section"], 0) + 1
        out.append(f"{len(paras)} paragraphs ({rec['withheld_paragraphs']} withheld by screen); "
                   "use --grep REGEX or --para LABEL")
        out += [f"  {k}: {v} paragraphs" for k, v in secs.items()]


def cmd_links(ctx, args, st, log, out, rec, call):
    if not args:
        raise Refused(f"usage: {rec['cmd']} WORK [--page N]")
    work = norm_id(args[0])
    page = 1
    if args[1:2] == ["--page"]:
        if len(args) != 3 or not args[2].isdigit() or not 1 <= int(args[2]) <= 20:
            raise Refused("--page takes a number from 1 to 20")
        page = int(args[2])
    if work in withheld_ids(log, st):
        raise Withheld()
    rec.update({"route": "R7", "page": page})
    h, abst, _ = search.abstract_text(call, work)
    if h is None:
        raise ToolError("work not found in Europe PMC")
    rec_ids = h.ids
    if set(rec_ids) & withheld_ids(log, st):
        withhold(ctx, st, list(rec_ids) + [work])
        raise Withheld()
    if screen_decision(h.title, html.unescape(re.sub(r"<[^>]+>", " ", abst or ""))) != "clear":
        withhold(ctx, st, list(rec_ids) + [work])
        rec.update({"withheld": True, "work": None, "hits": []})
        out.append("[withheld by screen]")
        return
    rec["work"] = work
    hits, total = search.epmc_links(call, work, rec["cmd"], page)
    mark_unlisted(ctx, log, rec, rec_ids)
    logged, dropped, lines = list_hits(ctx, log, hits, set(), st)
    rec.update({"n_total": total, "hits": logged, "dropped": dropped})
    out.append(_summary(rec["cmd"], total, hits, logged, dropped))
    out.extend(lines)


def cmd_quote(ctx, args, st, log, out, rec, call):
    if not args:
        raise Refused("usage: quote-check WORK 'exact quote' | quote-check WORK (reads quote.txt)")
    work = norm_id(args[0])
    quote = " ".join(args[1:]) if len(args) > 1 else text_file(ctx, "quote.txt", 1000)
    res = locate_quote(ctx, call, work, quote, withheld_ids(log, st))
    if res.get("withheld"):
        withhold(ctx, st, list(res.get("ids") or []) + [work])
        rec.update({"route": "quote", "work": None, "withheld": True, "result": {"status": "unverified"}})
        out.append(json.dumps({"status": "unverified", "why": "withheld by screen"}))
        return
    mark_unlisted(ctx, log, rec, res.get("ids") or [work])
    rec.update({"route": "quote", "work": work, "quote_sha256": hashlib.sha256(quote.encode("utf-8")).hexdigest(),
                "result": res})
    out.append(json.dumps({k: v for k, v in res.items() if k != "ids"}))


def cmd_receipt(ctx, args, st, log, out, rec, call):
    from . import m2
    f = ctx.work() / "receipt.json"
    if not f.exists():
        raise Refused("write receipt.json in your work folder first")
    try:
        receipt = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise Refused(f"receipt.json is not valid JSON: {e}")
    item = load_item(ctx)
    others = [read_log_of(ctx, a) for a in reads_of(ctx)] if ctx.role == "adjudicator" else []
    other_states = [read_state_of(a) for a in reads_of(ctx)] if ctx.role == "adjudicator" else []
    wh_all = withheld_ids(log, st)
    for ol, os_ in zip(others, other_states):
        wh_all |= withheld_ids(ol, os_)
    errors, final = m2.check_receipt(receipt, item, log, st, role=ctx.role, other_logs=others,
                                     other_states=other_states,
                                     quote_lookup=lambda w, q: locate_quote(ctx, call, w, q, wh_all))
    rec["errors"] = len(errors)
    if errors:
        out.append(f"{len(errors)} problem(s):")
        out += [f"  - {e}" for e in errors[:40]]
        return
    if rec["cmd"] == "receipt-check":
        out.append("ok: the receipt passes every check")
        return
    recog = st.get("recognition") or {}
    final.update({"audit": ctx.audit, "attempt": ctx.attempt, "attempt_key": ctx.k, "role": ctx.role, "item": ctx.item,
                  "item_sha256": item_sha256(ctx),
                  "recognition": {"recognised": recog.get("recognised"), "pointer_sha256": recog.get("pointer_sha256")}
                  if recog else None,
                  "synonyms": st.get("synonyms", {}),
                  "submitted": datetime.now(timezone.utc).isoformat()})
    d = config.DATA / "m2" / "receipts"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{ctx.k}.json").write_text(json.dumps(final, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    st["submitted"] = True
    out.append("submitted. Your task is complete; answer: submitted")


def reads_of(ctx: Ctx) -> list[str]:
    """The auditor attempt keys an adjudicator may read (from its token record)."""
    return list(search.resolve_token(ctx.token).get("reads") or [])


def read_state_of(key: str) -> dict:
    f = config.DATA / "m2" / "state" / f"{key}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def read_log_of(ctx: Ctx, audit: str) -> list[dict]:
    f = config.DATA / "m2" / "queries" / f"{audit}.jsonl"
    if not f.exists():
        return []
    return [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]


def cmd_receipts(ctx, args, st, log, out, rec, call):
    """The auditors' submitted receipts, for the adjudicator (protocol 8)."""
    for i, a in enumerate(reads_of(ctx), 1):
        f = config.DATA / "m2" / "receipts" / f"{a}.json"
        if not f.exists():
            out.append(f"== auditor {i}: no receipt")
            continue
        r = json.loads(f.read_text(encoding="utf-8"))
        keep = {k: r.get(k) for k in ("label", "ratings", "would_change_label", "stopped_by", "route_status", "effort")}
        out.append(f"== auditor {i}")
        out.append(json.dumps(keep, ensure_ascii=False, indent=1))


def task_fields(ctx: Ctx) -> dict:
    f = search.private_dir() / "tasks" / f"{ctx.token}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def texts_read(ctx: Ctx, call: Call, log: list[dict], st: dict) -> list[str]:
    """Title, abstract and screened full-text paragraphs of the source and of every work this token
    opened, for the copy check (protocol 4.3). Served from the run-wide cache. A full text that could
    not be fetched is asked for once per token, not again at every check (amendment A5): a text that
    was served to the writer is in the cache, so nothing it read is skipped."""
    ids = set(opened_ids(log, st))
    src = search.resolve_token(ctx.token).get("source")
    if src:
        ids.add(norm_id(src))
    wh = withheld_ids(log, st)
    texts: list[str] = []
    seen: set[str] = set()
    for w in sorted(ids - wh):
        if w in seen:
            continue
        try:
            h, abst, _ = search.abstract_text(call, w)
        except ToolError:
            continue
        if h is None or set(h.ids) & wh:
            continue
        seen |= set(h.ids)
        texts += [h.title or "", abst or ""]
        missing = st.setdefault("fulltext_missing", [])
        if set(h.ids) & set(missing):
            continue
        try:
            _, paras = search.fulltext(call, w)
        except ToolError:
            missing.extend(h.ids)
            continue
        texts += [p["text"] for p in screened_paras(paras) if not p["withheld"]]
    return texts


def cmd_item_check(ctx, args, st, log, out, rec, call):
    """Protocol 4.3-4.5 script checks on the writer's draft: format, targets, copy check against every
    text read, and, when the token names the source's versions, the data-input and reference checks."""
    from . import m2, m2items
    item = load_item(ctx)
    task = task_fields(ctx)
    errors = m2.check_written_item(item, task, texts_read(ctx, call, log, st) + (task.get("style_texts") or []))
    if task.get("keep"):                              # amendment A7: a restyled draft keeps its claim's core
        errors += m2items.keep_problems(item, task["keep"])
    tok = search.resolve_token(ctx.token)
    checks: dict = {}
    src_ids = set(tok.get("source_versions") or [])
    if src_ids and not errors:
        e1, checks["data_inputs"] = m2items.data_input_problems(call, item, src_ids, tok.get("source_first_public") or "")
        e2, checks["references"] = m2items.reference_problems(call, item, src_ids, bool(tok.get("shared_reference")))
        errors += e1 + e2
    rec["errors"] = len(errors)
    if errors:
        out.append(f"{len(errors)} problem(s):")
        out += [f"  - {e}" for e in errors[:40]]
        return
    if rec["cmd"] == "item-check":
        out.append("ok: the item passes the format checks")
        return
    d = search.private_dir() / "written"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{ctx.audit}.json").write_text(json.dumps(item, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    (d / f"{ctx.audit}.checks.json").write_text(json.dumps(checks, indent=1, sort_keys=True), encoding="utf-8")
    st["submitted"] = True
    out.append("submitted. Your task is complete; answer: submitted")


def cmd_lineage(ctx, args, st, log, out, rec, call):
    """Exact-match NCBI Taxonomy lineage of a scientific name (protocol 6.3): logged, not counted."""
    from . import m2draw
    name = " ".join(args).strip()
    if not name or len(name) > 120 or not re.fullmatch(r"[A-Za-z0-9 .()'-]+", name):
        raise Refused("usage: lineage 'Scientific name'")
    rec["name"] = name
    tid = m2draw.taxon_id(name, call)
    if not tid:
        rec["taxid"] = None
        out.append("no single exact NCBI Taxonomy match for that scientific name")
        return
    lin = m2draw.fetch_lineage(call, tid) or []
    rec.update({"taxid": tid, "lineage_taxids": [x["taxid"] for x in lin]})
    out.append(f"{name}: taxid {tid}")
    out.append("lineage: " + " > ".join(f"{x['name']} ({x['rank']})" for x in lin))


def cmd_gate(ctx, args, st, log, out, rec, call):
    """The checker's gate (protocol 4.5): the source must rate close against the written item."""
    from . import m2
    f = ctx.work() / "gate.json"
    if not f.exists():
        raise Refused("write gate.json in your work folder first")
    try:
        gate = json.loads(f.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise Refused(f"gate.json is not valid JSON: {e}")
    item = load_item(ctx)
    if not item.get("lineage"):                       # amendment A3: a draft has none until it is final
        item = dict(item, lineage=draft_lineage(item, call))
    source = search.resolve_token(ctx.token).get("source")
    wh = withheld_ids(log, st)
    errors = m2.check_gate(gate, item, source, log, st,
                           quote_lookup=lambda w, q: locate_quote(ctx, call, w, q, wh))
    rec["errors"] = len(errors)
    if errors:
        out.append(f"{len(errors)} problem(s):")
        out += [f"  - {e}" for e in errors[:40]]
        return
    if rec["cmd"] == "gate-check":
        out.append("ok: gate.json passes every check")
        return
    d = search.private_dir() / "gates"
    d.mkdir(parents=True, exist_ok=True)
    final = dict(gate, item=ctx.item, item_sha256=item_sha256(ctx), source=source, gate_check="passed",
                 submitted=datetime.now(timezone.utc).isoformat())
    (d / f"{ctx.k}.json").write_text(json.dumps(final, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    st["submitted"] = True
    out.append("submitted. Your task is complete; answer: submitted")


HANDLERS = {
    "whoami": cmd_whoami, "item": cmd_item, "plan": cmd_plan, "recognise": cmd_recognise,
    "synonyms": cmd_synonyms, "note": cmd_note, "concern": cmd_concern, "task": cmd_task,
    "skip-work": cmd_skip_work, "epmc": cmd_engine, "pubmed": cmd_engine, "s2": cmd_engine,
    "template": cmd_template, "accession": cmd_accession, "ref": cmd_ref, "open": cmd_open,
    "fulltext": cmd_fulltext, "citations": cmd_links, "references": cmd_links, "quote-check": cmd_quote,
    "receipt-check": cmd_receipt, "receipt-submit": cmd_receipt, "item-check": cmd_item_check,
    "item-submit": cmd_item_check, "receipts": cmd_receipts, "lineage": cmd_lineage,
    "gate-check": cmd_gate, "gate-submit": cmd_gate,
}
LOGGED = SEARCHING | {"recognise", "synonyms", "concern", "lineage", "receipt-check", "receipt-submit", "item-check",
                      "item-submit", "gate-check", "gate-submit"}


def run(token: str, argv: list[str]) -> tuple[int, list[str]]:
    out: list[str] = []
    try:
        ctx = load_ctx(token)
    except ToolError as e:
        return 1, [f"error: {e}"]
    if not argv:
        return 2, ["usage: --token T COMMAND [ARGS]"]
    cmd, args = argv[0], argv[1:]
    if cmd not in COMMANDS.get(ctx.role, set()):
        return 1, [f"error: command {cmd!r} is not available to your role ({', '.join(sorted(COMMANDS.get(ctx.role, set())))})"]
    if item_withdrawn(ctx) and cmd != "whoami":
        return 1, ["error: this item has been withdrawn. Stop now and answer: item_withdrawn"]
    ctx.work().mkdir(parents=True, exist_ok=True)
    with net._FileLock(config.STATE / "locks" / f"m2s-{ctx.k}.lock", timeout=LOCK_WAIT_S):
        st = read_state(ctx)
        st_before = json.loads(json.dumps(st))
        if st.get("submitted") and cmd not in ("whoami",):
            return 1, ["error: already submitted; your task is complete"]
        log = read_log(ctx)
        rec = {"cmd": cmd, "kind": KIND.get(cmd), "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")}
        call = ctx.new_call()
        rc = 0
        try:
            _need_order(ctx, cmd, args, st, log)
            _need_cap(ctx, cmd, args, log, st)
            HANDLERS[cmd](ctx, args, st, log, out, rec, call)
        except Refused as e:
            if isinstance(e, Withheld) and e.ids:      # matched under an alias: the alias is withheld too
                withhold(ctx, st, e.ids)
            rec.update({"refused": True, "error": str(e)})
            out.append(f"refused: {e}")
            rc = 1
        except (ToolError, net.NotAllowed) as e:
            rec["error"] = str(e)
            out.append(f"error: {e}")
            rc = 1
        except TimeoutError:
            if any(not q.get("cache") for q in call.requests):   # requests went out: a failed attempt
                rec["error"] = "time budget used up after requests were sent"
                out.append("error: this call ran out of time after sending requests; it counts as a failed attempt")
            else:                               # nothing sent (cache hits send nothing): busy, no effect
                rec.update({"error": "busy", "busy": True})
                out.append("busy: the shared connection is in use; wait a minute and run the same command again")
                st = st_before
            rc = 1
        # URLs stay in the fetch log only: a withheld work's identifier must not reach the query log
        rec["requests"] = [{k: v for k, v in q.items() if k != "url"} for q in call.requests]
        rec["status"] = call.requests[-1]["status"] if call.requests else 0
        if call.error and "error" not in rec:
            rec["error"] = call.error
        qid = None
        if cmd in LOGGED:
            qid = append_log(ctx, rec)
        write_state(ctx, st)
    head = f"[{ctx.audit} q{qid}]" if qid else f"[{ctx.audit}]"
    return rc, [head] + out


def main(argv: list[str]) -> int:
    """argv: ['--token', T, cmd, args...]. Output is scrubbed of the contact email."""
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    email = config.load_env().get("CONTACT_EMAIL") or None
    if len(argv) < 2 or argv[0] != "--token":
        print("usage: --token T COMMAND [ARGS]")
        return 2
    try:
        rc, lines = run(argv[1], argv[2:])
    except Exception as e:  # noqa: BLE001 - never show a traceback (it could hold a path or the email)
        try:
            d = config.STATE / "m2"
            d.mkdir(parents=True, exist_ok=True)
            with open(d / "tool-errors.log", "a", encoding="utf-8") as f:
                f.write(net.scrub_text(traceback.format_exc(), email) + "\n")
        except Exception:  # noqa: BLE001
            pass
        rc, lines = 1, [f"error: internal error ({type(e).__name__}); try again once, then report it"]
    print(net.scrub_text("\n".join(lines), email))
    return rc
