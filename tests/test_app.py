"""Tests with made-up fixtures only."""
import datetime
import json

import pytest
from fastapi.testclient import TestClient

from study_app import grader, progress
from study_app.store import normalize


def sample():
    """Made-up data: two subjects, a right answer, a retry that became right, unasked questions."""
    return normalize({"subjects": {
        "python_language": {"name": "Python Language", "prefix": "PL", "levels": {
            "junior": {
                "PL-J01": {"question": "Question one?", "grade": "right", "date": "",
                           "history": [{"id": "X1", "date": "", "grade": "right", "answer": "x", "source": "import"}]},
                "PL-J02": {"question": "Question two?", "grade": "right", "date": "2026-01-10",
                           "history": [{"id": "PL-J02", "date": "2026-01-01", "grade": "partial", "answer": "half", "source": "import"},
                                       {"id": "PL-J02-R1", "date": "2026-01-10", "grade": "right", "answer": "whole", "source": "import"}]}},
            "mid_senior": {"PL-M01": {"question": "Question three?"}}}},
        "python_testing": {"name": "Python Testing", "prefix": "TP", "levels": {
            "junior": {"TP-J01": {"question": "Question four?"}}}},
    }})


def test_next_question_finishes_level_first():
    d = sample()
    assert progress.next_question(d["subjects"]["python_language"])[:2] == ("mid_senior", "PL-M01")
    d["subjects"]["python_language"]["levels"]["junior"]["PL-J01"]["grade"] = "partial"
    assert progress.next_question(d["subjects"]["python_language"], datetime.date(2026, 2, 1)) == ("junior", "PL-J01", True)


def test_estimate_uses_recent_pace():
    d = sample()
    e = progress.estimate(d, today=datetime.date(2026, 1, 20), window_days=28)
    assert (e["total"], e["done"], e["counted_in_window"]) == (4, 2, 1)
    assert e["pace_per_week"] == 0.2 and e["weeks_left"] == 8.0


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "study.json"
    path.write_text(json.dumps(sample()))
    monkeypatch.setenv("STUDY_APP_DATA", str(path))
    monkeypatch.setenv("STUDY_APP_DB", str(tmp_path / "answers.db"))
    import importlib
    from study_app import main
    importlib.reload(main)
    monkeypatch.setattr(grader, "grade", lambda q, a, g="", settings=None: {"grade": "partial", "verdict": "Partial.", "explanation": "| a | b |\n|---|---|\n| 1 | 2 |", "missing": "x"})
    monkeypatch.setattr(grader, "phrase", lambda q, settings=None: "Question in English?")
    return TestClient(main.app), path


def test_answer_flow(client):
    c, path = client
    nxt = c.get("/api/next").json()
    assert nxt["number"] == "PL-M01" and not nxt["retry"]
    assert c.post("/api/phrase", json={"number": "PL-M01", "subject": "python_language"}).json()["question_en"] == "Question in English?"
    r = c.post("/api/answer", json={"number": "PL-M01", "answer": "my answer"}).json()
    assert r["attempt_id"] == "PL-M01" and r["grade"] == "partial"
    assert c.get("/api/next").json()["subject"] == "python_testing"
    c.post("/api/notes", json={"number": "PL-M01", "text": "remember"})
    saved = json.loads(path.read_text())["subjects"]["python_language"]["levels"]["mid_senior"]["PL-M01"]
    assert saved["notes"] == "remember" and saved["history"][-1]["source"] == "app"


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
    monkeypatch.setenv("STUDY_APP_DB", str(tmp_path / "answers.db"))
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
    c.post("/api/edit", json={"op": "move_question", "number": "PL-J03", "level": "mid_senior"})
    d = json.loads(path.read_text())
    assert d["subjects"]["python_language"]["levels"]["mid_senior"]["PL-J03"]["question"] == "Edited?"
    # answered question needs confirmation
    assert c.post("/api/edit", json={"op": "delete_question", "number": "PL-J02"}).status_code == 400
    assert c.post("/api/edit", json={"op": "delete_question", "number": "PL-J02", "confirm": True}).status_code == 200
    r = c.post("/api/edit", json={"op": "add_subject", "key": "Rust Basics"})
    assert r.json()["key"] == "rust_basics"
    c.post("/api/edit", json={"op": "move_subject", "key": "rust_basics", "direction": "up"})
    keys = [s["key"] for s in c.get("/api/overview").json()["subjects"]]
    assert keys == ["python_language", "rust_basics", "python_testing"]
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


def test_registry_lists_records_app_answers_and_documents(client):
    c, path = client
    d = json.loads(path.read_text())
    d["records"] = [{"section": "Old", "id": "R1", "date": "2026-01-02", "question": "Old q?", "result": "esqueceu",
                     "grade": "forgot", "answer": "", "note": "forgot the name"}]
    d["journal"] = [{"date": "2026-01-03", "kind": "anotado", "section": "S", "text": "note text"}]
    d["documents"] = [{"file": "plan.md", "title": "Plan", "markdown": "# Plan\n- item"}]
    path.write_text(json.dumps(d))
    c.post("/api/answer", json={"number": "PL-M01", "answer": "my answer"})
    r = c.get("/api/registry").json()
    ids = [a["id"] for a in r["answers"]]
    assert "R1" in ids and "PL-M01" in ids and "PL-J02-R1" in ids
    assert next(a for a in r["answers"] if a["id"] == "R1")["grade"] == "forgot"
    assert r["journal"][0]["text"] == "note text" and r["documents"][0]["title"] == "Plan"
    assert c.get("/api/document/0").json()["markdown"].startswith("# Plan")
    assert c.get("/api/document/5").status_code == 404


def test_grader_gets_past_answers(client, monkeypatch):
    c, path = client
    seen = {}
    monkeypatch.setattr(grader, "grade", lambda q, a, past="", settings=None: seen.update(past=past) or
                        {"grade": "wrong", "verdict": "Wrong.", "explanation": "x", "missing": "forgot the yield keyword"})
    c.post("/api/answer", json={"number": "PL-J01", "answer": "first try"})
    c.post("/api/answer", json={"number": "PL-J01", "answer": "second try"})
    assert "Earlier attempts at THIS question" in seen["past"]
    assert "first try" in seen["past"] and "forgot the yield keyword" in seen["past"]
    # other answers in the same subject are listed too, right AND wrong
    assert "Question two?" in seen["past"] and "partial" in seen["past"] and "| right |" in seen["past"]
    assert "Totals in this subject by grade" in seen["past"]
    # every attempt is stored with its feedback
    h = json.loads(path.read_text())["subjects"]["python_language"]["levels"]["junior"]["PL-J01"]["history"]
    assert [x["answer"] for x in h[-2:]] == ["first try", "second try"] and h[-1]["id"] == "PL-J01-R2"


def test_answers_are_kept_after_the_question_is_deleted(client):
    c, path = client
    c.post("/api/answer", json={"number": "PL-M01", "answer": "kept forever"})
    c.post("/api/edit", json={"op": "delete_question", "number": "PL-M01", "confirm": True})
    r = c.get("/api/registry").json()
    a = next(a for a in r["answers"] if a["id"] == "PL-M01")
    assert a["answer"] == "kept forever" and a["subject"] == "Python Language" and a["level"] == "mid_senior"
    # imported answers are categorized too
    j2 = [a for a in r["answers"] if a["id"] == "PL-J02"][0]
    assert (j2["grade"], j2["level"]) == ("partial", "junior")


def test_stats_for_charts(client):
    c, _ = client
    st = c.get("/api/stats").json()
    assert st["answers_total"] == 3 and st["answers_by_grade"] == {"right": 2, "partial": 1}
    assert st["answers_undated"] == 1 and [w["week"] for w in st["weeks"]] == ["2025-12-29", "2026-01-05"]
    pl = next(s for s in st["subjects"] if s["key"] == "python_language")
    assert pl["levels"]["junior"] == {"total": 2, "by_grade": {"right": 2}} and pl["working_level"] == "mid_senior"
    assert st["done_dates"] == ["2026-01-10"]


def test_notebook_add_edit_filter_delete(client):
    c, path = client
    n = c.post("/api/notebook", json={"title": "GIL", "body": "one thread runs Python at a time", "subject": "python_language",
                                      "level": "mid_senior", "pinned": True}).json()
    assert n["id"] and n["created"]
    assert c.post("/api/notebook", json={"title": "", "body": ""}).status_code == 400
    assert c.post("/api/notebook", json={"title": "x", "subject": "nope"}).status_code == 400
    c.put(f"/api/notebook/{n['id']}", json={"title": "GIL", "body": "edited", "subject": "python_language", "level": "junior"})
    c.post("/api/notes", json={"number": "PL-J01", "text": "question note"})
    items = c.get("/api/notebook").json()["items"]
    mine = next(i for i in items if i["id"] == n["id"])
    assert (mine["body"], mine["level"], mine["pinned"]) == ("edited", "junior", False)
    q = next(i for i in items if i["id"] == "question:python_language:PL-J01")
    assert q["kind"] == "question" and q["subject"] == "python_language" and q["level"] == "junior"
    # editing and deleting a question note goes back to the question
    c.put("/api/notebook/question:python_language:PL-J01", json={"body": "changed"})
    assert json.loads(path.read_text())["subjects"]["python_language"]["levels"]["junior"]["PL-J01"]["notes"] == "changed"
    c.delete("/api/notebook/question:python_language:PL-J01")
    c.delete(f"/api/notebook/{n['id']}")
    assert c.get("/api/notebook").json()["items"] == []


# ---- fixes from the code review (one test per confirmed bug) ----

def make_client(tmp_path, monkeypatch, data, grade=None):
    path = tmp_path / "s.json"
    path.write_text(json.dumps(data))
    monkeypatch.setenv("STUDY_APP_DATA", str(path))
    monkeypatch.setenv("STUDY_APP_DB", str(tmp_path / "a.db"))
    import importlib
    from study_app import main
    importlib.reload(main)
    monkeypatch.setattr(grader, "grade", grade or (lambda q, a, past="", settings=None:
                        {"grade": "partial", "verdict": "Partial.", "explanation": "x", "missing": "y"}))
    monkeypatch.setattr(grader, "phrase", lambda q, settings=None: "EN: " + q)
    return TestClient(main.app), path, main


def test_b1_same_number_in_two_subjects(tmp_path, monkeypatch):
    c, path, _ = make_client(tmp_path, monkeypatch, {"python": {"junior": {"question 1": "list vs tuple?"}},
                                                     "sql": {"junior": {"question 1": "what is a JOIN?"}}})
    c.post("/api/rotation/skip", json={"subject": "python", "skip": True})
    n = c.get("/api/next").json()
    assert (n["subject"], n["number"]) == ("sql", "question 1")
    assert c.post("/api/phrase", json={"number": n["number"], "subject": n["subject"]}).json()["question_en"] == "EN: what is a JOIN?"
    c.post("/api/answer", json={"number": n["number"], "subject": n["subject"], "answer": "rows in both"})
    d = json.loads(path.read_text())["subjects"]
    assert len(d["sql"]["levels"]["junior"]["question 1"]["history"]) == 1
    assert d["python"]["levels"]["junior"]["question 1"]["history"] == []
    # without the subject the app refuses to guess
    assert c.post("/api/phrase", json={"number": "question 1"}).status_code == 409
    # the same number answered in both subjects: both answers are kept
    c.post("/api/answer", json={"number": "question 1", "subject": "python", "answer": "a tuple is immutable"})
    kept = [a["answer"] for a in c.get("/api/registry").json()["answers"]]
    assert "rows in both" in kept and "a tuple is immutable" in kept


def test_b2_change_made_during_grading_is_kept(tmp_path, monkeypatch):
    holder = {}

    def slow_grade(q, a, past="", settings=None):
        # while "Claude" is grading, the user saves a note and changes the theme
        holder["c"].post("/api/notebook", json={"title": "written while grading", "body": "x"})
        holder["c"].post("/api/settings", json={"theme": "plum"})
        return {"grade": "right", "verdict": "Right.", "explanation": "x", "missing": "-"}
    c, path, _ = make_client(tmp_path, monkeypatch, {"a": {"junior": {"A1": "q?"}}}, slow_grade)
    holder["c"] = c
    c.post("/api/answer", json={"number": "A1", "subject": "a", "answer": "ans"})
    d = json.loads(path.read_text())
    assert [n["title"] for n in d["notes"]] == ["written while grading"]
    assert d["settings"]["theme"] == "plum"
    assert d["subjects"]["a"]["levels"]["junior"]["A1"]["grade"] == "right"


def test_b3_deleted_number_is_never_reused(tmp_path, monkeypatch):
    c, path, _ = make_client(tmp_path, monkeypatch, {"subjects": {"py": {"name": "Py", "prefix": "PL",
                                                     "levels": {"junior": {"PL-J01": {"question": "q1"}}}}}})
    c.post("/api/answer", json={"number": "PL-J01", "subject": "py", "answer": "first"})
    c.post("/api/edit", json={"op": "delete_question", "number": "PL-J01", "subject": "py", "confirm": True})
    r = c.post("/api/edit", json={"op": "add_question", "subject": "py", "level": "junior", "question": "brand new"}).json()
    assert r["number"] == "PL-J02"
    c.post("/api/answer", json={"number": r["number"], "subject": "py", "answer": "second"})
    assert {"first", "second"} <= {a["answer"] for a in c.get("/api/registry").json()["answers"]}


def test_b3_answer_is_kept_even_if_its_id_is_taken(tmp_path, monkeypatch):
    c, path, main = make_client(tmp_path, monkeypatch, {"a": {"junior": {"A1": "q?"}}})
    main.answers.add({"attempt_id": "A1", "number": "A1", "subject": "a", "question": "old", "grade": "wrong",
                      "source": "app", "section": "Trail"})
    r = c.post("/api/answer", json={"number": "A1", "subject": "a", "answer": "new one"}).json()
    assert r["attempt_id"].startswith("A1@")
    assert "new one" in [a["answer"] for a in c.get("/api/registry").json()["answers"]]


def test_b4_skipped_subject_does_not_restart_the_rotation(tmp_path, monkeypatch):
    data = {k: {"junior": {k.upper() + "1": "q" + k}} for k in "abcd"}
    c, _, _ = make_client(tmp_path, monkeypatch, data)
    c.post("/api/rotation/skip", json={"subject": "c", "skip": True})
    order = []
    for _ in range(4):
        order.append(c.get("/api/next").json()["subject"])
        c.post("/api/skip-question")
    assert order == ["a", "b", "d", "a"]


def test_b5_bad_dates(tmp_path, monkeypatch):
    bad = {"a": {"junior": {"A1": {"question": "q", "grade": "right",
                                   "history": [{"id": "A1", "date": "07/12/2026", "grade": "right", "answer": "x"}]}}}}
    c, _, _ = make_client(tmp_path, monkeypatch, bad)
    # a file that already has one: screens still work, the date counts as undated
    assert c.get("/api/overview").status_code == 200 and c.get("/api/stats").status_code == 200
    assert c.get("/api/stats").json()["answers_undated"] == 1
    # importing one is refused with a clear message
    r = c.post("/api/import", json={"text": json.dumps(bad), "mode": "merge"})
    assert r.status_code == 400 and "YYYY-MM-DD" in r.json()["detail"]


def test_b9_editing_a_question_drops_the_old_english_wording(tmp_path, monkeypatch):
    c, _, _ = make_client(tmp_path, monkeypatch, {"a": {"junior": {"A1": "old wording"}}})
    c.post("/api/phrase", json={"number": "A1", "subject": "a"})
    c.post("/api/edit", json={"op": "update_question", "number": "A1", "subject": "a", "question": "new wording"})
    assert c.get("/api/next").json()["question_en"] is None
    assert c.post("/api/phrase", json={"number": "A1", "subject": "a"}).json()["question_en"] == "EN: new wording"
    # same through a merge import
    c.post("/api/import", json={"text": json.dumps({"a": {"junior": {"A1": "third wording"}}}), "mode": "merge"})
    assert c.get("/api/next").json()["question_en"] is None


def test_old_answers_db_is_migrated_without_losing_rows(tmp_path):
    import sqlite3
    from study_app import answers_db
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(answers_db.SCHEMA.replace("UNIQUE (attempt_id, source, section, subject)", "UNIQUE (attempt_id, source, section)"))
    conn.execute("INSERT INTO answers (attempt_id, subject, question, grade, source, section, created_at) "
                 "VALUES ('X1', 's', 'q', 'right', 'wiki', '', 'now')")
    conn.commit(); conn.close()
    db = answers_db.AnswersDB(str(path))
    assert [r["attempt_id"] for r in db.all()] == ["X1"]
    assert db.add({"attempt_id": "X1", "subject": "other", "question": "q", "grade": "wrong", "source": "wiki"})
