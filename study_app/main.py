"""FastAPI backend. Run: uvicorn study_app.main:app --port 8765 (see README)."""
import datetime
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from fastapi import Body
from fastapi.responses import Response

from . import answers_db, editor, grader, progress
from .store import AmbiguousQuestion, Store
import json

HERE = os.path.dirname(__file__)
OPTIONS = os.path.join(HERE, "..", "config", "options.json")


def options():
    """Read on every call, so an edit to config/options.json shows after a page reload."""
    with open(OPTIONS) as f:
        return json.load(f)
STATIC = os.path.join(HERE, "..", "static")

app = FastAPI(title="Study App")


@app.middleware("http")
async def no_cache(request, call_next):
    """Always serve the latest UI files, so a reload never keeps an old app.js."""
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response

store = Store(os.environ.get("STUDY_APP_DATA", os.path.join(HERE, "..", "data", "study.json")))
if not os.path.exists(store.path):
    # First run: start from the example (plain shape: subject > level > question).
    import shutil
    shutil.copy(os.path.join(HERE, "..", "data", "example.json"), store.path)
# Every answer, kept and categorized (append-only). Filled from the JSON on start.
answers = answers_db.AnswersDB(os.environ.get("STUDY_APP_DB", os.path.join(os.path.dirname(store.path), "answers.db")))
answers.backfill(store.load())


class Answer(BaseModel):
    number: str
    answer: str
    subject: str | None = None   # numbers are unique per subject only


class QuestionRef(BaseModel):
    number: str
    subject: str | None = None


class Notes(BaseModel):
    text: str
    number: str | None = None
    subject: str | None = None   # with number: the question's subject; alone: a subject note


class NoteItem(BaseModel):
    title: str = ""
    body: str = ""
    subject: str = ""      # subject key, "" = general
    level: str = ""        # junior, mid_senior, senior, specialist, "" = any
    pinned: bool = False
    color: str = ""


class Settings(BaseModel):
    model: str | None = None
    effort: str | None = None
    theme: str | None = None
    font_size: str | None = None
    estimate_window: int | None = None
    show_original: bool | None = None



class Skip(BaseModel):
    subject: str
    skip: bool


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


@app.get("/api/overview")
def overview():
    data = store.load()
    subjects = [{"key": k, "name": s["name"], "prefix": s.get("prefix", ""),
                 "skipped": k in data["rotation"].get("skip", []),
                 **progress.subject_progress(s)} for k, s in data["subjects"].items()]
    levels = list(dict.fromkeys(lk for s in data["subjects"].values() for lk in s["levels"]))
    return {"subjects": subjects, "estimate": progress.estimate(data, window_days=_settings(data)["estimate_window"]), "levels": levels,
            "general_notes": data.get("general_notes", "")}


@app.get("/api/stats")
def stats():
    """Numbers for the Progress charts."""
    data = store.load()
    answers.backfill(data)
    window = _settings(data)["estimate_window"]
    subjects = []
    for key, sub in data["subjects"].items():
        levels = {}
        for lk, qs in sub["levels"].items():
            by = {}
            for q in qs.values():
                by[q["grade"]] = by.get(q["grade"], 0) + 1
            levels[lk] = {"total": len(qs), "by_grade": by}
        subjects.append({"key": key, "name": sub["name"], "levels": levels,
                         "working_level": progress.subject_progress(sub)["working_level"]})
    rows = answers.all()
    by_grade, weeks, done_dates = {}, {}, []
    for a in rows:
        by_grade[a["grade"]] = by_grade.get(a["grade"], 0) + 1
        d = progress.parse_date(a["date"])
        if d:
            monday = (d - datetime.timedelta(days=d.weekday())).isoformat()
            w = weeks.setdefault(monday, {})
            w[a["grade"]] = w.get(a["grade"], 0) + 1
    for sub in data["subjects"].values():
        for qs in sub["levels"].values():
            for q in qs.values():
                d = progress.first_counted_date(q)
                if d:
                    done_dates.append(d)
    return {"subjects": subjects, "answers_by_grade": by_grade, "answers_total": len(rows),
            "answers_undated": sum(1 for a in rows if not a["date"]),
            "weeks": [{"week": k, "by_grade": v} for k, v in sorted(weeks.items())],
            "done_dates": sorted(done_dates), "estimate": progress.estimate(data, window_days=window)}


@app.get("/api/subject/{key}")
def subject(key: str):
    data = store.load()
    if key not in data["subjects"]:
        raise HTTPException(404, "unknown subject")
    return data["subjects"][key]


@app.get("/api/registry")
def registry():
    """The learning registry: every answer (imported records and answers given in the app),
    dated log entries and study documents (titles only; text via /api/document/{i})."""
    data = store.load()
    answers.backfill(data)  # picks up answers written to the JSON from outside (idempotent)
    rows = [{"section": a["section"] or a["subject_name"] or "", "subject": a["subject_name"], "level": a["level"],
             "id": a["attempt_id"], "date": a["date"], "question": a["question"], "result": a["verdict"],
             "grade": a["grade"], "answer": a["answer"], "note": a["missing"] if a["source"] == "app" and not a["feedback"] else a["feedback"],
             "source": a["source"]} for a in answers.all()]
    docs = [{"index": i, "title": d["title"], "file": d.get("file", "")} for i, d in enumerate(data.get("documents", []))]
    return {"answers": rows, "journal": data.get("journal", []), "documents": docs,
            "synced": data.get("registry_synced")}


@app.get("/api/document/{index}")
def document(index: int):
    docs = store.load().get("documents", [])
    if not 0 <= index < len(docs):
        raise HTTPException(404, "unknown document")
    return docs[index]


@app.get("/api/next")
def next_question():
    data = store.load()
    found = progress.rotation_next(data)
    if not found:
        return {"done": True}
    skey, lkey, number, retry = found
    q = data["subjects"][skey]["levels"][lkey][number]
    return {"subject": skey, "subject_name": data["subjects"][skey]["name"], "level": lkey, "number": number,
            "retry": retry, "question": q["question"], "question_en": q.get("question_en"),
            "kind": q["kind"], "notes": q["notes"]}


@app.post("/api/phrase")
def phrase(body: QuestionRef):
    data = store.load()
    skey, _, q = _find(data, body.number, body.subject)
    if q.get("question_en"):
        return {"question_en": q["question_en"]}
    original = q["question"]
    try:
        wording = grader.phrase(original, _settings(data))   # slow: outside the lock
    except grader.ClaudeUnavailable as e:
        raise HTTPException(503, str(e))
    with store.transaction() as fresh:
        try:
            q2 = _find(fresh, body.number, skey)[2]
        except HTTPException:
            return {"question_en": wording}                  # deleted meanwhile: show, do not save
        if q2["question"] == original and not q2.get("question_en"):
            q2["question_en"] = wording
    return {"question_en": wording}


@app.post("/api/answer")
def answer(body: Answer):
    if not body.answer.strip():
        raise HTTPException(400, "empty answer")
    data = store.load()
    skey, _, q = _find(data, body.number, body.subject)
    settings = _settings(data)
    question = q.get("question_en") or q["question"]
    past = answers_db.context(answers, skey, body.number)
    try:
        result = grader.grade(question, body.answer, past, settings)   # 10-20 s: outside the lock
    except grader.ClaudeUnavailable as e:
        raise HTTPException(503, str(e))
    today = datetime.date.today().isoformat()
    with store.transaction() as data:   # reload: keep whatever changed while Claude was grading
        try:
            skey, lkey, q = _find(data, body.number, skey)
        except HTTPException:
            q = None
        retries = len(q["history"]) if q else 0
        attempt_id = body.number if retries == 0 else f"{body.number}-R{retries}"
        attempt_id = answers.add_new({
            "attempt_id": attempt_id, "number": body.number, "subject": skey,
            "subject_name": data["subjects"].get(skey, {}).get("name", skey), "level": lkey if q else "",
            "topic": (q or {}).get("topic", ""), "kind": (q or {}).get("kind", ""), "section": "Trail",
            "question": question, "answer": body.answer, "grade": result["grade"], "verdict": result["verdict"],
            "missing": result["missing"], "feedback": result["explanation"], "date": today, "source": "app",
            "model": settings["model"], "effort": settings["effort"]})
        if q is not None:
            q["history"].append({"id": attempt_id, "date": today, "grade": result["grade"], "answer": body.answer,
                                 "feedback": result["explanation"], "verdict": result["verdict"],
                                 "missing": result["missing"], "source": "app"})
            q["grade"], q["date"] = result["grade"], today
        if skey in data["subjects"]:
            _advance_rotation(data, skey)
    return {"attempt_id": attempt_id, **result}


@app.post("/api/skip-question")
def skip_question():
    """Move the rotation on without answering (the question stays as it was)."""
    with store.transaction() as data:
        found = progress.rotation_next(data)
        if found:
            _advance_rotation(data, found[0])
    return {"ok": True}


@app.post("/api/notes")
def notes(body: Notes):
    with store.transaction() as data:
        if body.number:
            _find(data, body.number, body.subject)[2]["notes"] = body.text
        elif body.subject:
            _subject(data, body.subject)["notes"] = body.text
        else:
            data["general_notes"] = body.text
    return {"ok": True}


@app.get("/api/notebook")
def notebook():
    """Free notes plus the notes written on questions and subjects, in one list."""
    data = store.load()
    items = [dict(n, kind="note") for n in data["notes"]]
    for skey, sub in data["subjects"].items():
        if sub.get("notes"):
            items.append({"id": f"subject:{skey}", "kind": "subject", "title": f"{sub['name']} notes", "body": sub["notes"],
                          "subject": skey, "level": "", "pinned": False, "created": "", "updated": ""})
        for lk, qs in sub["levels"].items():
            for number, q in qs.items():
                if q.get("notes"):
                    items.append({"id": f"question:{skey}:{number}", "kind": "question", "number": number,
                                  "title": q.get("question_en") or q["question"], "body": q["notes"], "subject": skey,
                                  "level": lk, "pinned": False, "created": q.get("date", ""), "updated": q.get("date", "")})
    subjects = [{"key": k, "name": s["name"]} for k, s in data["subjects"].items()]
    levels = list(dict.fromkeys(lk for s in data["subjects"].values() for lk in s["levels"]))
    return {"items": items, "subjects": subjects, "levels": levels}


@app.post("/api/notebook")
def note_create(body: NoteItem):
    now = datetime.datetime.now().isoformat(timespec="seconds")
    with store.transaction() as data:
        note = {"id": f"n{int(datetime.datetime.now().timestamp() * 1000)}", **body.model_dump(), "created": now, "updated": now}
        _check_note(data, note)
        data["notes"].append(note)
    return note


@app.put("/api/notebook/{note_id}")
def note_update(note_id: str, body: NoteItem):
    with store.transaction() as data:
        if note_id.startswith("question:"):
            _, skey, number = note_id.split(":", 2)
            _find(data, number, skey)[2]["notes"] = body.body
            return {"ok": True}
        if note_id.startswith("subject:"):
            _subject(data, note_id.split(":", 1)[1])["notes"] = body.body
            return {"ok": True}
        note = next((n for n in data["notes"] if n["id"] == note_id), None)
        if note is None:
            raise HTTPException(404, "unknown note")
        note.update(body.model_dump(), updated=datetime.datetime.now().isoformat(timespec="seconds"))
        _check_note(data, note)
    return note


@app.delete("/api/notebook/{note_id}")
def note_delete(note_id: str):
    if note_id.startswith(("question:", "subject:")):
        return note_update(note_id, NoteItem(body=""))
    with store.transaction() as data:
        before = len(data["notes"])
        data["notes"] = [n for n in data["notes"] if n["id"] != note_id]
        if len(data["notes"]) == before:
            raise HTTPException(404, "unknown note")
    return {"ok": True}


def _check_note(data, note):
    if note["subject"] and note["subject"] not in data["subjects"]:
        raise HTTPException(400, "unknown subject")
    levels = {lk for s in data["subjects"].values() for lk in s["levels"]}
    if note["level"] and note["level"] not in levels:
        raise HTTPException(400, "unknown level")
    if not (note["title"].strip() or note["body"].strip()):
        raise HTTPException(400, "the note is empty")


@app.post("/api/rotation/skip")
def rotation_skip(body: Skip):
    with store.transaction() as data:
        _subject(data, body.subject)
        skip = set(data["rotation"].get("skip", []))
        (skip.add if body.skip else skip.discard)(body.subject)
        data["rotation"]["skip"] = sorted(skip)
    return {"skip": data["rotation"]["skip"]}


@app.get("/api/settings")
def get_settings():
    data = store.load()
    return {"settings": _settings(data), "options": options(), "data_file": store.path,
            "subjects": [{"key": k, "name": s["name"], "levels": list(s["levels"]),
                          "skipped": k in data["rotation"]["skip"]} for k, s in data["subjects"].items()]}


@app.post("/api/settings")
def set_settings(body: Settings):
    o = options()
    allowed = {"model": o["models"], "effort": o["efforts"], "theme": ["system", *o["themes"]],
               "font_size": o["font_sizes"], "estimate_window": o["estimate_windows"], "show_original": [True, False]}
    changes = body.model_dump(exclude_none=True)
    for key, value in changes.items():
        if value not in allowed[key]:
            raise HTTPException(400, f"invalid {key}: {value}")
    with store.transaction() as data:
        data["settings"] = {**_settings(data), **changes}
    return {"settings": data["settings"]}


def _settings(data):
    return {**options()["defaults"], **data.get("settings", {})}


@app.post("/api/edit")
def edit(op: dict = Body(...)):
    """One structured change to the study JSON (see editor.apply)."""
    with store.transaction() as data:
        used = {op["subject"]: answers.numbers(op["subject"])} if op.get("op") == "add_question" and op.get("subject") else {}
        try:
            result = editor.apply(data, op, used)
        except (editor.EditError, KeyError) as e:
            raise HTTPException(400, str(e).strip("'"))
        editor.backup(store.path)
    return result


@app.get("/api/raw/{which}")
def raw_get(which: str):
    path = _raw_path(which)
    with open(path) as f:
        return {"text": f.read(), "path": os.path.abspath(path)}


@app.put("/api/raw/{which}")
def raw_put(which: str, body: dict = Body(...)):
    path = _raw_path(which)
    try:
        value = editor.validate_study(body["text"]) if which == "study" else editor.validate_options(body["text"])
    except editor.EditError as e:
        raise HTTPException(400, str(e))
    if body.get("check_only"):
        return {"ok": True}
    with store.locked():
        editor.backup(path)
        if which == "study":
            store.save(value)
        else:
            with open(path, "w") as f:
                json.dump(value, f, indent=1, ensure_ascii=False)
    if which == "study":
        answers.backfill(value)
    return {"ok": True}


@app.post("/api/import")
def import_file(body: dict = Body(...)):
    """Import a study JSON file: mode "merge" keeps answers, "replace" swaps the whole file (backup first)."""
    try:
        incoming = editor.validate_study(body["text"])
    except editor.EditError as e:
        raise HTTPException(400, str(e))
    if body.get("mode") == "replace":
        with store.locked():
            editor.backup(store.path)
            store.save(incoming)
        answers.backfill(incoming)
        total = sum(len(qs) for s in incoming["subjects"].values() for qs in s["levels"].values())
        return {"mode": "replace", "questions": total}
    with store.transaction() as data:
        editor.backup(store.path)
        result = editor.merge(data, incoming)
    answers.backfill(data)
    return {"mode": "merge", **result}


@app.get("/api/download/{which}")
def download(which: str):
    path = _raw_path(which)
    with open(path) as f:
        text = f.read()
    name = "study.json" if which == "study" else "options.json"
    return Response(text, media_type="application/json", headers={"Content-Disposition": f"attachment; filename={name}"})


def _raw_path(which):
    if which == "study":
        return store.path
    if which == "options":
        return OPTIONS
    raise HTTPException(404, "unknown file")


@app.get("/api/claude/status")
def claude_status():
    return grader.auth_status()


@app.post("/api/claude/login")
def claude_login():
    try:
        grader.start_login()
    except grader.ClaudeUnavailable as e:
        raise HTTPException(503, str(e))
    return {"started": True}


def _find(data, number, subject=None):
    try:
        return store.find(data, number, subject)
    except AmbiguousQuestion as e:
        raise HTTPException(409, str(e).strip("'"))
    except KeyError:
        raise HTTPException(404, f"unknown question {number}")


def _subject(data, key):
    if key not in data["subjects"]:
        raise HTTPException(404, f"unknown subject {key}")
    return data["subjects"][key]


def _advance_rotation(data, current):
    keys = list(data["subjects"])
    data["rotation"]["next_subject"] = keys[(keys.index(current) + 1) % len(keys)]


app.mount("/static", StaticFiles(directory=STATIC), name="static")
