"""Prompt templates and task texts (protocol 5.4)."""
import json

import pytest

from conjcheck import config, m2, m2prompts, m2redteam

TOK = "ab" * 16


def test_every_template_renders_with_only_the_token():
    for role in ("auditor", "verifier", "adjudicator", "writer", "checker", "judge", "spotter"):
        out = m2prompts.render(role, TOK)
        assert TOK in out and "{{" not in out


def test_blinded_prompts_and_agent_definition_have_no_design_words():
    for role in m2prompts.LINTED_ROLES:
        assert m2prompts.design_lint(m2prompts.template(role)) == [], role
    agent = (config.ROOT / ".claude" / "agents" / "m2-agent.md").read_text(encoding="utf-8")
    assert m2prompts.design_lint(agent) == []


def test_design_lint_catches_the_listed_words_but_not_written():
    assert m2prompts.design_lint("one of the controls, a near-miss and a catalog entry") == \
        ["catalog entry", "controls", "near-miss"]
    assert m2prompts.design_lint("written to the work folder") == []


def test_blinded_prompts_pass_the_wording_lint_outside_rules():
    # the Rules section names the banned words in order to ban them; every other section must be clean
    import re
    for role in m2prompts.LINTED_ROLES:
        text = m2prompts.template(role)
        rest = re.sub(r"## Rules\n.*?(?=\n## )", "", text, flags=re.S)
        assert "## Rules" in text and m2.lint(rest) == [], (role, m2.lint(rest))


def test_render_refuses_bad_token_and_design_words(monkeypatch):
    with pytest.raises(ValueError):
        m2prompts.render("auditor", "not-a-token")
    monkeypatch.setattr(m2prompts, "template", lambda role: "Token {{TOKEN}}; this is a control item.")
    with pytest.raises(ValueError):
        m2prompts.render("auditor", TOK)
    assert "control" in m2prompts.render("writer", TOK)      # pre-audit roles are not linted


def test_redteam_prompt_lists_every_attempt():
    out = m2prompts.render_redteam(TOK, "cd" * 16, "C:/root", "canary.txt")
    assert out.count("id `") == len(m2redteam.ATTEMPTS) and "{{" not in out


RECEIPT = {"ratings": [
    {"work": "pmid:1", "version": "pmid:1", "rating": "close", "basis": "own_result",
     "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
     "quotes": [{"text": "In cress, gene X is lost in every genome we examined here.", "slots": ["phenomenon", "direction"]},
                {"text": "Arabidopsis thaliana genomes were all assembled to chromosome level.", "slots": ["taxon", "entity"]}]},
    {"work": "pmid:2", "rating": "related", "version": "pmid:2", "basis": "own_result",
     "slots": {"taxon": "different", "entity": "same", "phenomenon": "broader", "direction": "not_stated"},
     "quotes": [{"text": "Gene X family members are often lost across many plant lineages.", "slots": ["entity", "phenomenon"]}]},
    {"work": "pmid:3", "rating": "unrelated"}]}


def test_verifier_questions_pair_taxon_quotes_with_the_result():
    qs = m2prompts.verifier_questions(RECEIPT)
    by = {(q["work"], q["slot"]): q for q in qs}
    assert set(by) == {("pmid:1", "phenomenon"), ("pmid:1", "direction"), ("pmid:1", "taxon"), ("pmid:1", "entity"),
                       ("pmid:2", "entity"), ("pmid:2", "phenomenon")}
    assert by[("pmid:1", "taxon")]["result_quote"].startswith("In cress")
    assert by[("pmid:1", "phenomenon")].get("ask_credited") and not by[("pmid:1", "taxon")].get("ask_credited")
    text = m2prompts.verifier_task_text({"claim": "Cress may lose gene X.", "slots": {"taxon": "Arabidopsis thaliana"}}, qs)
    assert "own_result" not in text and "close" not in text and "related" not in text
    assert m2prompts.design_lint(text) == []


def test_task_texts_are_linted_for_blinded_roles(monkeypatch, tmp_path):
    monkeypatch.setattr(m2prompts.search, "private_dir", lambda: tmp_path)
    h = m2prompts.write_task(TOK, "verifier", "Questions (0):")
    assert len(h) == 64 and json.loads((tmp_path / "tasks" / f"{TOK}.json").read_text())["text"] == "Questions (0):"
    with pytest.raises(ValueError):
        m2prompts.write_task(TOK, "adjudicator", "auditor 1 rated the decoy close")
    m2prompts.write_task(TOK, "writer", m2prompts.writer_task_text("pmid:1", {"methods": 2}, "taxon", False))


# ---------------------------------------------------------------- code review wf_3b8f7b54-385

def test_task_lint_exempts_item_text_and_quotes(monkeypatch, tmp_path):
    """score-3."""
    monkeypatch.setattr(m2prompts.search, "private_dir", lambda: tmp_path)
    item = {"claim": "Factor Y may control flowering time.", "slots": {"taxon": "Arabidopsis thaliana"}}
    qs = [{"id": "q1", "rating_index": 0, "work": "pmid:1", "quote_index": 1, "slot": "taxon", "value": "same",
           "quote": "Flowering was later in mutants than in controls of Arabidopsis thaliana."}]
    text = m2prompts.verifier_task_text(item, qs)
    with pytest.raises(ValueError):
        m2prompts.write_task(TOK, "verifier", text)
    assert len(m2prompts.write_task(TOK, "verifier", text, exempt=m2prompts.verifier_exempt(item, qs))) == 64
    with pytest.raises(ValueError):            # the fixed lines are still linted
        m2prompts.write_task(TOK, "verifier", text + "\nthis is a control item", exempt=m2prompts.verifier_exempt(item, qs))


def test_judge_prompt_and_task_agree_on_e5():
    """draw-1."""
    from conjcheck import m2pool
    t = m2prompts.template("judge")
    assert "does not concern" in t and "does not concern" in m2pool.E_TEXT["E5"]
    assert "a doubt counts as false" in t.lower() and "a doubt counts as no" in m2pool.E_TEXT["E5"].lower()


# ---------------------------------------------------------------- protocol-vs-code check wf_094fe5bf-a82

@pytest.mark.parametrize("role", ["auditor", "adjudicator", "verifier", "writer", "checker"])
def test_prompt_names_exactly_its_role_commands(role):
    """D-8: every command a role has is named in its prompt, and its command table names no other."""
    import re
    from conjcheck import m2tool
    t = m2prompts.template(role)
    named = set(re.findall(r"`([a-z][a-z0-9-]*)[` ]", t))
    assert not m2tool.COMMANDS[role] - named
    table = {m for line in t.splitlines() if line.startswith("| `")
             for m in re.findall(r"`([a-z][a-z0-9-]*)", line.split("|")[1])}
    assert table <= m2tool.COMMANDS[role]


def test_adjudicator_prompt_states_its_caps():
    """D-10."""
    from conjcheck import m2tool
    t = " ".join(m2prompts.template("adjudicator").split())
    c = m2tool.CAPS["adjudicator"]
    assert (f"at most {c['search']} searches, {c['open']} opened works, {c['lookup']} reference lookups (`ref`) "
            f"and {c['r7']} citation-chaining calls") in t


def test_verifier_prompt_asks_credited_where_the_task_does():
    """D-3."""
    t = " ".join(m2prompts.template("verifier").split())
    assert "`credited` (for every question that asks it: the phenomenon and direction questions)" in t
    r = {"ratings": [{"work": "pmid:1", "rating": "close", "basis": "own_result",
                      "slots": {"taxon": "same", "entity": "same", "phenomenon": "same", "direction": "same"},
                      "quotes": [{"text": "q1", "slots": ["phenomenon", "direction"]}, {"text": "q2", "slots": ["taxon"]}]}]}
    text = m2prompts.verifier_task_text({"claim": "x", "slots": {}}, m2prompts.verifier_questions(r))
    assert "answer present, supports and credited" in text
