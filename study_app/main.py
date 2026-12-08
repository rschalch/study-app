"""FastAPI backend. Run: uvicorn study_app.main:app --port 8765 (see README)."""
import datetime
import os

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from fastapi import Body
from fastapi.responses import Response

from . import editor, grader, progress, wiki_export
from .store import Store
import json

HERE = os.path.dirname(__file__)
OPTIONS = os.path.join(HERE, "..", "config", "options.json")


def options():
    """Read on every call, so an edit to config/options.json shows after a page reload."""
    with open(OPTIONS) as f:
        return json.load(f)
STATIC = os.path.join(HERE, "..", "static")
EXPORTS = os.path.join(HERE, "..", "exports")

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


class Answer(BaseModel):
    number: str
    answer: str


class Notes(BaseModel):
    text: str
    number: str | None = None
    subject: str | None = None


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


@app.get("/api/subject/{key}")
def subject(key: str):
    data = store.load()
    if key not in data["subjects"]:
        raise HTTPException(404, "unknown subject")
    return data["subjects"][key]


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
    gaps = "; ".join(h.get("missing") or h.get("feedback", "") for h in q["history"][-1:]) if q["history"] else ""
    try:
        result = grader.grade(q.get("question_en") or q["question"], body.answer, gaps, _settings(data))
    except grader.ClaudeUnavailable as e:
        raise HTTPException(503, str(e))
    retries = len(q["history"])
    attempt_id = body.number if retries == 0 else f"{body.number}-R{retries}"
    today = datetime.date.today().isoformat()
    q["history"].append({"id": attempt_id, "date": today, "grade": result["grade"], "answer": body.answer,
                         "feedback": result["explanation"], "verdict": result["verdict"],
                         "missing": result["missing"], "source": "app"})
    q["grade"], q["date"] = result["grade"], today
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


@app.post("/api/rotation/skip")
def rotation_skip(body: Skip):
    data = store.load()
    skip = set(data["rotation"].get("skip", []))
    (skip.add if body.skip else skip.discard)(body.subject)
    data["rotation"]["skip"] = sorted(skip)
    store.save(data)
    return {"skip": data["rotation"]["skip"]}


@app.post("/api/export")
def export():
    data = store.load()
    path, n = wiki_export.export(data, EXPORTS)
    if n:
        store.save(data)
    return {"path": path and os.path.abspath(path), "rows": n}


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
        total = sum(len(qs) for s in incoming["subjects"].values() for qs in s["levels"].values())
        return {"mode": "replace", "questions": total}
    data = store.load()
    result = editor.merge(data, incoming)
    store.save(data)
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
