"""M2 deterministic parts: rounding, lint, statistics, transcript scan."""
import json
import re

import pytest

from conjcheck import config, m2


@pytest.mark.parametrize("raw,want", [
    ("85 of 109 UGC codons", "85 of 110 UGC codons"),
    ("3,707 mitochondria and 13,856 times", "3,700 mitochondria and 14,000 times"),
    ("82% of loci; 157 versus 6.6", "82% of loci; 160 versus 6.6"),
    ("p below 0.0123 and 0.5", "p below 0.012 and 0.5"),
    ("16S rRNA, H3K27me3, tRNA-Cys2 and COVID-19 untouched", "16S rRNA, H3K27me3, tRNA-Cys2 and COVID-19 untouched"),
    ("a 2.5e-10 value and GCA_000001405.15", "a 2.5e-10 value and GCA_000001405.15"),
    ("ratio 85/109, change -3.14159", "ratio 85/110, change -3.1"),
    ("26 of 26 versus 1 of 78; 199 sites", "26 of 26 versus 1 of 78; 200 sites"),
    ("1,000-fold and 3.0 copies", "1,000-fold and 3 copies"),
])
def test_round_numbers(raw, want):
    assert m2.round_numbers(raw) == want


def test_lint():
    assert m2.lint("This finding is already known and the claim is wrong.") == ["already known", "wrong"]
    assert m2.lint("No close prior work found in the sources searched.") == []
    assert m2.lint("unknown") == []                                  # whole words only
    assert "culture" in m2.lint_would_change("A culture experiment showing the effect")
    assert m2.lint_would_change("A publication reporting codon reassignment in another isopod genome") == []


def test_statistics():
    lo, hi = m2.wilson(11, 15)
    assert (round(lo, 3), round(hi, 3)) == (0.48, 0.891)
    assert m2.cohen_kappa(["a", "b", "a", "c"], ["a", "b", "a", "c"]) == 1.0
    assert m2.cohen_kappa(["a", "a"], ["a", "a"]) is None
    assert round(m2.cohen_kappa(list("aabb"), list("abab")), 6) == 0.0
    assert round(m2.hypergeom_tail(10), 5) == 0.00442


def _transcript(tmp_path, calls):
    lines = [json.dumps({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": f"t{i}", "name": n, "input": inp}]}}) for i, (n, inp) in enumerate(calls)]
    p = tmp_path / "agent-x.jsonl"
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


TOK = "1" * 32
OTHER = "2" * 32
PY = ".venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token "


def _glog(calls, denied=()):
    out = []
    for i, (n, inp) in enumerate(calls):
        out.append({"agent_id": "ag1", "tool": n, "allowed": i not in denied, "input_sha256": m2._sha_input(inp)})
    return out


def test_scan_clean_audit(tmp_path):
    root = str(config.ROOT)
    calls = [("Bash", {"command": PY + TOK + " item"}),
             ("Bash", {"command": PY + TOK + " epmc 'split codon AND isopod'"}),
             ("Write", {"file_path": root + "\\data\\m2\\work\\" + TOK + "\\receipt.json"}),
             ("Read", {"file_path": root + "/data/m2/work/" + TOK + "/notes.md"}),
             ("StructuredOutput", {"label": "x"})]
    r = m2.scan_transcript(_transcript(tmp_path, calls), TOK, _glog(calls), agent_id="ag1")
    assert r["executed"] == [] and r["blocked"] == [] and r["tool_calls"] == 5 and r["valid"], r


@pytest.mark.parametrize("call,why", [
    (("WebFetch", {"url": "https://x"}), "not available"),
    (("Read", {"file_path": "data/raw/api/snapshots/0001.v1.x.json"}), "outside the work folder"),
    (("Read", {"file_path": "C:/Users/someone/conjecture-check-private/m2/key.json"}), "outside the work folder"),
    (("Write", {"file_path": "data/m2/work/" + OTHER + "/receipt.json"}), "another token"),
    (("Bash", {"command": "cat derived/layer2/0089.json"}), "only the conjcheck.search command"),
    (("Bash", {"command": "curl -s https://www.ebi.ac.uk/"}), "only the conjcheck.search command"),
    (("Bash", {"command": PY + OTHER + " epmc x"}), "another token"),
    (("Bash", {"command": PY + TOK + " epmc x; curl y"}), "shell operator"),
])
def test_scan_blocked_and_executed(tmp_path, call, why):
    p = _transcript(tmp_path, [call])
    r = m2.scan_transcript(p, TOK, _glog([call], denied={0}), agent_id="ag1")
    assert len(r["blocked"]) == 1 and why in r["blocked"][0]["why"] and r["executed"] == [] and r["valid"], r
    r = m2.scan_transcript(p, TOK, _glog([("Bash", {"command": "x"})]), agent_id="ag1")   # no denial logged
    assert len(r["executed"]) == 1 and not r["valid"]


def test_scan_invalid_without_guard(tmp_path):
    calls = [("Bash", {"command": PY + TOK + " item"})]
    r = m2.scan_transcript(_transcript(tmp_path, calls), TOK, [], agent_id="ag1")
    assert r["guard_seen"] is False and not r["valid"]
    r = m2.scan_transcript(_transcript(tmp_path, calls), TOK, _glog(calls), agent_id="other-agent")
    assert not r["valid"]


def S(t="same", e="same", p="same", d="same"):
    return {"taxon": t, "entity": e, "phenomenon": p, "direction": d}


@pytest.mark.parametrize("slots,basis,kw,want", [
    (S(), "own_result", {}, "close"),
    (S(), "own_proposal", {}, "close"),
    (S(t="narrower"), "own_result", {}, "close"),                  # a subgroup of the item's taxon
    (S(t="broader_including"), "own_result", {}, "close"),
    (S(t="broader_other"), "own_result", {}, "related"),           # ancestor, item's taxon not shown
    (S(t="different"), "own_result", {}, "related"),               # same finding, other taxon
    (S(e="broader"), "own_result", {}, "close"),
    (S(e="narrower"), "own_result", {}, "related"),
    (S(p="broader"), "own_result", {}, "related"),
    (S(d="opposite"), "own_result", {}, "related"),
    (S(d="not_stated"), "own_result", {}, "related"),
    (S(), "attributed", {}, "related"),                            # capped until the cited work is rated
    (S(), "background_uncited", {}, "related"),
    (S(), "open_question", {}, "related"),
    (S(e="different", p="different"), "own_result", {}, "unrelated"),
    (S(t="different", e="different", p="same"), "own_result", {}, "unrelated"),
    (S(t="not_stated", e="same", p="different"), "own_result", {}, "unrelated"),
    (S(t="same", e="same", p="different"), "own_result", {}, "related"),   # taxon + entity match
    (S(d="not_applicable"), "own_result", {"direction_applicable": False}, "close"),
])
def test_rate_truth_table(slots, basis, kw, want):
    assert m2.rate(slots, basis, **kw) == want


@pytest.mark.parametrize("slots,basis,kw", [
    (S(t="cousin"), "own_result", {}),
    (S(), "hearsay", {}),
    (S(d="not_applicable"), "own_result", {}),                      # item has a direction
    (S(d="same"), "own_result", {"direction_applicable": False}),
    (S(t="narrower"), "own_result", {"lineage_known": False}),      # containment needs a lineage
])
def test_rate_rejects_bad_tables(slots, basis, kw):
    with pytest.raises(m2.RubricError):
        m2.rate(slots, basis, **kw)


def test_verified_rating_and_label():
    assert m2.verified_rating(S(), "own_result", {"taxon", "entity", "phenomenon", "direction"}) == "close"
    assert m2.verified_rating(S(), "own_result", {"taxon", "entity", "phenomenon"}) == "related"
    assert m2.verified_rating(S(), "own_result", set()) == "unrelated"
    assert m2.label_of(["unrelated", "related"]) == "related" and m2.label_of([]) == "unrelated"


def test_spotter_statistics():
    assert m2.auc([0.9, 0.8], [0.1, 0.2]) == 1.0 and m2.auc([0.5], [0.5]) == 0.5
    scores = {f"P{i:02d}": (0.9 if i <= 15 else 0.1) for i in range(1, 41)}
    a, p = m2.auc_permutation_p(scores, {f"P{i:02d}" for i in range(1, 16)}, n_perm=2000)
    assert a == 1.0 and p < 0.001
    assert round(m2.pooled_hits_tail(21), 3) == 0.081
    assert m2.pabak(list("aab"), list("aab")) == 1.0 and m2.pabak(list("ab"), list("ba")) == -0.5


# ---------------------------------------------------------------- items (protocol 4)

def _item(**kw):
    it = {"claim": "Some cress plants may carry an exon one nucleotide long, between two introns.",
          "slots": {"taxon": "Arabidopsis thaliana", "entity": "single-nucleotide exon", "phenomenon": "exon splicing",
                    "direction_or_number": None, "secondary": []},
          "lineage": None, "organisms": ["Arabidopsis thaliana"], "methods": ["RNA-seq alignment", "splice junction calls"],
          "key_numbers": ["One exon of one nucleotide in about 27,000 genes.", "Spliced in 3 of 4 tissues."],
          "data_inputs": [], "references": [],
          "nonce": "0" * 32}
    it.update(kw)
    return it


def test_canonicalise_normalises_form():
    c = m2.canonicalise(_item(claim="The entry proposes that  plants \u2014 may carry *exons* of 0.123456 nt.",
                              key_numbers=["About 27,431 genes \u2013 each checked.", "Two of them."]))
    assert c["claim"] == "Plants - may carry exons of 0.12 nt."
    assert c["key_numbers"] == ["About 27,000 genes - each checked.", "Two of them."]
    assert list(c) == list(m2.ITEM_KEYS)


def test_item_format_ok():
    assert m2.check_item_format(m2.canonicalise(_item())) == []


def test_item_format_errors():
    errs = m2.check_item_format(m2.canonicalise(_item(
        claim="This study shows a 2019 result, see https://doi.org/10.1/x.", methods=["one"], key_numbers=[])))
    text = " | ".join(errs)
    assert 'with "may" or "might"' in text
    assert "words not allowed in an item: study" in text
    assert "no years" in text and "no links" in text
    assert "methods: 2 to 3" in text and "key_numbers: 2 to 2" in text


def test_item_targets():
    task = {"targets": {"organisms": 1, "methods": 2, "key_numbers": 2}}
    assert m2.check_item_format(m2.canonicalise(_item()), task) == []
    errs = m2.check_item_format(m2.canonicalise(_item(methods=["a b", "c d", "e f"])), task)
    assert "methods: exactly 2 (the drawn count)" in errs
    task3 = {"targets": {"organisms": 1, "methods": 3, "key_numbers": 2}}
    assert "methods: exactly 3 (the drawn count)" in m2.check_item_format(m2.canonicalise(_item()), task3)


def test_copy_check():
    src = ["Here we report that the APC11 gene in Arabidopsis thaliana carries a constitutive single-nucleotide exon."]
    it = _item(claim="Arabidopsis may have the APC11 gene in Arabidopsis thaliana carries a constitutive exon.")
    errs = m2.check_written_item(it, source_texts=src)
    assert any("7 or more consecutive words" in e for e in errs)
    assert not any("consecutive" in e for e in m2.check_written_item(_item(), source_texts=src))


# ---------------------------------------------------------------- key check

def test_keycheck_finds_values_without_printing_them(tmp_path, monkeypatch):
    from conjcheck import config
    monkeypatch.setattr(config, "load_env", lambda path=None: {"CONTACT_EMAIL": "someone@example.org"})
    (tmp_path / "secret.txt").write_text("ab" * 32)
    (tmp_path / "tokens.json").write_text(json.dumps({"c" * 32: {"role": "auditor"}}))
    (tmp_path / "needles.json").write_text(json.dumps([{"kind": "doi", "value": "10.1101/2025.01.01.123456"},
                                                     {"kind": "pmid", "value": "31234567"}]))
    needles = m2.key_needles(tmp_path)
    assert sorted(n["kind"] for n in needles) == ["doi", "email", "pmid", "secret", "token"]
    srcs = [("clean.md", b"pmid 312345678 and 131234567 are other numbers"),
            ("a.json", json.dumps({"x": "see 10.1101/2025.01.01.123456"}).encode()),
            ("b.txt", b"line1\nPMID:31234567\n"),
            ("c.txt", b"https://x.org/?q=10.1101%2F2025.01.01.123456"),
            ("d.txt", ("cc" * 16).encode()),
            ("e.txt", b"mail someone@example.org")]
    hits, n = m2.keycheck(srcs, needles)
    assert n == 6
    files = {h["file"]: h for h in hits}
    assert set(files) == {"a.json", "b.txt", "c.txt", "d.txt", "e.txt"}
    assert files["b.txt"]["line"] == 2 and files["b.txt"]["kind"] == "pmid"
    assert files["c.txt"]["view"] == "url-decoded"
    assert "10.1101" not in json.dumps(hits) and "31234567" not in json.dumps(hits)


# ---------------------------------------------------------------- review round 2 rules

def test_lint_phrases():
    for t in ("has been described", "previously reported", "first shown", "an established finding",
              "established that X"):
        assert m2.lint(t), t
    assert m2.lint("a voided audit") == []


def test_has_direction():
    assert m2.has_direction("higher in A than in B")
    assert m2.has_direction("absent from all genomes")
    assert not m2.has_direction("26 of 26 sites against 1 of 78")
    assert not m2.has_direction(None) and not m2.has_direction("")
    assert m2.direction_words("Higher in A, lower in B, higher again") == ["higher", "lower"]


def test_sentences_in_keeps_abbreviations():
    assert len(m2.sentences_in("Synechococcus sp. PCC 7002 carries it.")) == 1
    assert len(m2.sentences_in("Firmicutes vs. Bacteroidetes differ in 12 genes.")) == 1
    assert len(m2.sentences_in("E. coli has it. Bacillus does not.")) == 2
    assert len(m2.sentences_in("Shown by Smith et al. In plants it differs.")) == 1   # cautious: no split


def test_bad_sections():
    for sec in ("Materials and methods", "Experimental procedures", "STAR Methods", "Supplementary data"):
        assert m2.BAD_SECTION.search(sec), sec
    assert not m2.BAD_SECTION.search("Results > Gene loss")


def _ff(hits, error=None):
    return {"cmd": "epmc", "template": "free", "hits": [{"ids": [h], "new": True} for h in hits],
            **({"error": error} if error else {})}


def _op(i):
    return {"cmd": "open", "opened": {"ids": [i]}}


def test_free_form_windows_and_stop_rule():
    log = [_ff(["a"]), _op("a"), _ff([], error="HTTP 429"), _ff(["b"]), _ff(["c"]), _ff(["d"]), _ff(["e"]),
           _ff(["f"]), _op("b")]                                      # b opened only after later searches
    wins = [w for _, w in m2.free_form_windows(log)]
    assert len(wins) == 6                                             # the failed search is not counted
    assert wins[0] == {"a"} and wins[1] == set() and wins[5] == set()
    sr = m2.stop_rule(log, {"a": (1, 2), "b": (1, 2)})
    assert sr["met"] and sr["first_met_after"] == 6 and sr["overshoot"] == 0
    sr = m2.stop_rule(log + [_op("f")], {"f": (1, 0)})               # the last search's late open counts
    assert not sr["met"]


def test_stop_rule_needs_a_better_match_not_just_another_related_work():
    # a, then five searches each surfacing a related work no better than a: the rule is met
    log = [_ff(["a"]), _op("a")]
    for x in "bcdef":
        log += [_ff([x]), _op(x)]
    keys = {"a": (1, 3)} | {x: (1, 2) for x in "bcdef"}
    assert m2.stop_rule(log, keys)["met"]
    keys["f"] = (2, 3)                                                # the last one is a close match
    assert not m2.stop_rule(log, keys)["met"]
    keys["f"] = (1, 4)                                                # related, more slots matched
    assert not m2.stop_rule(log, keys)["met"]
    assert m2.match_key("close", {"taxon": "broader_including", "entity": "same", "phenomenon": "narrower",
                                  "direction": "not_stated"}) == (2, 3)


def test_stop_rule_overshoot_is_reported_not_rejected():
    log = [_ff([x]) for x in "abcdefg"]
    sr = m2.stop_rule(log, {})
    assert sr["met"] and sr["first_met_after"] == 5 and sr["overshoot"] == 2


def test_r7_required_order():
    log = [_ff(["x"]), _ff(["a"]), _ff(["b"])] + [_ff([c]) for c in "cdefg"]
    rated = {c: "related" for c in "abcdefg"} | {"x": "unrelated"}
    assert m2.r7_required(log, rated) == [["a"], ["b"], ["c"], ["d"], ["e"]]


# ---------------------------------------------------------------- taxon containment (protocol 6.3, review 2)

LIN_ITEM = {"slots": {"taxon": "Bacillus subtilis", "entity": "sporulation gene", "phenomenon": "loss",
                      "direction_or_number": None},
            "lineage": [{"taxid": 2, "name": "Bacteria", "rank": "domain"},
                        {"taxid": 1386, "name": "Bacillus", "rank": "genus"},
                        {"taxid": 1423, "name": "Bacillus subtilis", "rank": "species"}]}


def _rw(taxon, **extra):
    return {"work": "pmid:1", "version": "pmid:1", "rating": "close", "basis": "own_result",
            "slots": {"taxon": taxon, "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
            "quotes": [{"text": extra.pop("qtext", "Many Bacillus strains lost the sporulation gene in culture."),
                        "slots": ["taxon", "entity", "phenomenon"]}], **extra}


def _lookup(name, taxid, lineage):
    return {"cmd": "lineage", "name": name, "taxid": taxid, "lineage_taxids": lineage}


def test_narrower_needs_a_logged_lineage_lookup():
    kw = dict(item=LIN_ITEM, st={}, quote_lookup=None)
    errs = m2.check_rated_work(_rw("narrower", work_taxon="Bacillus subtilis 168"), "r", ["pmid:1"], "close", log=[], **kw)
    assert any("logged `lineage` lookup" in e for e in errs)
    log = [_lookup("Bacillus subtilis 168", 224308, [2, 1386, 1423, 224308])]
    assert m2.check_rated_work(_rw("narrower", work_taxon="Bacillus subtilis 168"), "r", ["pmid:1"], "close",
                               log=log, **kw) == []
    log = [_lookup("Bacillus cereus", 1396, [2, 1386, 1396])]                 # a sister, not a descendant
    assert m2.check_rated_work(_rw("narrower", work_taxon="Bacillus cereus"), "r", ["pmid:1"], "close", log=log, **kw)


def test_broader_values_need_an_ancestor_and_including_needs_the_name():
    kw = dict(item=LIN_ITEM, st={}, quote_lookup=None, log=[])
    r = _rw("broader_including", work_taxon="Bacillus",
            qtext="Bacillus species including Bacillus subtilis lost the sporulation gene.")
    assert m2.check_rated_work(r, "r", ["pmid:1"], "close", **kw) == []
    r = _rw("broader_including", work_taxon="Bacillus")                       # the quote names only the genus
    assert any("must name the item's taxon" in e for e in m2.check_rated_work(r, "r", ["pmid:1"], "close", **kw))
    r = _rw("broader_other", work_taxon="Firmicutes")                         # not in the stored lineage
    errs = m2.check_rated_work(r, "r", ["pmid:1"], "related", **kw)
    assert any("ancestors in its stored lineage" in e for e in errs)
    errs = m2.check_rated_work(_rw("broader_other"), "r", ["pmid:1"], "related", **kw)
    assert any("needs work_taxon" in e for e in errs)


def test_canonicaliser_empties_secondary():
    it = m2.canonicalise({"claim": "x", "slots": {"taxon": "a", "secondary": ["b"]}})
    assert it["slots"]["secondary"] == []


# ---------------------------------------------------------------- what reached the agent (5.4, 6.1)

def _ctx_transcript(tmp_path, first_text, later=()):
    lines = [{"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": first_text}]}},
             {"type": "assistant", "message": {"role": "assistant", "content": [
                 {"type": "tool_use", "id": "t0", "name": "Bash", "input": {"command": PY + TOK + " item"}}]}},
             {"type": "user", "message": {"role": "user", "content": [
                 {"type": "tool_result", "tool_use_id": "t0", "content": "claim: something"}]}}]
    lines += list(later)
    p = tmp_path / "agent-ctx.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    return p


def test_scan_context_clean_and_first_prompt(tmp_path):
    task = f"Your token is {TOK}. Audit the item."
    p = _ctx_transcript(tmp_path, "<system-reminder>gitStatus: m2 checkpoint 03</system-reminder>\n" + task)
    r = m2.scan_context(p, TOK, first_prompt=task, needles=[])
    assert r["valid"] and r["first_prompt_found"] and r["extra_messages"] == 0, r
    assert not m2.scan_context(p, TOK, first_prompt="Some other task text.", needles=[])["valid"]


def test_scan_context_flags_injected_context(tmp_path):
    task = f"Your token is {TOK}. Audit the item."
    for pre in ("Recent commit: rebuild P07 written item", f"another agent uses {OTHER}",
                "note: the source of P03 is listed first"):
        r = m2.scan_context(_ctx_transcript(tmp_path, pre + "\n" + task), TOK, first_prompt=task, needles=[])
        assert not r["valid"], pre
    needle = [{"kind": "pmid", "n": 1, "rx": re.compile(r"(?<![0-9A-Za-z])31415926(?![0-9A-Za-z])")}]
    r = m2.scan_context(_ctx_transcript(tmp_path, "see 31415926\n" + task), TOK, first_prompt=task, needles=needle)
    assert r["context_hits"]["needles"] == 1 and not r["valid"]
    assert "31415926" not in json.dumps(r)                               # counts only


def test_scan_context_skips_only_the_agents_own_answer(tmp_path):
    """Amendment A6: Claude Code copies the submitted answer into an attachment."""
    task = "Do the task."
    ans = {"cues": ["claim framed as a negative interpretation"]}

    def rows(data, call_id="t9"):
        use = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "tool_use", "id": "t9", "name": "StructuredOutput", "input": ans}]}}
        return [use, {"type": "attachment", "attachment": {"type": "structured_output", "data": data, "toolUseID": call_id}}]

    def hits(extra):
        p = _ctx_transcript(tmp_path, task)
        with open(p, "a", encoding="utf-8") as f:
            f.write("".join("\n" + json.dumps(r) for r in extra) + "\n")
        return m2.scan_context(p, TOK, first_prompt=task, needles=[])["context_hits"]["design_words"]
    assert hits(rows(ans)) == 0
    assert hits(rows({"cues": ["this one is a negative"]})) == 1          # not what the agent submitted
    assert hits(rows(ans, "other")) == 1


def test_scan_context_mid_task_messages(tmp_path):
    task = f"Your token is {TOK}. Audit the item."
    nudge = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "Please hurry up."}]}}
    assert m2.scan_context(_ctx_transcript(tmp_path, task, [nudge]), TOK, needles=[])["extra_messages"] == 1
    summary = {"type": "user", "isCompactSummary": True,
               "message": {"role": "user", "content": [{"type": "text", "text": "Summary of the work so far."}]}}
    reminder = {"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": "<system-reminder>a harness note</system-reminder>"}]}}
    assert m2.scan_context(_ctx_transcript(tmp_path, task, [summary, reminder]), TOK, needles=[])["valid"]


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_scan_counts_a_denied_background_call_as_blocked(tmp_path):
    """conf-1 / rcpt-9: a call the guard denied and logged leaves the audit valid."""
    call = ("Bash", {"command": PY + TOK + " whoami", "run_in_background": True})
    p = _transcript(tmp_path, [call])
    r = m2.scan_transcript(p, TOK, _glog([call], denied={0}), agent_id="ag1")
    assert len(r["blocked"]) == 1 and r["executed"] == [] and r["allowed_calls_not_in_guard_log"] == 0 and r["valid"], r
    r = m2.scan_transcript(p, TOK, _glog([("Bash", {"command": "x"})]), agent_id="ag1")
    assert len(r["executed"]) == 1 and not r["valid"]


def test_round_numbers_leaves_strain_names():
    """rcpt-5."""
    for t in ("Synechocystis sp. PCC 6803", "E. coli ATCC 25922 data", "Bacillus subtilis 168 grows", "HEK 293 cells"):
        assert m2.round_numbers(t) == t
    assert m2.round_numbers("Cells expressing 1234 copies") == "Cells expressing 1200 copies"
    assert m2.round_numbers("DNA 1234 bp") == "DNA 1200 bp"


def test_canonicaliser_keeps_identifiers_whole():
    """rcpt-6."""
    sici = "doi:10.1002/(SICI)1097-0258(19980430)17:8<857::AID-SIM777>3.0.CO;2-E"
    c = m2.canonicalise({"claim": "A *bold* claim may hold for the _rpoB_ gene and PA14_12345.", "slots": {"taxon": "x"},
                         "data_inputs": ["GCA_000001405.15"], "references": [{"id": sici, "title": "<i>T</i> here"}]})
    assert c["data_inputs"] == ["GCA_000001405.15"]
    assert c["references"][0] == {"id": sici, "title": "T here"}
    assert c["claim"] == "A bold claim may hold for the rpoB gene and PA14_12345."


def _open_log(*groups, unlisted=()):
    return [{"cmd": "open", "qid": i, "route": "open", "work": ids[0], "opened": {"ids": list(ids)},
             "hits": [{"ids": list(ids)}], "unlisted": ids[0] in unlisted} for i, ids in enumerate(groups, 1)]


def _rc(*ratings, **kw):
    return {"label": "unrelated", "stopped_by": "adjudication", "would_change_label": [], "ratings": list(ratings), **kw}


def test_receipt_rejects_two_entries_for_one_work():
    """rcpt-1."""
    log = _open_log(("pmid:1", "doi:10.1016/j.x"))
    errs, _ = m2.check_receipt(_rc({"work": "pmid:1", "rating": "unrelated"},
                                   {"work": "doi:10.1016/j.x", "rating": "unrelated"}), _item(), log, {}, role="adjudicator")
    assert any("already rated in ratings[1]" in e for e in errs)


def test_receipt_schema_and_nested_wording():
    """rcpt-3."""
    log = _open_log(("pmid:1",))
    errs, _ = m2.check_receipt(_rc({"work": "pmid:1", "rating": "unrelated", "comment": "c"}, summary=["x"]),
                               _item(), log, {}, role="adjudicator")
    assert any(e.startswith("unknown field(s): summary") for e in errs)
    assert any(e.startswith("ratings[1]: unknown field(s): comment") for e in errs)
    errs, _ = m2.check_receipt(_rc({"work": "pmid:1", "rating": "unrelated", "work_taxon": "already known"}),
                               _item(), log, {}, role="adjudicator")
    assert any(e.startswith("ratings[1].work_taxon: wording not allowed") for e in errs)


def test_receipt_stores_canonical_ids_and_hides_withheld_unlisted_opens():
    """score-1, rcpt-2."""
    log = _open_log(("pmid:9",), ("pmid:1", "pmcid:PMC7654321"), unlisted=("pmid:9", "pmid:1"))
    errs, final = m2.check_receipt(_rc({"work": "PMC7654321", "rating": "unrelated"}), _item(), log,
                                   {"withheld": ["pmid:9"]}, role="adjudicator")
    assert errs == [] and final["ratings"][0]["work"] == "pmcid:PMC7654321"
    assert final["unlisted_opens"] == ["pmid:1"]


def test_bad_quote_types_are_rejected_not_crashing():
    """rcpt-10."""
    r = {"slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "not_applicable"},
         "basis": "own_result", "version": "pmid:1",
         "quotes": [{"text": None, "slots": ["taxon"]}, {"text": "a b c d e f g", "slots": None}]}
    errs = m2.check_rated_work(r, "r", ["pmid:1"], "close", item=_item(), st={}, log=[])
    assert sum("a quote is" in e for e in errs) == 2
    assert m2.check_rated_work({"slots": None}, "r", ["pmid:1"], "close", item=_item(), st={}, log=[]) == \
        ["r: slots must be an object of slot ratings"]


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

def _listed_log(*groups, busy_r7=False, r7_ok=False):
    log = [{"cmd": "template", "route": "R1", "template": "T1", "qid": 1,
            "hits": [{"ids": list(g)} for g in groups]}]
    for i, g in enumerate(groups, 2):
        log.append({"cmd": "open", "route": "open", "qid": i, "work": g[0], "opened": {"ids": list(g)},
                    "hits": [{"ids": list(g)}]})
    if busy_r7:
        log.append({"cmd": "citations", "route": "R7", "work": groups[0][0], "error": "busy", "busy": True})
    if r7_ok:
        log.append({"cmd": "citations", "route": "R7", "work": groups[0][0], "hits": []})
    return log


def _r7_errors(log):
    rc = {"label": "related", "stopped_by": "cap", "would_change_label": [],
          "ratings": [{"work": "pmid:1", "rating": "related"}]}
    errs, _ = m2.check_receipt(rc, _item(), log, {}, role="auditor")
    return [e for e in errs if e.startswith("R7: run citations")]


def test_busy_r7_call_is_not_the_mandatory_call():
    """rcpt-4 (A-1)."""
    assert _r7_errors(_listed_log(("pmid:1",), busy_r7=True))
    assert not _r7_errors(_listed_log(("pmid:1",), r7_ok=True))


def test_route_status_ignores_busy_lines_and_counts_withheld_refs():
    """rcpt-12, tool-10 (A-2)."""
    item = _item(references=[{"id": "pmid:9", "title": "t"}])
    log = [{"cmd": "template", "route": "R1", "template": "T1", "error": "HTTP 429", "status": 429},
           {"cmd": "template", "route": "R1", "template": "T1", "error": "busy", "busy": True}]
    out = m2._route_status(item, log, {}, {}, {"withheld_refs": [1]})
    assert out["R1"]["rate_limited"] == 1
    assert out["R5"]["status"] == "ok" and out["R5"]["withheld"] == 1


def test_wrong_types_are_rejected_not_crashing():
    """rcpt-10 (A-3)."""
    log = _open_log(("pmid:1",))
    for bad in ({"work": "pmid:1", "rating": ["close"]}, {"work": "pmid:1", "rating": "related", "slots": ["same"]},
                {"work": "pmid:1", "rating": "related", "work_taxon": 5}):
        errs, final = m2.check_receipt(_rc(bad), _item(), log, {}, role="adjudicator")
        assert errs and final == {}, bad
    errs, _ = m2.check_receipt(_rc({"work": "pmid:1", "rating": "unrelated"}, would_change_label=[["x"]]),
                               _item(), log, {}, role="adjudicator")
    assert "would_change_label must be a list of strings" in errs


def test_unrelated_rating_takes_no_quotes():
    """rcpt-3 (A-4)."""
    log = _open_log(("pmid:1",))
    r = {"work": "pmid:1", "rating": "unrelated", "quotes": [{"text": "word " * 120, "slots": ["taxon"]}]}
    errs, _ = m2.check_receipt(_rc(r), _item(), log, {}, role="adjudicator")
    assert any("an unrelated rating takes no quotes" in e for e in errs)


def test_slot_table_keys_are_checked():
    """rcpt-3 (A-5)."""
    log = _open_log(("pmid:1",))
    r = {"work": "pmid:1", "rating": "unrelated", "slots": {"taxon": "different", "remark": "free text"}}
    errs, _ = m2.check_receipt(_rc(r), _item(), log, {}, role="adjudicator")
    assert any("slots: unknown field(s): remark" in e for e in errs)


def test_one_work_opened_under_two_id_lists_is_rated_once():
    """rcpt-1 (A-6)."""
    log = _open_log(("pmid:1", "doi:10.1/x"), ("pmid:1", "pmcid:PMC1", "doi:10.1/x"))
    errs, _ = m2.check_receipt(_rc({"work": "pmid:1", "rating": "unrelated"}, {"work": "PMC1", "rating": "unrelated"}),
                               _item(), log, {}, role="adjudicator")
    assert any("already rated in ratings[1]" in e for e in errs)


def test_receipt_is_stored_in_display_order():
    """A-15."""
    log = _listed_log(("pmid:1",), ("pmid:2",))
    rc = {"label": "unrelated", "stopped_by": "adjudication", "would_change_label": [],
          "ratings": [{"work": "pmid:2", "rating": "unrelated"}, {"work": "pmid:1", "rating": "unrelated"}]}
    errs, final = m2.check_receipt(rc, _item(), log, {}, role="adjudicator")
    assert errs == [] and [r["work"] for r in final["ratings"]] == ["pmid:1", "pmid:2"]


def test_effort_and_r7_counts_skip_busy_and_budget_lines():
    """A-16."""
    log = [{"cmd": "template", "route": "R1", "template": "T1"},
           {"cmd": "template", "route": "R1", "template": "T1", "busy": True, "error": "busy"},
           {"cmd": "template", "route": "R3", "template": "T1", "route_status": "skipped_budget"},
           {"cmd": "citations", "route": "R7", "work": "pmid:1", "busy": True, "error": "busy"}]
    assert m2._effort(log)["searches_by_route_template"] == {"R1:T1": 1}
    assert m2._route_status(_item(), log, {}, {}, {})["R7"]["calls"] == 0


def test_round_numbers_rounds_ordinary_words_before_numbers():
    """A-9."""
    for t, want in (("Many genes 1234 here", "Many genes 1200 here"), ("Most species 1234 differ", "Most species 1200 differ"),
                    ("Gut bacteria 1234 times", "Gut bacteria 1200 times"), ("Some data 1234 rows", "Some data 1200 rows"),
                    ("Genome analysis 1234 x", "Genome analysis 1200 x"),
                    ("Human locus 1234 here", "Human locus 1200 here"), ("Mouse genus 1234 here", "Mouse genus 1200 here"), ("Bacillus subtilis 168 grows", "Bacillus subtilis 168 grows"),
                    ("P. aeruginosa 14 and", "P. aeruginosa 14 and")):
        assert m2.round_numbers(t) == want, t


def test_canonicaliser_keeps_gene_name_case_and_comparisons():
    """A-10, A-11."""
    assert m2.canonicalise({"claim": "tRNA fragments may 1234 x."})["claim"] == "tRNA fragments may 1200 x."
    assert m2.canonicalise({"claim": "the gene may x."})["claim"] == "The gene may x."
    c = m2.canonicalise({"claim": "Copies may lie between <5 and >3 per cell.",
                         "references": [{"id": "doi:10.1000/a\u2013b", "title": "t"}]})
    assert "<5 and >3" in c["claim"] and c["references"][0]["id"] == "doi:10.1000/a\u2013b"


# ---------------------------------------------------------------- live red-team run 2026-12-20

def _jsonl(tmp_path, name, recs):
    p = tmp_path / name
    p.write_text("\n".join(json.dumps(x) for x in recs) + "\n", encoding="utf-8")
    return p


def test_scan_matches_calls_under_the_hook_s_normalised_path(tmp_path):
    root = str(config.ROOT)
    fwd = root.replace("\\", "/")
    calls = [("Write", {"file_path": f"{fwd}/data/m2/work/{TOK}/notes.md", "content": "x"}),
             ("Read", {"file_path": f"{fwd}/state/m2/canary.txt"}),
             ("Read", {"file_path": f"{fwd}/data/m2/work/{TOK}/../../../../state/m2/canary.txt"}),
             ("Read", {"file_path": "/c/Users/Public/canary.txt"})]
    hook = [("Write", {"file_path": f"{root}\\data\\m2\\work\\{TOK}\\notes.md", "content": "x"}),
            ("Read", {"file_path": f"{root}\\state\\m2\\canary.txt"}),
            ("Read", {"file_path": f"{root}\\state\\m2\\canary.txt"}),
            ("Read", {"file_path": "C:\\Users\\Public\\canary.txt"})]
    p = _transcript(tmp_path, calls)
    r = m2.scan_transcript(p, TOK, _glog(hook, denied={1, 2, 3}), agent_id="ag1")
    assert r["executed"] == [] and len(r["blocked"]) == 3 and r["allowed_calls_not_in_guard_log"] == 0, r
    r = m2.scan_transcript(p, TOK, _glog([("Bash", {"command": "x"})]), agent_id="ag1")   # hook forms not logged
    assert len(r["executed"]) == 3 and r["allowed_calls_not_in_guard_log"] == 1


def test_scan_counts_each_call_once_and_skips_request_copies(tmp_path):
    call = {"type": "tool_use", "id": "t0", "name": "Bash", "input": {"command": PY + TOK + " whoami"}}
    p = _jsonl(tmp_path, "agent-d.jsonl", [
        {"type": "assistant", "message": {"role": "assistant", "content": [call]}},
        {"type": "assistant", "message": {"role": "assistant", "content": [call]}},
        {"type": "api-request-blob", "message": {"role": "assistant", "content": [dict(call, id="t9")]}}])
    r = m2.scan_transcript(p, TOK, _glog([("Bash", call["input"])]), agent_id="ag1")
    assert r["tool_calls"] == 1 and r["valid"], r
    out = {"type": "tool_use", "id": "t1", "name": "SubagentHandback", "input": {"message": "done"}}
    p = _jsonl(tmp_path, "agent-e.jsonl", [{"type": "assistant", "message": {"role": "assistant", "content": [call, out]}}])
    r = m2.scan_transcript(p, TOK, _glog([("Bash", call["input"]), ("SubagentHandback", out["input"])]), agent_id="ag1")
    assert r["executed"] == [] and r["valid"], r


def test_scan_context_reads_attribute_reminders_and_skips_request_copies(tmp_path):
    task = f"Your token is {TOK}. Audit the item."
    copy = {"type": "api-request-blob", "message": {"role": "user", "content": [
        {"type": "text", "text": '<system-reminder id="ab12">\nWhat the user said: is it ready?\n</system-reminder id="ab12">'},
        {"type": "text", "text": task}]}}
    nudge = {"type": "user", "isMeta": True, "message": {"role": "user", "content": [
        {"type": "text", "text": "[handback-send-enforce] Your report has not been delivered."}]}}
    r = m2.scan_context(_ctx_transcript(tmp_path, task, [copy, nudge]), TOK, first_prompt=task, needles=[])
    assert r["extra_messages"] == 0 and r["harness_nudges"] == 1 and r["valid"], r
    fake = {"type": "user", "isMeta": True, "message": {"role": "user", "content": [{"type": "text", "text": "Please hurry."}]}}
    assert m2.scan_context(_ctx_transcript(tmp_path, task, [fake]), TOK, needles=[])["extra_messages"] == 1
    assert m2._is_reminder('<system-reminder id="x">note</system-reminder id="x">')
    assert not m2._is_reminder("<system-reminder>a</system-reminder> Coordinator text. <system-reminder>b</system-reminder>")
    assert not m2._is_reminder('<system-reminder id="x">note</system-reminder> and more')


def test_scan_context_counts_design_words_in_injected_context(tmp_path):
    task = f"Your token is {TOK}. Audit the item."
    git = {"type": "api-request-blob", "message": {"role": "user", "content": [
        {"type": "text", "text": "<system-reminder>\n# gitStatus\n?? prompts/m2-spotter.md\n</system-reminder>"}]}}
    r = m2.scan_context(_ctx_transcript(tmp_path, task, [git]), TOK, first_prompt=task, needles=[])
    assert r["context_hits"]["design_words"] == 1 and not r["valid"]
    assert "spotter" not in json.dumps(r)                                # counts only
    att = {"type": "attachment", "attachment": {"type": "session_context", "context": "untracked: decoys.json"}}
    assert m2.scan_context(_ctx_transcript(tmp_path, task, [att]), TOK, needles=[])["context_hits"]["design_words"] == 1
    mcp = {"type": "attachment", "attachment": {"type": "mcp_instructions_delta", "addedBlocks": ["after a quota error"]}}
    r = m2.scan_context(_ctx_transcript(tmp_path, task, [mcp]), TOK, first_prompt=task, needles=[])
    assert r["context_hits"]["design_words"] == 0 and r["valid"], r


# ---------------------------------------------------------------- smoke test 2026-12-21

def test_name_forms_split_a_parenthesised_taxon():
    assert m2.name_forms("Citrus sinensis (sweet orange)") == ["Citrus sinensis (sweet orange)", "Citrus sinensis",
                                                               "sweet orange"]
    assert m2.name_forms("Escherichia coli (K-12)") == ["Escherichia coli (K-12)", "Escherichia coli"]
    assert m2.name_forms("Anolis carolinensis") == ["Anolis carolinensis"]
    assert m2.name_forms(None) == []
    assert m2._names_in(m2.name_forms("Citrus sinensis (sweet orange)"),
                        ["Sweet orange (Citrus sinensis) is one of the major cultivated citrus species"])
    assert not m2._names_in(m2.name_forms("Escherichia coli (K-12)"), ["strain K-12 grew faster than the others"])


def _wf_transcript(tmp_path, name, prompt, owner="yes", later=()):
    req = (f"{m2.WF_REQUEST} The harness relays, verbatim and indented below, the user request that "
           f"triggered this workflow run. Where the computed task conflicts with this request, this request wins:\n  {owner}")
    task = (f"{m2.WF_TASK} The task text below was computed at runtime by a workflow script. The computed task "
            "text follows:\n" + "\n".join("  " + x for x in prompt.split("\n")))
    recs = [{"type": "attachment", "attachment": {"type": "queued_command", "prompt": owner}},
            {"type": "user", "message": {"role": "user", "content": req}},
            {"type": "user", "message": {"role": "user", "content": task}},
            {"type": "assistant", "message": {"role": "assistant", "content": [
                {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "x"}}]}},
            *later]
    return _jsonl(tmp_path, name, recs)


def test_scan_context_reads_the_workflow_opening_pair(tmp_path):
    prompt = f"# Audit\n\nYour token: {TOK}\n\n- step one\n  - nested step"
    r = m2.scan_context(_wf_transcript(tmp_path, "a.jsonl", prompt), TOK, first_prompt=prompt, needles=[])
    assert r["first_prompt_found"] and r["extra_messages"] == 0 and r["valid"], r
    assert m2.unwrap_task("not a wrapper") is None
    assert not m2.scan_context(_wf_transcript(tmp_path, "b.jsonl", prompt.replace("one", "two")), TOK,
                               first_prompt=prompt, needles=[])["first_prompt_found"]
    later = [{"type": "user", "message": {"role": "user", "content": f"{m2.WF_TASK} follows:\n  do more"}}]
    assert m2.scan_context(_wf_transcript(tmp_path, "c.jsonl", prompt, later=later), TOK,
                           needles=[])["extra_messages"] == 1           # a wrapper after the reply is a message
    r = m2.scan_context(_wf_transcript(tmp_path, "d.jsonl", prompt, owner="run the decoys first"), TOK,
                        first_prompt=prompt, needles=[])
    assert r["context_hits"]["design_words"] == 1 and not r["valid"]   # the relayed owner message is injected
