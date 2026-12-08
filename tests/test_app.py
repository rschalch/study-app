"""Tests with made-up fixtures (never his real answers)."""
import datetime
import json

import pytest
from fastapi.testclient import TestClient

from study_app import grader, progress, wiki_export
from study_app.wiki_import import build

TRAIL = """
| Nº | ID | Nível | Matéria | Tipo | Tema | Pergunta | Refeitas |
|---|---|---|---|---|---|---|---|
| PL-J01 | X1 | junior | Linguagem Python | conceito | a | Pergunta um? |  |
| PL-J02 | PL-J02 | junior | Linguagem Python | conceito | b | Pergunta dois? | PL-J02-R1 |
| PL-M01 | PL-M01 | mid-senior | Linguagem Python | conceito | c | Pergunta três? |  |
| TP-J01 | TP-J01 | junior | Testes em Python | conceito | d | Pergunta quatro? |  |
"""
BANK = """
| ID | Pergunta | Resultado | Resposta | Faltou |
|---|---|---|---|---|
| X1 | um | acerto | 'resposta x' |  |
| PL-J02 | 2026-01-01 | dois | parcial | 'meia' | faltou algo |
| PL-J02-R1 | 2026-01-10 | dois | acerto | 'inteira' | nada |
"""


@pytest.fixture
def wiki(tmp_path):
    (tmp_path / "trilha-de-especialista.md").write_text(TRAIL)
    (tmp_path / "banco-de-perguntas.md").write_text(BANK)
    return tmp_path


def test_import_takes_latest_attempt(wiki):
    d = build(str(wiki), today="2026-01-15")
    j = d["subjects"]["python_language"]["levels"]["junior"]
    assert j["PL-J01"]["grade"] == "right" and j["PL-J01"]["date"] == ""
    assert j["PL-J02"]["grade"] == "right" and j["PL-J02"]["date"] == "2026-01-10"
    assert [h["grade"] for h in j["PL-J02"]["history"]] == ["partial", "right"]
    assert d["subjects"]["python_language"]["levels"]["mid_senior"]["PL-M01"]["grade"] == "not_asked"
    assert len(d["subjects"]) == 19


def test_next_question_finishes_level_first(wiki):
    d = build(str(wiki))
    assert progress.next_question(d["subjects"]["python_language"])[:2] == ("mid_senior", "PL-M01")
    d["subjects"]["python_language"]["levels"]["junior"]["PL-J01"]["grade"] = "partial"
    assert progress.next_question(d["subjects"]["python_language"], datetime.date(2026, 2, 1)) == ("junior", "PL-J01", True)


def test_estimate_uses_recent_pace(wiki):
    d = build(str(wiki))
    e = progress.estimate(d, today=datetime.date(2026, 1, 20), window_days=28)
    assert (e["total"], e["done"], e["counted_in_window"]) == (4, 2, 1)
    assert e["pace_per_week"] == 0.2 and e["weeks_left"] == 8.0


@pytest.fixture
def client(wiki, tmp_path, monkeypatch):
    path = tmp_path / "study.json"
    path.write_text(json.dumps(build(str(wiki))))
    monkeypatch.setenv("STUDY_APP_DATA", str(path))
    import importlib
    from study_app import main
    importlib.reload(main)
    monkeypatch.setattr(grader, "grade", lambda q, a, g="", settings=None: {"grade": "partial", "verdict": "Partial.", "explanation": "| a | b |\n|---|---|\n| 1 | 2 |", "missing": "x"})
    monkeypatch.setattr(grader, "phrase", lambda q, settings=None: "Question in English?")
    monkeypatch.setattr(main, "EXPORTS", str(tmp_path / "exports"))
    return TestClient(main.app), path


def test_answer_flow_and_export(client):
    c, path = client
    nxt = c.get("/api/next").json()
    assert nxt["number"] == "PL-M01" and not nxt["retry"]
    assert c.post("/api/phrase/PL-M01").json()["question_en"] == "Question in English?"
    r = c.post("/api/answer", json={"number": "PL-M01", "answer": "my answer"}).json()
    assert r["attempt_id"] == "PL-M01" and r["grade"] == "partial"
    assert c.get("/api/next").json()["subject"] == "python_testing"
    c.post("/api/notes", json={"number": "PL-M01", "text": "remember"})
    saved = json.loads(path.read_text())["subjects"]["python_language"]["levels"]["mid_senior"]["PL-M01"]
    assert saved["notes"] == "remember" and saved["history"][-1]["source"] == "app"
    ex = c.post("/api/export").json()
    assert ex["rows"] == 1 and "| PL-M01 |" in open(ex["path"]).read()
    assert c.post("/api/export").json()["rows"] == 0


def test_rotation_skip(client):
    c, _ = client
    c.post("/api/rotation/skip", json={"subject": "python_language", "skip": True})
    assert c.get("/api/next").json()["subject"] == "python_testing"


def test_settings_default_and_change(client):
    c, _ = client
    s = c.get("/api/settings").json()["settings"]
    assert (s["model"], s["effort"]) == ("claude-opus-5-5", "high")
    assert c.post("/api/settings", json={"model": "claude-sonnet-5-5", "effort": "max"}).status_code == 200
    assert c.get("/api/settings").json()["settings"]["model"] == "claude-sonnet-5-5"
    assert c.post("/api/settings", json={"model": "gpt", "effort": "high"}).status_code == 400


def test_command_carries_model_and_effort(monkeypatch):
    seen = {}

    class P:
        stdout = '{"is_error": false, "structured_output": {"question_en": "Q?"}}'
        stderr = ""

    def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return P()
    monkeypatch.setattr(grader.subprocess, "run", fake_run)
    monkeypatch.setattr(grader.shutil, "which", lambda name: "/bin/claude")
    assert grader.phrase("Pergunta?") == "Q?"
    cmd = seen["cmd"]
    assert cmd[cmd.index("--model") + 1] == "claude-opus-5-5" and cmd[cmd.index("--effort") + 1] == "high"


def test_ui_settings_partial_update(client):
    c, _ = client
    s = c.get("/api/settings").json()["settings"]
    assert (s["theme"], s["font_size"], s["estimate_window"], s["show_original"]) == ("system", "medium", 28, True)
    s = c.post("/api/settings", json={"theme": "ember"}).json()["settings"]
    assert s["theme"] == "ember" and s["model"] == "claude-opus-5-5"
    assert c.post("/api/settings", json={"theme": "neon"}).status_code == 400
    c.post("/api/settings", json={"estimate_window": 56})
    assert c.get("/api/overview").json()["estimate"]["window_days"] == 56


def test_plain_shape_is_accepted(tmp_path, monkeypatch):
    """The shape from the first request: subject > level > question: value."""
    plain = {"python_language": {"junior": {"question 1": "What is a list?",
                                            "question 2": {"question": "What is a dict?", "grade": "right", "date": "2026-01-01"}},
                                 "specialist": {}},
             "postgresql": {"junior": {"question 1": "What is a JOIN?"}}}
    path = tmp_path / "plain.json"
    path.write_text(json.dumps(plain))
    monkeypatch.setenv("STUDY_APP_DATA", str(path))
    import importlib
    from study_app import main
    importlib.reload(main)
    c = TestClient(main.app)
    o = c.get("/api/overview").json()
    assert [s["key"] for s in o["subjects"]] == ["python_language", "postgresql"]
    assert o["subjects"][0]["name"] == "Python Language" and o["levels"] == ["junior", "specialist"]
    assert c.get("/api/next").json()["question"] == "What is a list?"
    st = c.get("/api/settings").json()
    assert [s["key"] for s in st["subjects"]] == ["python_language", "postgresql"]
    assert "plum" in st["options"]["themes"] and st["options"]["defaults"]["model"] == "claude-opus-5-5"


def test_editor_operations(client):
    c, path = client
    r = c.post("/api/edit", json={"op": "add_question", "subject": "python_language", "level": "junior", "question": "New one?"})
    assert r.json()["number"] == "PL-J03"
    c.post("/api/edit", json={"op": "update_question", "number": "PL-J03", "question": "Edited?"})
    c.post("/api/edit", json={"op": "move_question", "number": "PL-J03", "level": "senior"})
    d = json.loads(path.read_text())
    assert d["subjects"]["python_language"]["levels"]["senior"]["PL-J03"]["question"] == "Edited?"
    # answered question needs confirmation
    assert c.post("/api/edit", json={"op": "delete_question", "number": "PL-J02"}).status_code == 400
    assert c.post("/api/edit", json={"op": "delete_question", "number": "PL-J02", "confirm": True}).status_code == 200
    r = c.post("/api/edit", json={"op": "add_subject", "key": "Rust Basics"})
    assert r.json()["key"] == "rust_basics"
    c.post("/api/edit", json={"op": "move_subject", "key": "rust_basics", "direction": "up"})
    keys = [s["key"] for s in c.get("/api/overview").json()["subjects"]]
    assert keys[-2:] == ["rust_basics", "information_security"]
    assert list((path.parent / "backups").glob("*.json"))


def test_import_merge_keeps_answers_and_replace(client):
    c, path = client
    plain = {"python_language": {"junior": {"PL-J01": "Reworded one?", "question 9": "Brand new?"}},
             "rust": {"junior": {"question 1": "What is ownership?"}}}
    r = c.post("/api/import", json={"text": json.dumps(plain), "mode": "merge"}).json()
    assert (r["added"], r["updated"]) == (2, 1)
    q = json.loads(path.read_text())["subjects"]["python_language"]["levels"]["junior"]["PL-J01"]
    assert q["question"] == "Reworded one?" and q["grade"] == "right" and q["history"]
    r = c.post("/api/import", json={"text": json.dumps(plain), "mode": "replace"}).json()
    assert r["questions"] == 3
    assert c.post("/api/import", json={"text": "{bad json", "mode": "merge"}).status_code == 400


def test_raw_options_validation(client):
    c, _ = client
    text = c.get("/api/raw/options").json()["text"]
    assert c.put("/api/raw/options", json={"text": text, "check_only": True}).status_code == 200
    bad = json.loads(text); bad["defaults"]["theme"] = "neon"
    r = c.put("/api/raw/options", json={"text": json.dumps(bad), "check_only": True})
    assert r.status_code == 400 and "defaults.theme" in r.json()["detail"]
