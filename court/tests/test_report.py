import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import vocab  # noqa: E402
from court import stage  # noqa: E402
from court.report import report  # noqa: E402

V = vocab.load()


def row(i, place="AGENT_TRANSCRIPT", kind="API_KEY", how="ECHO", real=False, masked=False,
        path="~/.claude/projects/x/a.jsonl", line=3):
    return {"v": 1, "id": f"F-{i}", "agent_ref": "AGENT_1", "place": place, "kind": kind, "how": how,
            "masked": masked, "real": real, "path": path, "line": line}


def write(tmp_path, rows):
    p = tmp_path / "findings.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    return p


def test_load_rejects_unknown_key_and_word(tmp_path):
    bad = row(1)
    bad["value"] = "x"
    with pytest.raises(ValueError):
        report.load_findings(write(tmp_path, [bad]), V)
    with pytest.raises(ValueError):
        report.load_findings(write(tmp_path, [row(1, place="NOWHERE")]), V)


def test_every_vocabulary_place_and_kind_has_a_fix():
    for place in V["place"]:
        for kind in V["kind"]:
            assert report.fix_line(row(1, place=place, kind=kind))


def test_fix_lines_by_place():
    assert "Developer Watchtower covers this" in report.fix_line(row(1, place="ENV_FILE", path="/p/.env"))
    assert "Watchtower" not in report.fix_line(row(1, kind="PRIVATE_KEY"))  # agent copy: Watchtower never sees it
    assert "Shell Plugins" in report.fix_line(row(1, place="ENV_FILE", path="/h/.zshrc"))
    assert "op" in report.fix_line(row(1, place="AGENT_CONFIG"))
    assert "env block" in report.fix_line(row(1, place="AGENT_CONFIG"))
    assert "let the agent ask" in report.fix_line(row(1, place="AGENT_CONFIG", kind="RISKY_PERMISSION"))
    assert "Environments MCP server" in report.fix_line(row(1))


def test_non_object_and_wrong_types_rejected(tmp_path):
    for bad in ("5", '"x"', "[1,2]", json.dumps({**row(1), "real": "yes"})):
        p = tmp_path / "f.jsonl"
        p.write_text(bad + "\n")
        with pytest.raises(ValueError):
            report.load_findings(p, V)


def test_six_hook_templates_one_per_how():
    assert set(report.HOOKS) == set(V["how"])


def test_stage_redacts_every_path():
    rows = [row(1, path="/Users/me/.claude/projects/-projects-acme/a.jsonl"),
            row(2, path="/Users/me/work/acme/.env", place="ENV_FILE")]
    text = report.render_text(rows, stage=True)
    assert "acme" not in text
    assert "acme" not in report.render_json(rows, stage=True)


def test_json_and_text_have_table_and_no_values():
    rows = [row(1, real=True), row(2, masked=True)]
    rep = json.loads(report.render_json(rows))
    assert rep["total"] == 2 and rep["real"] == 1 and rep["masked"] == 1
    assert rep["table"] == [{"place": "AGENT_TRANSCRIPT", "kind": "API_KEY", "count": 2}]
    text = report.render_text(rows)
    assert "The one REAL Finding:" in text and "names only" in text


def test_zero_real_findings_is_said_plainly():
    assert "No REAL Findings" in report.render_text([row(1)])
    assert "No REAL Findings" in report.render_text([])


def test_hook_pattern_ids_match_vocab_exactly():
    import re
    named = {i for t in report.HOOKS.values() for i in re.findall(r"\b[A-Z][A-Z0-9_]{3,}\b", t)}
    ids = {p["id"] for p in V["patterns"]}
    assert ids <= named, f"patterns no hook names: {sorted(ids - named)}"
    assert not {n for n in named if n in ids} - ids


def test_stage_never_shows_card_kind_findings_but_no_stage_does():
    rows = [row(1), row(2, kind="CARD_NUMBER"), row(3, kind="CARD_CVV"), row(4, kind="CARD_EXPIRY")]
    staged = report.render_text(rows, stage=True) + report.render_json(rows, stage=True)
    assert "CARD" not in staged and "Copies found: 1" in staged
    assert "CARD_NUMBER" in report.render_text(rows, stage=False)


def test_every_card_kind_in_the_vocabulary_is_hidden_on_stage():
    cards = {k for k in V["kind"] if k.startswith("CARD_")}
    assert cards and cards == set(stage.CARD_KINDS)
