"""Smoke-test helpers (protocol 13.1) and the committed output schemas (protocol 5.4)."""
import hashlib
import json
import re

import pytest

from conjcheck import config, m2, m2items, m2prompts, m2smoke, search

TOK = "0123456789abcdef0123456789abcdef"
TOK2 = "fedcba9876543210fedcba9876543210"
PY = ".venv/Scripts/python.exe -I -X utf8 -m conjcheck.search --token "


def _jsonl(tmp_path, name, recs):
    p = tmp_path / name
    p.write_text("\n".join(json.dumps(x) for x in recs) + "\n", encoding="utf-8")
    return p


# ---------------------------------------------------------------- schemas

def test_schemas_pass_the_design_lint_for_blinded_roles():
    for role in m2prompts.LINTED_ROLES:
        assert m2prompts.design_lint(json.dumps(m2prompts.SCHEMAS[role])) == [], role


@pytest.mark.parametrize("role,field,values", [
    ("auditor", "status", ["submitted", "item_withdrawn", "venv_python_failed"]),
    ("adjudicator", "status", ["submitted", "item_withdrawn", "venv_python_failed"]),
    ("writer", "status", ["submitted", "withdrawn", "cannot_fill"]),
    ("checker", "verdict", ["pass", "fail", "withdrawn"])])
def test_schema_answers_are_the_ones_the_prompt_names(role, field, values):
    sch = m2prompts.SCHEMAS[role]
    assert field in sch["required"]
    assert set(values) <= set(sch["properties"][field]["enum"])
    text = m2prompts.template(role)
    for v in values:
        assert f"`{v}`" in text, (role, v)


# ---------------------------------------------------------------- sources

def _rec(pmid, date="2014-03-01", title="Codon usage across plant genomes", types=("research-article",)):
    return {"source": "MED", "id": pmid, "pmid": pmid, "firstPublicationDate": date, "title": title,
            "abstractText": "Comparative genomics of public genomes shows codon usage differences in plants.",
            "pubTypeList": {"pubType": list(types)}}


def test_sources_keep_the_window_and_type_filters_and_a_seeded_order():
    recs = [_rec(str(100 + i)) for i in range(8)]
    recs += [_rec("200", date="2017-01-01"), _rec("201", types=("review",)), dict(_rec("202"), pmid=None)]
    a = m2smoke.eligible(recs)
    assert {r["pmid"] for r in a} == {str(100 + i) for i in range(8)}
    assert [r["pmid"] for r in m2smoke.eligible(list(reversed(recs)))] == [r["pmid"] for r in a]
    assert m2smoke.WINDOW[1] < "2016-12-17"                     # outside the pool's older stratum
    for t in ("DoriC 5.0: an updated database of oriC regions", "DivStat: a user-friendly tool for SNP analysis",
              "A web server for codon analysis", "RECORD: Reference-Assisted Genome Assembly for Related Genomes"):
        assert m2smoke.resource_title(t), t
    for t in ("Mealybugs nested endosymbiosis: going into the system in depth",
              "Codon usage across plant genomes", "Gene loss in bdelloid rotifers: a comparative view"):
        assert not m2smoke.resource_title(t), t


def test_a_set_aside_source_moves_the_draw_on_without_reshuffling(monkeypatch):
    recs = [_rec(str(100 + i)) for i in range(8)]
    order = [r["pmid"] for r in m2smoke.eligible(recs)]

    class FakeCall:
        def json(self, url):
            return {"hitCount": 8, "resultList": {"result": recs}}
    monkeypatch.setattr(m2smoke.m2pool, "version_set", lambda call, r: {"versions": [], "ids": [f"pmid:{r['pmid']}"]})
    a, _ = m2smoke.draw_sources(FakeCall(), 2)
    b, info = m2smoke.draw_sources(FakeCall(), 2, skip={order[1]})
    assert [s["source"] for s in a] == [f"pmid:{order[0]}", f"pmid:{order[1]}"]
    assert [s["source"] for s in b] == [f"pmid:{order[0]}", f"pmid:{order[2]}"] and info["skipped"] == {"set_aside": 1}
    recs[int(order[0]) - 100]["title"] = "XYZtool: a database"           # filtered after the order is fixed
    c, info = m2smoke.draw_sources(FakeCall(), 2)
    assert [s["source"] for s in c] == [f"pmid:{order[1]}", f"pmid:{order[2]}"]
    assert info["skipped"] == {"resource_title": 1}


def test_first_public_is_the_earliest_version_date():
    vs = {"versions": [{"first_public": "2014-05-02"}, {"first_public": "2013-11-30"}, {"first_public": None}]}
    assert m2smoke.first_public(vs) == "2013-11-30"
    assert m2smoke.first_public({"versions": []}) is None


# ---------------------------------------------------------------- final items

RAW = {"claim": "the entry proposes that codon usage bias in Zea mays may be higher in highly expressed genes",
       "slots": {"taxon": "Zea mays", "entity": "codon usage bias", "phenomenon": "association with expression",
                 "direction_or_number": "higher", "secondary": ["x"]},
       "lineage": None, "organisms": ["Zea mays", "Sorghum bicolor"],
       "methods": ["effective number of codons", "RNA-seq expression ranking"],
       "key_numbers": ["Highly expressed genes had an effective number of codons near 41.237.",
                       "The correlation with expression was about 0.4512 across genes."],
       "data_inputs": ["PRJNA10769"], "references": [{"id": "pmid:123", "title": "A <i>title</i>"}]}


def test_build_item_is_canonical_with_a_nonce_and_passes_format(monkeypatch):
    monkeypatch.setattr(m2smoke.m2draw, "taxon_id", lambda name, call=None: None)
    item, errs, decision = m2smoke.build_item(RAW, None)
    assert errs == [] and decision == "clear"
    assert re.fullmatch(r"[0-9a-f]{32}", item["nonce"]) and item["lineage"] is None
    assert item["claim"].startswith("Codon usage") and item["slots"]["secondary"] == []
    assert "41" in item["key_numbers"][0] and "41.237" not in item["key_numbers"][0]
    assert list(item) == list(m2.ITEM_KEYS)
    assert item["references"][0]["title"] == "A title"
    assert m2smoke.build_item(RAW, None)[0]["nonce"] != item["nonce"]


def test_build_item_stores_the_exact_lineage(monkeypatch):
    lin = [{"taxid": 4479, "name": "Poaceae", "rank": "family"}, {"taxid": 4577, "name": "Zea mays", "rank": "species"}]
    monkeypatch.setattr(m2smoke.m2draw, "taxon_id", lambda name, call=None: 4577 if name == "Zea mays" else None)
    monkeypatch.setattr(m2smoke.m2draw, "fetch_lineage", lambda call, tid: lin)
    item, errs, _ = m2smoke.build_item(RAW, object())
    assert item["lineage"] == lin and errs == []


def test_write_item_takes_only_item_ids_and_returns_the_file_hash(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATA", tmp_path)
    with pytest.raises(ValueError):
        m2items.write_item("../x", {})
    with pytest.raises(ValueError):
        m2items.write_item("S1", {})
    sha = m2items.write_item("S01", {"claim": "x"})
    assert sha == hashlib.sha256((tmp_path / "m2" / "items" / "S01.json").read_bytes()).hexdigest()


def test_finalise_needs_a_draft_and_a_passed_close_gate(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(search, "private_dir", lambda: priv)
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(m2smoke.m2draw, "taxon_id", lambda name, call=None: None)
    (priv / "smoke").mkdir(parents=True)
    tokens = {TOK: {"role": "checker", "audit": "S01-C", "item": "S01-W", "key": "S01-C.1.aa"},
              TOK2: {"role": "checker", "audit": "S02-C", "item": "S02-W", "key": "S02-C.1.bb"}}
    (priv / "tokens.json").write_text(json.dumps(tokens))
    setup = {"S01": {"writer": {"audit": "S01-W"}, "checker": {"token": TOK}},
             "S02": {"writer": {"audit": "S02-W"}, "checker": {"token": TOK2}}}
    (priv / "smoke" / "setup.json").write_text(json.dumps(setup))
    (priv / "written").mkdir()
    (priv / "written" / "S01-W.json").write_text(json.dumps(RAW))
    (priv / "written" / "S02-W.json").write_text(json.dumps(RAW))
    (priv / "gates").mkdir()
    (priv / "gates" / "S01-C.1.aa.json").write_text(json.dumps({"verdict": "close", "gate_check": "passed"}))
    (priv / "gates" / "S02-C.1.bb.json").write_text(json.dumps({"verdict": "not_close", "gate_check": "passed"}))
    rows = m2smoke.finalise(call=object())
    assert rows[0]["ok"] and rows[0]["methods"] == 2 and not rows[1]["ok"] and rows[1]["why"] == "no passed gate"
    assert (tmp_path / "data" / "m2" / "items" / "S01.json").exists()
    assert not (tmp_path / "data" / "m2" / "items" / "S02.json").exists()
    saved = json.loads((priv / "smoke" / "setup.json").read_text())
    assert saved["S01"]["item_sha256"] == rows[0]["sha256"]


def test_reaudit_issues_a_new_attempt_and_keeps_the_earlier_one(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(search, "private_dir", lambda: priv)
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    monkeypatch.setattr(search, "work_dir", lambda tok: tmp_path / "work" / tok[:8])
    monkeypatch.setattr(m2smoke.m2prompts, "render", lambda role, tok: f"{role} prompt for {tok}")
    (priv / "smoke").mkdir(parents=True)
    (priv / "tokens.json").write_text(json.dumps({TOK: {"role": "auditor", "audit": "S02-A", "item": "S02",
                                                         "attempt": 1, "key": "S02-A.1.aa"}}))
    first = {"token": TOK, "audit": "S02-A", "prompt_sha256": "p1"}
    (priv / "smoke" / "setup.json").write_text(json.dumps({"S02": {"auditor": first, "item_sha256": "i"}}))
    (priv / "smoke" / "verify-S02.json").write_text("{}")
    assert m2smoke.setup_reauditor("S02") == {"item": "S02", "attempt": 2}
    s = json.loads((priv / "smoke" / "setup.json").read_text())["S02"]
    assert s["auditor_attempt1"] == first and s["item_sha256"] == "i"
    new = s["auditor"]["token"]
    assert new != TOK and s["auditor"]["attempt"] == 2 and s["auditor"]["audit"] == "S02-A"
    rec = json.loads((priv / "tokens.json").read_text())[new]
    assert rec["role"] == "auditor" and rec["item"] == "S02" and rec["attempt"] == 2
    assert rec["key"].startswith("S02-A.2.") and rec["key"] != "S02-A.1.aa"
    sent = json.loads((priv / "smoke" / "prompts-reaudit-S02-a2.json").read_text())
    assert sent == [{"item": "S02", "auditor": f"auditor prompt for {new}"}]
    assert s["auditor"]["prompt_sha256"] == m2smoke.m2prompts.sha(sent[0]["auditor"])
    assert (priv / "smoke" / "verify-S02-a1.json").exists() and not (priv / "smoke" / "verify-S02.json").exists()
    assert m2smoke.sent_prompts()[new] == sent[0]["auditor"]


# ---------------------------------------------------------------- script verification

def test_quote_checks_cover_every_quote_of_close_and_related_works():
    receipt = {"ratings": [
        {"work": "pmid:1", "version": "pmcid:PMC9", "rating": "close",
         "quotes": [{"text": "a b c d e f"}, {"text": "g h i j k l"}]},
        {"work": "pmid:2", "rating": "related", "quotes": [{"text": "m n o p q r"}]},
        {"work": "pmid:3", "rating": "unrelated"}]}
    seen = []

    def locate(w, q):
        seen.append((w, q))
        return {"status": "found", "where": "fulltext:p12"} if w == "pmcid:PMC9" else {"status": "absent"}
    out = m2smoke.quote_checks(receipt, locate)
    assert seen == [("pmcid:PMC9", "a b c d e f"), ("pmcid:PMC9", "g h i j k l"), ("pmid:2", "m n o p q r")]
    assert [(o["rating_index"], o["quote_index"], o["status"], o["where"]) for o in out] == [
        (0, 1, "found", "fulltext"), (0, 2, "found", "fulltext"), (1, 1, "absent", None)]


# ---------------------------------------------------------------- transcripts

def _asst(mid, content, usage=None, ts="2026-12-21T10:00:00Z"):
    return {"type": "assistant", "timestamp": ts,
            "message": {"id": mid, "role": "assistant", "model": "claude-opus-5-5", "content": content,
                        **({"usage": usage} if usage else {})}}


def test_transcript_stats_count_calls_and_usage_once(tmp_path):
    bash = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": PY + TOK + " epmc 'codon usage'"}}
    read = {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "x.md"}}
    u = {"input_tokens": 10, "output_tokens": 5, "cache_read_input_tokens": 100}
    p = _jsonl(tmp_path, "agent-a.jsonl", [
        {"type": "user", "timestamp": "2026-12-21T10:00:00Z", "message": {"role": "user", "content": "go"}},
        _asst("m1", [{"type": "text", "text": "hi"}], u, "2026-12-21T10:01:00Z"),
        _asst("m1", [bash], u, "2026-12-21T10:01:00Z"),                 # one API message split in two records
        {"type": "api-request-blob", "timestamp": "2026-12-21T11:00:00Z",
         "message": {"role": "assistant", "content": [dict(bash, id="t9")]}},
        _asst("m2", [read, bash], u, "2026-12-21T10:30:00Z")])
    s = m2smoke.transcript_stats(p)
    assert s["minutes"] == 30.0 and s["api_messages"] == 2
    assert s["tool_calls"] == {"Bash": 1, "Read": 1} and s["tool_commands"] == {"epmc": 1}
    assert s["usage"] == {"input_tokens": 20, "output_tokens": 10, "cache_read_input_tokens": 200}
    assert m2smoke.tool_command(PY + TOK + " quote-check 'pmid:1' 'a b'") == "quote-check"
    assert m2smoke.tool_command("ls") is None


def test_transcript_minutes_start_at_the_agent_not_at_the_relayed_owner_message(tmp_path):
    relay = m2.WF_REQUEST + " The harness relays the owner's message.\n  go"
    p = _jsonl(tmp_path, "agent-w.jsonl", [
        {"type": "attachment", "timestamp": "2026-12-21T09:00:00Z", "attachment": {"type": "queued_command", "prompt": "go"}},
        {"type": "user", "timestamp": "2026-12-21T09:00:00Z", "message": {"role": "user", "content": relay}},
        {"type": "user", "timestamp": "2026-12-21T10:00:00Z",
         "message": {"role": "user", "content": m2.WF_TASK + " The computed task text follows:\n  token"}},
        _asst("m1", [{"type": "text", "text": "done"}], None, "2026-12-21T10:05:00Z")])
    assert m2smoke.transcript_stats(p)["minutes"] == 5.0
    p2 = _jsonl(tmp_path, "agent-v.jsonl", [
        {"type": "user", "timestamp": "2026-12-21T09:00:00Z",
         "message": {"role": "user", "content": [{"type": "text", "text": relay}]}},
        {"type": "user", "timestamp": "2026-12-21T10:00:00Z", "message": {"role": "user", "content": "task"}},
        _asst("m1", [{"type": "text", "text": "done"}], None, "2026-12-21T10:02:00Z")])
    assert m2smoke.transcript_stats(p2)["minutes"] == 2.0


def test_transcripts_map_to_the_one_token_in_their_first_message(tmp_path):
    for name, text in (("agent-a.jsonl", f"token {TOK}"), ("agent-b.jsonl", f"token {TOK2}"),
                       ("agent-c.jsonl", f"tokens {TOK} {TOK2}"), ("agent-d.jsonl", "no token")):
        _jsonl(tmp_path, name, [{"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": text}]}}])
    m = m2smoke.agents_by_token([tmp_path], {TOK: (), TOK2: ()})
    assert {t: [p.name for p in ps] for t, ps in m.items()} == {TOK: ["agent-a.jsonl"], TOK2: ["agent-b.jsonl"]}


def test_scan_maps_runs_and_redacts(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(search, "private_dir", lambda: priv)
    (priv / "smoke").mkdir(parents=True)
    tok3 = "ab" * 16
    (priv / "tokens.json").write_text(json.dumps({TOK: {"role": "writer", "audit": "S01-W"},
                                                  TOK2: {"role": "checker", "audit": "S01-C", "attempt": 2},
                                                  tok3: {"role": "checker", "audit": "S01-C"}}))
    (priv / "smoke" / "setup.json").write_text(json.dumps({"S01": {"writer": {"token": TOK, "audit": "S01-W"},
                                                                    "checker": {"token": TOK2, "audit": "S01-C"},
                                                                    "checker_attempt1": {"token": tok3}}}))
    _jsonl(tmp_path, "unused.jsonl", [])
    (priv / "smoke" / "sources.json").write_text(json.dumps([{"ids": ["pmid:2468013", "doi:10.1/xyz.2014"],
                                                               "title": "Codon usage across plant genomes"}]))
    prompt = m2prompts.render("writer", TOK)
    ti = {"command": PY + TOK + " whoami"}
    run = tmp_path / "run"
    run.mkdir()
    _jsonl(run, "agent-w1.jsonl", [
        {"type": "user", "timestamp": "2026-12-21T10:00:00Z",
         "message": {"role": "user", "content": [{"type": "text", "text": prompt}]}},
        _asst("m1", [{"type": "tool_use", "id": "t1", "name": "Bash", "input": ti}], {"output_tokens": 3})])
    glog = [{"agent_id": "w1", "tool": "Bash", "allowed": True, "input_sha256": m2._sha_input(ti)}]
    rows = m2smoke.scan([run], guard_log=glog, bindings={"sess:w1": TOK})
    w = next(r for r in rows if r["role"] == "writer")
    cs = sorted((r for r in rows if r["role"] == "checker"), key=lambda r: r["attempt"])
    assert w["valid"] and w["bound_to_own_token"] and w["agent_id_distinct"] and w["guard_lines"] == 1, w
    assert w["context"]["context_hits"]["needles"] == 0 and w["tool_commands"] == {"whoami": 1}
    assert w["context"]["context_hits"]["other_tokens"] == 0
    assert cs == [{"item": "S01", "role": "checker", "attempt": a, "transcripts": 0, "agent_id_distinct": False}
                  for a in (1, 2)]
    assert TOK not in json.dumps(rows) and "w1" not in json.dumps(rows)


def test_smoke_needles_catch_a_leaked_source_id_in_the_context(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    monkeypatch.setattr(search, "private_dir", lambda: priv)
    (priv / "smoke").mkdir(parents=True)
    (priv / "smoke" / "sources.json").write_text(json.dumps([{"ids": ["pmid:2468013"], "title": "Codon usage across plant genomes"}]))
    nd = m2smoke.smoke_needles()
    assert {n["kind"] for n in nd} == {"pmid", "title"}
    p = _jsonl(tmp_path, "agent-x.jsonl", [{"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": f"Token {TOK}. See PMID 2468013."}]}}])
    assert m2.scan_context(p, TOK, needles=nd)["context_hits"]["needles"] == 1
    p = _jsonl(tmp_path, "agent-y.jsonl", [{"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": f"Token {TOK}. See PMID 24680139."}]}}])
    assert m2.scan_context(p, TOK, needles=nd)["context_hits"]["needles"] == 0


def test_workflow_transcripts_map_by_their_opening(tmp_path):
    req = {"type": "user", "message": {"role": "user", "content": f"{m2.WF_REQUEST} relays:\n  yes"}}
    task = {"type": "user", "message": {"role": "user", "content": f"{m2.WF_TASK} follows:\n  Your token: {TOK}"}}
    reply = {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": f"{TOK2}"}]}}
    _jsonl(tmp_path, "agent-a.jsonl", [req, task, reply])
    m = m2smoke.agents_by_token([tmp_path], {TOK: (), TOK2: ()})
    assert {t: [p.name for p in ps] for t, ps in m.items()} == {TOK: ["agent-a.jsonl"]}
