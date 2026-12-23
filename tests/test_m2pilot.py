"""The M2 pilot runner (m2pilot) and audit-wave runner (m2wave): registry, workflows, answers, draw
steps, writers and the two-phase negatives, naming and key, spotter scores, audit bookkeeping."""
import json
import shutil
import subprocess
from collections import Counter

import pytest

from conjcheck import config, m2, m2items, m2pilot, m2pool, m2prompts, m2tool, m2wave, search

ITEM = {"claim": "Escherichia coli strains may carry more copies of the gene than relatives.",
        "slots": {"taxon": "Escherichia coli", "entity": "gene copies", "phenomenon": "copy number",
                  "direction_or_number": "higher in E. coli", "secondary": []},
        "lineage": None, "organisms": ["Escherichia coli"], "methods": ["genome comparison", "phylogenetic analysis"],
        "key_numbers": ["Copies averaged 4.0 per genome.", "Relatives averaged 2.0 per genome."],
        "data_inputs": [], "references": [], "nonce": "0" * 32}


@pytest.fixture
def env(tmp_path, monkeypatch):
    priv = tmp_path / "private"
    priv.mkdir()
    monkeypatch.setattr(search, "private_dir", lambda: priv)
    monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "STATE", tmp_path / "state")
    (priv / "secret.txt").write_text("ab" * 32)
    return priv


def _cand(i, stratum="recent", window="2026-07-01", pass_no=1):
    return {"index": 1, "epmc": f"MED:{1000 + i}", "title": f"Title number {i}", "abstract": "a",
            "first_public": "2026-07-02", "stratum": stratum, "window": window, "pass_no": pass_no,
            "versions": {"ids": [f"pmid:{1000 + i}", f"doi:10.1/v{i}"], "title_keys": [f"tk{i}"],
                         "versions": [{"first_public": "2026-07-02"}]}}


def _sources(roles):
    srcs = []
    for i, (role, stratum) in enumerate(roles):
        c = _cand(i, stratum)
        srcs.append(m2pilot._source_record(c, role))
    m2pilot._save("sources.json", srcs)
    return srcs


# ---------------------------------------------------------------- registry, workflows, answers

def test_register_and_workflow_script(env, tmp_path):
    t1 = m2items.issue_token("judge", "J001")
    t2 = m2items.issue_token("writer", "W001")
    m2pilot.register("judges-01", "J001", "judge", t1, None, task_kind="window")
    m2pilot.register("judges-01", "W001", "writer", t2)
    with pytest.raises(ValueError):
        m2pilot.register("judges-01", "J001", "judge", t1)
    js = m2pilot.workflow_script("judges-01")
    assert js.startswith("export const meta = {") and "agentType: 'm2-agent'" in js
    data = json.loads(js.split("const A = ", 1)[1].split("\n", 1)[0])
    assert [i["key"] for i in data["items"]] == ["J001", "W001"] and t1 in data["items"][0]["prompt"]
    assert data["schemas"] == {"judge": m2pool.JUDGE_SCHEMA, "writer": m2prompts.WRITER_SCHEMA}
    assert data["limit"] == 7
    a = m2pilot.agents()["J001"]
    assert a["prompt_sha256"] == m2prompts.sha(m2prompts.render("judge", t1)) and a["state"] == "issued"
    if shutil.which("node"):
        meta, body = js.split("}\n", 1)                 # the body runs inside an async function in the harness
        f = tmp_path / "wf.mjs"
        f.write_text(meta + "}\nasync function body(agent) {\n" + body + "}\n", encoding="utf-8")
        assert subprocess.run(["node", "--check", str(f)], capture_output=True).returncode == 0
    assert m2pilot.next_stage("judges") == "judges-02"


def test_answers_save_window_judgements_and_mark_failures(env):
    win = m2pool.windows("recent")[0][0]
    cands = [dict(_cand(i), index=i + 1) for i in range(2)]
    (m2pool.pdir("candidates") / f"recent-{win}.json").write_text(json.dumps(cands))
    st = m2pilot.judges_step()
    assert st["agents"] == 2 and m2pilot.judges_step()["agents"] == 0        # pending tokens are not reissued
    j1, j2 = sorted(m2pilot.agents())
    ans = {"answers": [{"index": i, **{k: True for k in m2pool.E_KEYS}} for i in (1, 2)], "status": "done"}
    out = m2pilot.store_answers(st["stage"], [{"key": j1, "answer": ans}, {"key": j2, "answer": None},
                                               {"key": "nope", "answer": ans}])
    assert out == {"answered": 1, "failed": 1, "unknown_key": 1}
    assert m2pool.judgement_file("recent", win, 1, m2pilot.judge_prompt_sha()).exists()
    again = m2pilot.judges_step()                                              # the failed slot is reissued
    assert again["agents"] == 1 and m2pilot.agents()["J003"]["slot"] == 2


def test_read_output_takes_the_workflow_result(tmp_path):
    f = tmp_path / "o.json"
    f.write_text(json.dumps({"summary": "x", "result": [{"key": "J001", "answer": {"status": "done"}}, {"x": 1}]}))
    assert m2pilot.read_output(f) == [{"key": "J001", "answer": {"status": "done"}}]


# ---------------------------------------------------------------- selection and replacement

def test_select_saves_sources_roles_and_needles_only_when_complete(env, monkeypatch):
    seq = {"recent": [_cand(i, "recent") for i in range(15)], "older": [_cand(100 + i, "older") for i in range(13)]}
    short = {"recent": 15, "older": 12}
    monkeypatch.setattr(m2pool, "select", lambda s, sha, taken, quota=None: (seq[s][:short[s]], {
        "stopped_at_unjudged": "x" if short[s] < len(seq[s]) else None, "skipped_overlap": 0, "second_pass": False}))
    out = m2pilot.select_step()
    assert out["complete"] is False and m2pilot.sources() == []
    short["older"] = 13
    out = m2pilot.select_step()
    assert out["complete"] and out["roles"] == {"control": 15, "negative": 10, "practice": 3}
    s = m2pilot.sources()
    assert len(s) == 28 and s[0]["source"] == "pmid:1000" and s[0]["first_public"] == "2026-07-02"
    needles = json.loads((env / "needles.json").read_text())
    assert {"kind": "pmid", "value": "1000"} in needles and {"kind": "title", "value": "Title number 0"} in needles
    assert m2pilot.select_step() == {"already_selected": 28}


def test_replace_continues_the_walk_and_skips_shared_versions(env, monkeypatch):
    seq = [_cand(i) for i in range(18)]
    seq[15]["versions"]["ids"].append("doi:10.1/v3")             # shares a version with a live source
    monkeypatch.setattr(m2pool, "select", lambda s, sha, taken, quota=None: (seq[:quota], {"stopped_at_unjudged": None}))
    _sources([("control", "recent")] * 15)
    m2pilot._save("builds.json", {"written-MED:1002": {"build": "written-MED:1002", "source": "MED:1002",
                                                       "role": "control", "stratum": "recent", "attempts": []}})
    out = m2pilot.replace_step("written-MED:1002")
    assert out == {"replaced": True, "stratum": "recent"}
    s = m2pilot.sources()
    assert s[-1]["epmc"] == "MED:1016" and s[-1]["replaces"] == "MED:1002" and s[-1]["role"] == "control"
    assert [x for x in s if x["epmc"] == "MED:1002"][0]["dropped"] == "replaced"
    assert m2pilot.builds()["written-MED:1002"]["dropped"] is True


# ---------------------------------------------------------------- writers, checkers, negatives

def _answer(key, ans):
    ag = m2pilot.agents()
    ag[key]["answer"], ag[key]["state"] = ans, "answered"
    m2pilot._save("agents.json", ag)


def _pass_attempt(att, draft, gate=True):
    (search.private_dir() / "written").mkdir(exist_ok=True)
    (search.private_dir() / "written" / f"{att['writer']}.json").write_text(json.dumps(draft))
    _answer(att["writer"], {"status": "submitted"})
    _answer(att["checker"], {"verdict": "pass"})
    if gate:
        k = search.resolve_token(m2pilot.agents()[att["checker"]]["token"])["key"]
        (search.private_dir() / "gates").mkdir(exist_ok=True)
        (search.private_dir() / "gates" / f"{k}.json").write_text(json.dumps({"gate_check": "passed", "verdict": "close"}))


def test_writers_then_two_phase_negative(env, monkeypatch):
    _sources([("control", "recent"), ("negative", "recent")])
    m2pilot._save("real.json", {"numbers": []})
    out = m2pilot.writers_step()
    assert out["builds"] == 2 and out["agents"] == 4 and m2pilot.writers_step()["builds"] == 0
    bs = m2pilot.builds()
    neg = bs["written-MED:1001"]
    att = neg["attempts"][0]
    wtok = search.resolve_token(m2pilot.agents()[att["writer"]]["token"])
    assert wtok["source"] == "pmid:1001" and wtok["source_versions"] == ["pmid:1001", "doi:10.1/v1"]
    assert wtok["shared_reference"] == neg["coin"] and wtok["audit"] == att["writer"]
    ctok = search.resolve_token(m2pilot.agents()[att["checker"]]["token"])
    assert ctok["item"] == att["writer"] and ctok["role"] == "checker"
    assert m2pilot.build_state(neg) == "writing"
    _pass_attempt(att, ITEM)
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1001"]) == "restated"
    monkeypatch.setattr(m2pilot, "exact_lineage", lambda name, call: [{"name": "Escherichia coli", "id": 562}])
    out = m2pilot.negatives_step(call=object())
    neg = m2pilot.builds()["written-MED:1001"]
    assert neg["change"] in ("taxon", "direction") and out[neg["change"]] == 1
    assert neg["change"] == m2items.change_slot("MED:1001", True, True)
    ch = neg["attempts"][-1]
    assert ch["phase"] == "change"
    task = json.loads((search.private_dir() / "tasks" / f"{m2pilot.agents()[ch['writer']]['token']}.json").read_text())
    assert task["kind"] == "negative" and task["change"] == neg["change"]
    assert m2prompts.CHANGE_TEXT[neg["change"]] in task["text"] and "Escherichia coli strains may carry" in task["text"]
    assert m2pilot.negatives_step(call=object())["stage"] is None              # drawn once
    _pass_attempt(ch, dict(ITEM, claim="Changed claim may hold."), gate=False)
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1001"]) == "e5"
    e5 = m2pilot.e5judges_step()
    assert e5["agents"] == 2 and e5["items"] == 1
    j = [k for k, a in m2pilot.agents().items() if a.get("task_kind") == "e5"]
    _answer(j[0], {"answers": [{"index": 1, **{k: True for k in m2pool.E_KEYS}}], "status": "done"})
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1001"]) == "e5"
    _answer(j[1], {"answers": [{"index": 1, **{k: k != "E5" for k in m2pool.E_KEYS}}], "status": "done"})
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1001"]) == "replace"     # any doubt drops it


def test_a_negative_with_no_direction_and_no_lineage_is_replaced(env, monkeypatch):
    _sources([("negative", "older")])
    m2pilot._save("real.json", {"numbers": []})
    m2pilot.writers_step()
    att = m2pilot.builds()["written-MED:1000"]["attempts"][0]
    _pass_attempt(att, dict(ITEM, slots=dict(ITEM["slots"], direction_or_number="4.0 copies per genome")))
    monkeypatch.setattr(m2pilot, "exact_lineage", lambda name, call: None)
    out = m2pilot.negatives_step(call=object())
    b = m2pilot.builds()["written-MED:1000"]
    assert out == {"stage": None, "replace": 1} and b["state"] == "replace" and m2pilot.build_state(b) == "replace"


def test_rewrite_once_with_the_draft_and_verdict(env):
    _sources([("control", "recent")])
    m2pilot._save("real.json", {"numbers": []})
    m2pilot.writers_step()
    att = m2pilot.builds()["written-MED:1000"]["attempts"][0]
    _pass_attempt(att, ITEM, gate=False)
    _answer(att["checker"], {"verdict": "fail", "fields": ["slots"], "reason": "taxon too broad"})
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1000"]) == "failed"
    out = m2pilot.rewrite_step("written-MED:1000")
    assert out["rewritten"] and out["agents"] == 2
    new = m2pilot.builds()["written-MED:1000"]["attempts"][-1]
    text = json.loads((search.private_dir() / "tasks" / f"{m2pilot.agents()[new['writer']]['token']}.json").read_text())["text"]
    assert "Previous draft" in text and "taxon too broad" in text and "0" * 32 not in text
    _answer(new["writer"], {"status": "submitted"})
    _answer(new["checker"], {"verdict": "fail"})
    assert m2pilot.rewrite_step("written-MED:1000")["rewritten"] is False


def _fail(key):
    ag = m2pilot.agents()
    ag[key]["state"] = "failed"
    m2pilot._save("agents.json", ag)


def test_rerun_replaces_only_what_our_fault_stopped_and_keeps_the_rewrite(env):
    _sources([("control", "recent")] * 6)
    m2pilot._save("real.json", {"numbers": []})
    m2pilot.writers_step()
    first = {i: m2pilot.builds()[f"written-MED:{1000 + i}"]["attempts"][0] for i in range(6)}
    _fail(first[0]["writer"])                                     # 0: the writer stopped, so its checker never ran
    _fail(first[0]["checker"])
    _pass_attempt(first[1], ITEM)                                 # 1: the checker stopped
    _fail(first[1]["checker"])
    _pass_attempt(first[2], ITEM)                                 # 2: passed, but its checker's scan is not valid
    m2pilot._save("scan-01.json", [{"key": first[2]["checker"], "valid": False}, {"key": first[3]["checker"], "valid": True}])
    _pass_attempt(first[3], ITEM)                                 # 3: passed
    _pass_attempt(first[4], ITEM, gate=False)                     # 4: a verdict on the item
    _answer(first[4]["checker"], {"verdict": "fail"})
    _pass_attempt(first[5], ITEM, gate=False)                     # 5: passed, but the gate was refused
    st = lambda i: m2pilot.build_state(m2pilot.builds()[f"written-MED:{1000 + i}"])  # noqa: E731
    assert [st(i) for i in range(6)] == ["rerun", "rerun", "rerun", "ready", "failed", "rerun"]
    assert m2pilot.rewrite_step("written-MED:1001")["rewritten"] is False       # a rerun is not a rewrite
    out = m2pilot.rerun_step()
    assert out["reasons"] == {"writer:stopped": 1, "checker:stopped": 1, "checker:scan": 1, "checker:no_gate": 1}
    now = {i: m2pilot.builds()[f"written-MED:{1000 + i}"]["attempts"] for i in range(6)}
    assert [len(now[i]) for i in range(6)] == [2, 2, 2, 1, 1, 2]
    assert now[0][1]["writer"] != first[0]["writer"]
    assert all(now[i][1]["writer"] == first[i]["writer"] and now[i][1]["checker"] != first[i]["checker"] for i in (1, 2, 5))
    ag = m2pilot.agents()
    assert ag[now[0][1]["writer"]]["task_sha256"] == ag[first[0]["writer"]]["task_sha256"]     # the same task
    assert m2pilot.rerun_step()["stage"] is None and st(1) == "writing"
    _answer(now[1][1]["checker"], {"verdict": "fail"})
    assert m2pilot.rewrite_step("written-MED:1001")["rewritten"] is True         # the one rewrite is still there
    _answer(now[5][1]["checker"], {"verdict": "pass"})                           # refused again: a failure (A5)
    assert m2pilot.rewrite_step("written-MED:1005")["rewritten"] is False
    assert m2pilot.rerun_step() == {"stage": None, "builds": 0, "reasons": {"no_gate_twice": 1}} and st(5) == "failed"
    assert m2pilot.rerun_step()["reasons"] == {}
    assert m2pilot.rewrite_step("written-MED:1005")["rewritten"] is True and st(5) == "writing"
    new = m2pilot.builds()["written-MED:1005"]["attempts"][-1]
    text = (search.private_dir() / "tasks" / f"{m2pilot.agents()[new['writer']]['token']}.json").read_text()
    assert "Two checkers could not support this draft" in text
    _answer(new["writer"], {"status": "cannot_fill"})
    _fail(new["checker"])                                                        # its checker never started
    assert st(5) == "failed" and m2pilot.rewrite_step("written-MED:1005")["rewritten"] is False


@pytest.mark.parametrize("runs,fault", [
    ([{"cmd": "item-check", "error": "time budget used up"}, {"cmd": "item-check", "error": "busy", "busy": True}], True),
    ([{"cmd": "item-check", "error": "time budget used up"}, {"cmd": "item-check", "errors": 2, "error": "HTTP 502"}], False),
    ([{"cmd": "open"}], False), ([], False)])
def test_a_writer_whose_checks_never_finished_is_rerun(env, runs, fault):
    _sources([("control", "recent")])
    m2pilot._save("real.json", {"numbers": []})
    m2pilot.writers_step()
    att = m2pilot.builds()["written-MED:1000"]["attempts"][0]
    log = m2tool.load_ctx(m2pilot.agents()[att["writer"]]["token"]).qlog()
    log.parent.mkdir(parents=True, exist_ok=True)
    log.write_text("".join(json.dumps(r) + "\n" for r in runs))
    _answer(att["writer"], {"status": "cannot_fill"})
    _fail(att["checker"])                                         # its checker never started
    assert m2pilot.build_state(m2pilot.builds()["written-MED:1000"]) == ("rerun" if fault else "failed")
    assert m2pilot.rerun_step()["reasons"] == ({"writer:service": 1} if fault else {})


def test_item_judge_text_and_the_real_report(env):
    t = m2pilot.item_judge_text([ITEM, ITEM])
    assert "--- Text 2 ---" in t and "Key numbers:" in t and "E5." in t and "nonce" not in t
    reals = {f"real-{n}": ITEM for n in range(1, 5)}
    for n in range(1, 5):
        (m2pilot.pdir("built") / f"real-{n}.json").write_text(json.dumps(ITEM))
    m2pilot._save("real.json", {"numbers": [1, 2, 3, 4]})
    assert sorted(m2pilot.real_items()) == sorted(reals)
    st = m2pilot.realjudges_step()
    assert st["agents"] == 2 and m2pilot.realjudges_step() == {"already_issued": True}
    for k in [k for k, a in m2pilot.agents().items() if a.get("task_kind") == "real"]:
        _answer(k, {"answers": [{"index": i, **{e: i != 2 for e in m2pool.E_KEYS}} for i in range(1, 5)], "status": "done"})
    assert m2pilot.realjudge_report() == {"items_judged_by_both": 4, "would_fail": 1, "over_limit": False}


# ---------------------------------------------------------------- naming, key, spotters

def test_finalise_names_items_and_writes_the_key(env, monkeypatch):
    reals = {f"real-{n}": dict(ITEM, nonce=f"{n:032d}") for n in range(15)}
    monkeypatch.setattr(m2pilot, "real_items", lambda: reals)
    roles = [("control", "recent")] * 8 + [("negative", "recent")] * 5 + [("practice", "recent")] * 2 \
        + [("control", "older")] * 7 + [("negative", "older")] * 5 + [("practice", "older")]
    srcs = _sources(roles)
    bs = {f"written-{s['epmc']}": {"build": f"written-{s['epmc']}", "source": s["epmc"], "role": s["role"],
                                   "stratum": s["stratum"], "coin": False, "change": "direction" if s["role"] == "negative" else None,
                                   "attempts": []} for s in srcs}
    m2pilot._save("builds.json", bs)
    monkeypatch.setattr(m2pilot, "build_state", lambda b: "ready")
    monkeypatch.setattr(m2pilot, "final_draft", lambda b: ("W001", ITEM))
    monkeypatch.setattr(m2pilot, "build_written", lambda b, call: (dict(ITEM, nonce=b["source"][-4:].zfill(32)), []))
    out = m2pilot.finalise_step(call=object())
    assert out["ready"] and out["items"] == 43 and out["scored"] == 40 and out["practice"] == 3
    k = m2pilot.key()
    assert sorted(k)[:2] == ["P01", "P02"] and sorted(k)[-3:] == ["X01", "X02", "X03"]
    assert Counter(v["kind"] for n, v in k.items() if n.startswith("P")) == Counter({"real": 15, "control": 15, "negative": 10})
    assert {v["kind"] for n, v in k.items() if n.startswith("X")} == {"practice"}
    neg = next(v for v in k.values() if v["kind"] == "negative")
    assert neg["change"] == "direction" and neg["versions"]["ids"] and neg["title_keys"]
    assert (config.DATA / "m2" / "items" / "P40.json").exists() and (config.DATA / "m2" / "items" / "X03.json").exists()
    assert m2pilot.finalise_step() == {"already_final": True}
    assert (m2pilot.pdir() / "feature-report.json").exists()


def test_spotter_text_and_scores():
    items = {f"P{i:02d}": ITEM for i in range(1, 41)}
    t = m2pilot.spotter_task_text("main", items)
    assert "There are 40 items. 15 of them" in t and "other 25" in t and t.count("--- P") == 40
    assert "claim: " in t and "key numbers:" in t
    alt = m2pilot.spotter_task_text("altered", {k: v for k, v in list(items.items())[:25]})
    assert "There are 25 items" in alt and "In 10 of them" in alt
    names = sorted(items)
    pos = set(names[:15])
    good = {"probabilities": [{"item": n, "p": 0.9 if n in pos else 0.1} for n in names], "picks": sorted(pos), "cues": ["x"]}
    bad = dict(good, picks=sorted(pos)[:14])
    sc = m2pilot.spot_scores("main", [good, good, bad], names, pos)
    assert sc["valid_spotters"] == 2 and sc["auc"] == 1.0 and sc["pooled_correct"] == 30 and sc["pooled_of"] == 30
    assert m2pilot.spot_scores("main", [bad], names, pos) == {"valid_spotters": 0}


def test_spotters_that_did_not_read_every_page_are_replaced_and_not_scored(env):
    """Amendment A6."""
    names = [f"P{i:02d}" for i in range(1, 41)]
    m2pilot._save("key.json", {n: {"kind": "real" if i < 15 else "control" if i < 30 else "negative"}
                               for i, n in enumerate(names)})
    d = config.DATA / "m2" / "items"
    d.mkdir(parents=True)
    for n in names:
        (d / f"{n}.json").write_text(json.dumps(dict(ITEM, methods=["word " * 300])))
    assert m2pilot.spotters_step()["agents"] == 6 and m2pilot.spotters_step() == {"already_issued": True}

    def answer(key, pages=None):
        a = m2pilot.agents()[key]
        n = len(m2tool.task_pages(json.loads((env / "tasks" / f"{a['token']}.json").read_text())["text"]))
        assert n > 1
        for i in range(1, (pages or n) + 1):
            rc, out = m2tool.run(a["token"], ["task", str(i)] if i > 1 else ["task"])
            assert rc == 0 and f"[page {i} of {n}]" in out[-1] and len("\n".join(out)) < 25000
        k = m2pilot.SPOTTER_PICKS[a["test"]]
        _answer(key, {"status": "done", "probabilities": [{"item": x, "p": 0.4} for x in a["items"]],
                      "picks": a["items"][:k], "cues": []})
    keys = [k for k, a in m2pilot.agents().items() if a["role"] == "spotter"]
    for k in keys[:5]:
        answer(k)
    answer(keys[5], pages=1)
    assert m2pilot.spotscore_step()["altered"]["valid_spotters"] == 2
    assert m2pilot.spotters_step()["agents"] == 1
    assert m2pilot.agents()[keys[5]]["void"] == "task_not_read"
    new = [k for k in m2pilot.agents() if k not in keys]
    assert len(new) == 1 and (m2pilot.agents()[new[0]]["test"], m2pilot.agents()[new[0]]["slot"]) == ("altered", 3)
    answer(new[0])
    assert m2pilot.spotters_step() == {"already_issued": True}
    assert m2pilot.spotscore_step()["altered"]["valid_spotters"] == 3


def test_spotter_prompt_names_the_schema_fields():
    tpl = m2prompts.template("spotter")
    for f in m2prompts.SPOTTER_SCHEMA["required"]:
        assert f"`{f}`" in tpl
    assert "{{TOKEN}}" in tpl and "15" not in tpl


# ---------------------------------------------------------------- audit waves

def _key(names):
    m2pilot._save("key.json", {n: {"kind": "practice", "versions": {"ids": ["doi:10.1/x"]}} for n in names})


def test_auditors_reruns_and_scored_order(env, monkeypatch):
    _key(["X01", "X02"])
    out = m2wave.auditors_step(["X01", "X02"], skip_prewave=True)
    assert out["started"] and out["agents"] == 4
    au = m2wave.audits()
    assert sorted(au) == ["X01-A", "X01-B", "X02-A", "X02-B"] and au["X01-A"]["attempts"] == ["X01-A#1"]
    tok = search.resolve_token(m2pilot.agents()["X01-B#1"]["token"])
    assert tok["role"] == "auditor" and tok["item"] == "X01" and tok["audit"] == "X01-B"
    assert m2wave.auditors_step(["X01"], skip_prewave=True)["started"] is False
    r = m2wave.rerun_step("X01-A")
    assert r["attempt"] == 2 and search.resolve_token(m2pilot.agents()["X01-A#2"]["token"])["attempt"] == 2
    assert m2wave.final_attempt("X01-A") == "X01-A#2"
    monkeypatch.setattr(m2wave, "prewave_check", lambda n, items: {"problems": ["stale"], "late_sources": []})
    _key(["X03"])
    assert m2wave.auditors_step(["X03"])["problems"] == ["stale"]


RECEIPT = {"label": "close", "ratings": [{"work": "pmid:111", "rating": "close",
                                          "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
                                          "quotes": [{"text": "E. coli carries more copies.",
                                                      "slots": ["taxon", "entity", "phenomenon", "direction"]}]}]}


def test_verifiers_outcomes_and_adjudication(env, monkeypatch):
    _key(["X01"])
    m2wave.auditors_step(["X01"], skip_prewave=True)
    (config.DATA / "m2" / "items").mkdir(parents=True)
    (config.DATA / "m2" / "items" / "X01.json").write_text(json.dumps(ITEM))
    receipts = {"X01-A#1": RECEIPT, "X01-B#1": dict(RECEIPT, label="related")}
    monkeypatch.setattr(m2wave, "receipt_of", lambda key: (m2wave.m2tool.load_ctx(m2pilot.agents()[key]["token"]),
                                                           receipts.get(key)))
    for key in receipts:
        m2pilot._save(m2wave._vfile(key), {"checks": [{"rating_index": 0, "quote_index": 1, "status": "found"}]})
    out = m2wave.verifiers_step()
    assert out["agents"] == 2 and m2wave.verifiers_step()["agents"] == 0
    au = m2wave.audits()
    v = m2pilot.agents()[au["X01-A"]["verifier"]]
    assert v["role"] == "verifier" and len(v["questions"]) == 4
    assert m2wave.outcomes_step() == {"waiting": 1}
    for x in ("X01-A", "X01-B"):
        qs = m2pilot.agents()[au[x]["verifier"]]["questions"]
        _answer(au[x]["verifier"], {"status": "done", "answers": [
            {"id": q["id"], "present": "yes", "supports": "yes", "applies_to_result": "na", "credited": "own"} for q in qs]})
    assert m2wave.outcomes_step() == {"adjudicate": 1}                        # labels differ
    assert all(o["outcome"] == "verified" for o in m2wave.outcomes_of(m2wave.audits()["X01-A"]))
    adj = m2wave.adjudicators_step()
    assert adj["agents"] == 1
    j = m2wave.audits()["X01-A"]["adjudicator"]
    jt = search.resolve_token(m2pilot.agents()[j]["token"])
    assert jt["role"] == "adjudicator" and len(jt["reads"]) == 2
    text = json.loads((search.private_dir() / "tasks" / f"{m2pilot.agents()[j]['token']}.json").read_text())["text"]
    assert m2prompts.design_lint(text) == []
    new = dict(RECEIPT, ratings=RECEIPT["ratings"] + [dict(RECEIPT["ratings"][0], work="pmid:222")])
    receipts[j] = new
    m2pilot._save(m2wave._vfile(j), {"checks": [{"rating_index": i, "quote_index": 1, "status": "found"} for i in (0, 1)]})
    out = m2wave.adjverify_step()
    assert out["agents"] == 1
    a = m2wave.audits()["X01-A"]
    assert len(a["adj_inherited"]) == 4 and len(m2pilot.agents()[a["adj_verifier"]]["questions"]) == 4
    assert m2wave.adjudicator_outcomes(a) is None
    qs = m2pilot.agents()[a["adj_verifier"]]["questions"]
    _answer(a["adj_verifier"], {"status": "done", "answers": [
        {"id": q["id"], "present": "yes", "supports": "no", "applies_to_result": "na", "credited": "own"} for q in qs]})
    outs = m2wave.adjudicator_outcomes(m2wave.audits()["X01-A"])
    assert Counter(o["outcome"] for o in outs) == Counter({"verified": 4, "not_supported": 4})


def test_stage_check_and_archive(env, monkeypatch):
    from conjcheck import m2run
    monkeypatch.setattr(m2run, "screen_check", lambda nums, info=None: {"problems": [], "now_skipped": []})
    assert m2pilot.stage_check() == {"problems": [], "now_skipped": 0}
    m2pilot._save("freeze.json", {"code_sha256": "0" * 64})
    assert m2pilot.stage_check()["problems"] == ["code, prompts or agent definition changed since the freeze or the last amendment"]
    m2pilot._save("freeze.json", {"code_sha256": m2run.code_sha()})
    assert m2pilot.stage_check()["problems"] == []
    t1, t2 = m2items.issue_token("judge", "J001"), m2items.issue_token("auditor", "X01-A", item="X01")
    m2pilot.register("judges-01", "J001", "judge", t1)
    m2pilot.register("audits-01", "X01-A#1", "auditor", t2)
    (search.work_dir(t1) / "note.txt").write_text("n")
    assert m2pilot.archive_step() == {"archived": 0}                     # still running
    _answer("J001", {"status": "done", "answers": []})
    _answer("X01-A#1", {"status": "submitted"})
    assert m2pilot.archive_step() == {"archived": 1}                     # auditors keep their folders
    assert (m2pilot.pdir("work") / "J001" / "note.txt").exists() and not search.work_dir(t1).exists()
    assert search.work_dir(t2).exists() and m2pilot.archive_step() == {"archived": 0}


def test_extend_only_when_the_walk_has_run_out(env, monkeypatch):
    calls = []
    monkeypatch.setattr(m2pilot, "_taken_real_refs", lambda: set())

    def fake_select(s, sha, taken, quota=None):
        calls.append(quota)
        return [_cand(i) for i in range(state["found"])], {"stopped_at_unjudged": state["unjudged"], "passes": 3}
    state = {"found": 10, "unjudged": "2026-07-01"}
    monkeypatch.setattr(m2pool, "select", fake_select)
    assert m2pilot.extend_step("recent")["extended"] is False                   # windows still to judge
    state["unjudged"] = None
    out = m2pilot.extend_step("recent")
    assert out == {"extended": True, "batches": 2, "found": 10, "need": 15} and m2pool.n_batches("recent") == 2
    state["found"] = 15
    assert m2pilot.extend_step("recent")["extended"] is False and m2pool.n_batches("recent") == 2
    # judges and the pool step take the new batch
    win = m2pool.windows("recent")[0][0]
    cands = [dict(_cand(i), index=i + 1) for i in range(2)]
    (m2pool.pdir("candidates") / f"recent-{win}.json").write_text(json.dumps(cands))
    (m2pool.pdir("candidates") / f"recent-{win}-b2.json").write_text(json.dumps(cands[:1]))
    st = m2pilot.judges_step()
    assert st["agents"] == 4 and sorted(a.get("batch", 1) for a in m2pilot.agents().values()) == [1, 1, 2, 2]
    b2 = [k for k, a in m2pilot.agents().items() if a.get("batch") == 2]
    ans = {"answers": [{"index": 1, **{k: True for k in m2pool.E_KEYS}}], "status": "done"}
    assert m2pilot.store_answers(st["stage"], [{"key": k, "answer": ans} for k in b2]) == {"answered": 2, "failed": 2}
    assert m2pool.accepted("recent", win, m2pilot.judge_prompt_sha(), cands[:1], 2) == [1]


def _run_workflow(js, tmp_path, answers):
    """Run a generated workflow body in Node with a stub agent that records the start and end order."""
    meta, body = js.split("}\n", 1)
    stub = ("const log = []\nconst ANS = " + json.dumps(answers) + "\n"
            "async function agent(prompt, o) { log.push('start ' + o.label); await new Promise(r => setTimeout(r, 5));"
            " log.push('end ' + o.label); return ANS[o.label] === undefined ? {status: 'done'} : ANS[o.label] }\n"
            "async function body() {\n" + body + "}\n"
            "body().then(r => console.log(JSON.stringify({log, out: r})))\n")
    f = tmp_path / "run.mjs"
    f.write_text(stub, encoding="utf-8")
    r = subprocess.run(["node", str(f)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_a_checker_runs_after_its_writer_and_only_if_it_submitted(env, tmp_path):
    _sources([("control", "recent"), ("control", "recent"), ("negative", "older")])
    m2pilot._save("real.json", {"numbers": []})
    st = m2pilot.writers_step()
    bs = m2pilot.builds()
    pairs = [(b["attempts"][0]["writer"], b["attempts"][0]["checker"]) for b in bs.values()]
    answers = {pairs[0][0]: {"status": "submitted"}, pairs[1][0]: {"status": "gave_up"}, pairs[2][0]: {"status": "submitted"}}
    res = _run_workflow(m2pilot.workflow_script(st["stage"]), tmp_path, answers)
    log, out = res["log"], {o["key"]: o["answer"] for o in res["out"]}
    for w, c in (pairs[0], pairs[2]):
        assert log.index(f"end {w}") < log.index(f"start {c}") and out[c] == {"status": "done"}
    assert f"start {pairs[1][1]}" not in log and out[pairs[1][1]] is None       # the writer did not submit
    assert len(res["out"]) == 6
    # judges stay chains of one and run side by side
    win = m2pool.windows("recent")[0][0]
    (m2pool.pdir("candidates") / f"recent-{win}.json").write_text(json.dumps([dict(_cand(0), index=1)]))
    js = m2pilot.workflow_script(m2pilot.judges_step()["stage"])
    log = _run_workflow(js, tmp_path, {})["log"]
    assert log[:2] == ["start J001", "start J002"]                            # both start before either ends


# ---------------------------------------------------------------- restyling (amendment A7)

def _restyle_env(monkeypatch):
    """A control and a direction-changed negative, both ready, with the first final items in place."""
    _sources([("control", "recent"), ("negative", "recent"), ("practice", "recent")])
    m2pilot._save("real.json", {"numbers": []})
    monkeypatch.setattr(m2pilot, "real_items", lambda: {"real-1": ITEM})
    monkeypatch.setattr(m2pilot, "style_examples", lambda: [dict(ITEM, claim=f"Example claim {i} may hold here.") for i in range(4)])
    m2pilot.writers_step()
    bs = m2pilot.builds()
    for i in range(3):
        _pass_attempt(bs[f"written-MED:{1000 + i}"]["attempts"][0], ITEM)
    monkeypatch.setattr(m2pilot, "exact_lineage", lambda name, call: None)
    m2pilot.negatives_step(call=object())
    _pass_attempt(m2pilot.builds()["written-MED:1001"]["attempts"][-1], dict(ITEM, claim="Changed claims may hold."), gate=False)
    m2pilot.e5judges_step()
    for k in [k for k, a in m2pilot.agents().items() if a.get("task_kind") == "e5"]:
        _answer(k, {"answers": [{"index": 1, "E5": True}], "status": "done"})
    d = config.DATA / "m2" / "items"
    d.mkdir(parents=True, exist_ok=True)
    (d / "P01.json").write_text("{}")
    m2pilot._save("key.json", {"P01": {"kind": "control"}})
    m2pilot._save("item-shas.json", {"P01": "x"})
    m2pilot._save("feature-report.json", {"report": {}})


def _state(i):
    return m2pilot.build_state(m2pilot.builds()[f"written-MED:{1000 + i}"])


def test_restyle_covers_scored_items_keeps_the_change_and_is_judged_again(env, monkeypatch):
    _restyle_env(monkeypatch)
    assert [_state(i) for i in range(3)] == ["ready"] * 3
    out = m2pilot.restyle_step()
    assert out["builds"] == 2 and out["agents"] == 4 and out["reopened"] is True
    assert m2pilot.key() == {} and (m2pilot.pdir() / "key-r1.json").exists() and (m2pilot.pdir("items-r1") / "P01.json").exists()
    assert m2pilot.restyle_step() == {"stage": None, "builds": 0}
    assert [_state(i) for i in range(3)] == ["writing", "writing", "ready"]
    con, neg = (m2pilot.builds()[f"written-MED:{1000 + i}"]["attempts"][-1] for i in range(2))
    assert con["gate"] is True and neg["gate"] is False
    t0, t1 = m2pilot.task_of(con["writer"]), m2pilot.task_of(neg["writer"])
    assert "on purpose" in t1["text"] and "on purpose" not in t0["text"] and "Changed claims may hold." in t1["text"]
    assert t0["keep"] == {"taxon": "Escherichia coli", "direction": True} and t0["targets"]["data_inputs"] == 0
    assert t0["text"].count("Example claim") == 3 and any("Example claim" in x for x in t0["style_texts"])
    _pass_attempt(con, dict(ITEM, claim="New wording may hold."), gate=False)
    assert _state(0) == "rerun"                                            # a restyled control needs its gate
    _pass_attempt(neg, dict(ITEM, claim="New changed wording may hold."), gate=False)
    assert _state(1) == "e5"                                               # the earlier judges do not count
    assert m2pilot.e5judges_step()["items"] == 1
    for k in [k for k, a in m2pilot.agents().items() if a.get("task_kind") == "e5-restyle"]:
        _answer(k, {"answers": [{"index": 1, "E5": True}], "status": "done"})
    assert _state(1) == "ready"
    assert m2pilot.final_draft(m2pilot.builds()["written-MED:1001"])[1]["claim"] == "New changed wording may hold."
    assert m2pilot.rerun_step()["reasons"] == {"checker:no_gate": 1}
    again = m2pilot.builds()["written-MED:1000"]["attempts"][-1]
    assert again["gate"] is True and again["writer"] == con["writer"]


def test_a_restyling_that_fails_twice_leaves_the_checked_item(env, monkeypatch):
    _restyle_env(monkeypatch)
    m2pilot.restyle_step()
    bid = "written-MED:1000"
    first = m2pilot.builds()[bid]["attempts"][-1]
    _pass_attempt(first, dict(ITEM, claim="Bad wording may hold."), gate=False)
    _answer(first["checker"], {"verdict": "fail", "fields": ["claim"], "reason": "adds a finding"})
    assert _state(0) == "failed" and m2pilot.rewrite_step(bid)["rewritten"] is True
    new = m2pilot.builds()[bid]["attempts"][-1]
    task = m2pilot.task_of(new["writer"])
    assert new["gate"] is True and task["keep"] and "adds a finding" in task["text"] and "Example 1" in task["text"]
    _pass_attempt(new, ITEM, gate=False)
    _answer(new["checker"], {"verdict": "fail"})
    assert m2pilot.rewrite_step(bid)["rewritten"] is False and _state(0) == "ready"
    assert m2pilot.final_draft(m2pilot.builds()[bid])[1]["claim"] == ITEM["claim"]


def test_keep_problems_and_doi_references(monkeypatch):
    keep = m2items.keep_of(ITEM)
    assert m2items.keep_problems(ITEM, keep) == []
    bad = dict(ITEM, slots=dict(ITEM["slots"], taxon="Salmonella", direction_or_number="4 of 9"), data_inputs=["PRJNA1"])
    assert len(m2items.keep_problems(bad, keep)) == 3
    recs = {"pmid:1": {"source": "MED", "id": "1", "pmid": "1", "doi": "10.1/A", "title": "One."},
            "pmid:2": {"source": "MED", "id": "2", "pmid": "2", "title": "Two."}}
    monkeypatch.setattr(search, "epmc_record", lambda call, w: recs.get(w))
    refs = [{"id": "pmid:1", "title": "x"}, {"id": "pmid:2", "title": "y"}, {"id": "doi:10.2/b", "title": "z"}]
    got, dropped = m2items.doi_references(None, refs)
    assert dropped == 1 and [r["title"] for r in got] == ["One.", "z"] and all(r["id"].startswith("doi:") for r in got)


def test_build_written_fills_data_inputs_only_for_restyled_items(env, monkeypatch):
    monkeypatch.setattr(m2pilot, "exact_lineage", lambda name, call: None)
    monkeypatch.setattr(m2items, "negative_inputs", lambda call, src, taxon, n: ["PRJNA123456"][:n])
    monkeypatch.setattr(m2pilot, "final_draft", lambda b: ("W001", dict(ITEM)))
    b = {"build": "b", "source": "MED:1", "role": "control", "targets": {"data_inputs": 1}, "attempts": []}
    assert m2pilot.build_written(b, None)[0]["data_inputs"] == []
    b["attempts"] = [{"phase": "restyle", "writer": "W", "checker": "C", "gate": True}]
    item, errs = m2pilot.build_written(b, None)
    assert errs == [] and item["data_inputs"] == ["PRJNA123456"]


def test_style_examples_are_undrawn_entries(env, monkeypatch):
    from conjcheck import m2draw
    monkeypatch.setattr(m2draw, "real_draw", lambda: (list(range(1, 40)), {}))
    monkeypatch.setattr(m2draw, "build_real_item", lambda n: dict(ITEM, n=n))
    monkeypatch.setattr(m2draw, "screen_item", lambda it: "skip" if it["n"] == 39 else "clear")
    m2pilot._save("real.json", {"numbers": list(range(1, 16)), "next_position": 20})
    assert [e["n"] for e in m2pilot.style_examples()] == list(range(38, 26, -1))
