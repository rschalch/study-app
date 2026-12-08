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
from .store import Store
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


class Notes(BaseModel):
    text: str
    number: str | None = None
    subject: str | None = None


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
        if a["date"]:
            d = datetime.date.fromisoformat(a["date"])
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


@app.post("/api/phrase/{number}")
def phrase(number: str):
    data = store.load()
    _, _, q = _find(data, number)
    if not q.get("question_en"):
        try:
            q["question_en"] = grader.phrase(q["question"], _settings(data))
        except grader.ClaudeUnavailable as e:
            raise HTTPException(503, str(e))
        store.save(data)
    return {"question_en": q["question_en"]}


@app.post("/api/answer")
def answer(body: Answer):
    if not body.answer.strip():
        raise HTTPException(400, "empty answer")
    data = store.load()
    skey, _, q = _find(data, body.number)
    past = answers_db.context(answers, skey, body.number)
    try:
        result = grader.grade(q.get("question_en") or q["question"], body.answer, past, _settings(data))
    except grader.ClaudeUnavailable as e:
        raise HTTPException(503, str(e))
    retries = len(q["history"])
    attempt_id = body.number if retries == 0 else f"{body.number}-R{retries}"
    today = datetime.date.today().isoformat()
    q["history"].append({"id": attempt_id, "date": today, "grade": result["grade"], "answer": body.answer,
                         "feedback": result["explanation"], "verdict": result["verdict"],
                         "missing": result["missing"], "source": "app"})
    q["grade"], q["date"] = result["grade"], today
    lkey = next(lk for lk, qs in data["subjects"][skey]["levels"].items() if body.number in qs)
    s = _settings(data)
    answers.add({"attempt_id": attempt_id, "number": body.number, "subject": skey, "subject_name": data["subjects"][skey]["name"],
                 "level": lkey, "topic": q.get("topic", ""), "kind": q.get("kind", ""), "section": "Trail",
                 "question": q.get("question_en") or q["question"], "answer": body.answer, "grade": result["grade"],
                 "verdict": result["verdict"], "missing": result["missing"], "feedback": result["explanation"],
                 "date": today, "source": "app", "model": s["model"], "effort": s["effort"]})
    _advance_rotation(data, skey)
    store.save(data)
    return {"attempt_id": attempt_id, **result}


@app.post("/api/skip-question")
def skip_question():
    """Move the rotation on without answering (the question stays as it was)."""
    data = store.load()
    found = progress.rotation_next(data)
    if found:
        _advance_rotation(data, found[0])
        store.save(data)
    return {"ok": True}


@app.post("/api/notes")
def notes(body: Notes):
    data = store.load()
    if body.number:
        _find(data, body.number)[2]["notes"] = body.text
    elif body.subject:
        data["subjects"][body.subject]["notes"] = body.text
    else:
        data["general_notes"] = body.text
    store.save(data)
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
                    items.append({"id": f"question:{number}", "kind": "question", "number": number,
                                  "title": q.get("question_en") or q["question"], "body": q["notes"], "subject": skey,
                                  "level": lk, "pinned": False, "created": q.get("date", ""), "updated": q.get("date", "")})
    subjects = [{"key": k, "name": s["name"]} for k, s in data["subjects"].items()]
    levels = list(dict.fromkeys(lk for s in data["subjects"].values() for lk in s["levels"]))
    return {"items": items, "subjects": subjects, "levels": levels}


@app.post("/api/notebook")
def note_create(body: NoteItem):
    data = store.load()
    now = datetime.datetime.now().isoformat(timespec="seconds")
    note = {"id": f"n{int(datetime.datetime.now().timestamp() * 1000)}", **body.model_dump(), "created": now, "updated": now}
    _check_note(data, note)
    data["notes"].append(note)
    store.save(data)
    return note


@app.put("/api/notebook/{note_id}")
def note_update(note_id: str, body: NoteItem):
    data = store.load()
    if note_id.startswith(("question:", "subject:")):
        kind, key = note_id.split(":", 1)
        if kind == "question":
            _find(data, key)[2]["notes"] = body.body
        else:
            data["subjects"][key]["notes"] = body.body
        store.save(data)
        return {"ok": True}
    note = next((n for n in data["notes"] if n["id"] == note_id), None)
    if note is None:
        raise HTTPException(404, "unknown note")
    note.update(body.model_dump(), updated=datetime.datetime.now().isoformat(timespec="seconds"))
    _check_note(data, note)
    store.save(data)
    return note


@app.delete("/api/notebook/{note_id}")
def note_delete(note_id: str):
    data = store.load()
    if note_id.startswith(("question:", "subject:")):
        return note_update(note_id, NoteItem(body=""))
    before = len(data["notes"])
    data["notes"] = [n for n in data["notes"] if n["id"] != note_id]
    if len(data["notes"]) == before:
        raise HTTPException(404, "unknown note")
    store.save(data)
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
    data = store.load()
    skip = set(data["rotation"].get("skip", []))
    (skip.add if body.skip else skip.discard)(body.subject)
    data["rotation"]["skip"] = sorted(skip)
    store.save(data)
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
    data = store.load()
    data["settings"] = {**_settings(data), **changes}
    store.save(data)
    return {"settings": data["settings"]}


def _settings(data):
    return {**options()["defaults"], **data.get("settings", {})}


@app.post("/api/edit")
def edit(op: dict = Body(...)):
    """One structured change to the study JSON (see editor.apply)."""
    data = store.load()
    try:
        result = editor.apply(data, op)
    except (editor.EditError, KeyError) as e:
        raise HTTPException(400, str(e).strip("'"))
    editor.backup(store.path)
    store.save(data)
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
    editor.backup(path)
    if which == "study":
        store.save(value)
        answers.backfill(value)
    else:
        with open(path, "w") as f:
            json.dump(value, f, indent=1, ensure_ascii=False)
    return {"ok": True}


@app.post("/api/import")
def import_file(body: dict = Body(...)):
    """Import a study JSON file: mode "merge" keeps answers, "replace" swaps the whole file (backup first)."""
    try:
        incoming = editor.validate_study(body["text"])
    except editor.EditError as e:
        raise HTTPException(400, str(e))
    editor.backup(store.path)
    if body.get("mode") == "replace":
        store.save(incoming)
        answers.backfill(incoming)
        total = sum(len(qs) for s in incoming["subjects"].values() for qs in s["levels"].values())
        return {"mode": "replace", "questions": total}
    data = store.load()
    result = editor.merge(data, incoming)
    store.save(data)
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


def _find(data, number):
    try:
        return store.find(data, number)
    except KeyError:
        raise HTTPException(404, f"unknown question {number}")


def _advance_rotation(data, current):
    keys = list(data["subjects"])
    data["rotation"]["next_subject"] = keys[(keys.index(current) + 1) % len(keys)]


app.mount("/static", StaticFiles(directory=STATIC), name="static")
