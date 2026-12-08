"""Edit the study JSON from the app: structured operations, raw JSON, backups.

Grades and history are never edited here: they come only from graded answers.
"""
import datetime
import glob
import json
import os
import re

from .store import ISO_DATE, normalize

LEVEL_LETTER = {"junior": "J", "mid_senior": "M", "senior": "S", "specialist": "E"}
KEY = re.compile(r"^[a-z][a-z0-9_]*$")


class EditError(ValueError):
    pass


def backup(path, keep=20):
    """Copy the current file to backups/ before every write; keep the newest `keep`."""
    folder = os.path.join(os.path.dirname(path), "backups")
    os.makedirs(folder, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    name = os.path.splitext(os.path.basename(path))[0]
    with open(path) as src, open(os.path.join(folder, f"{name}-{stamp}.json"), "w") as dst:
        dst.write(src.read())
    old = sorted(glob.glob(os.path.join(folder, f"{name}-*.json")))[:-keep]
    for f in old:
        os.remove(f)


def _subject(data, key):
    if key not in data["subjects"]:
        raise EditError(f"unknown subject {key}")
    return data["subjects"][key]


def _find(data, number, subject=None):
    """(subject_key, level_key, questions dict) for a number; numbers are unique per subject only."""
    hits = [(skey, lkey, qs) for skey, s in data["subjects"].items() if not subject or skey == subject
            for lkey, qs in s["levels"].items() if number in qs]
    if not hits:
        raise EditError(f"unknown question {number}")
    if len(hits) > 1:
        raise EditError(f"{number} exists in several subjects; say which subject")
    return hits[0]


def _new_number(subject, level, used=()):
    """Next free number in the subject. Numbers already answered (even if the question was
    deleted) are never reused, so an old answer can never be mistaken for a new question's."""
    prefix, letter = subject.get("prefix"), LEVEL_LETTER.get(level)
    taken = {n for qs in subject["levels"].values() for n in qs} | set(used)
    if prefix and letter:
        nums = [int(m.group(1)) for n in taken if (m := re.match(rf"^{re.escape(prefix)}-{letter}(\d+)$", n))]
        return f"{prefix}-{letter}{max(nums, default=0) + 1:02d}"
    i = len(taken) + 1
    while f"question {i}" in taken:
        i += 1
    return f"question {i}"


def apply(data, op, used_numbers=None):
    """Apply one operation dict {"op": name, ...} to the data in place. Returns a short result."""
    kind = op.get("op")
    if kind == "add_subject":
        key = op["key"].strip().lower().replace(" ", "_")
        if not KEY.match(key):
            raise EditError("subject key: lowercase letters, digits and _ only")
        if key in data["subjects"]:
            raise EditError(f"subject {key} already exists")
        levels = op.get("levels") or ["junior", "mid_senior", "senior", "specialist"]
        data["subjects"][key] = {"name": op.get("name") or key.replace("_", " ").title(), "prefix": op.get("prefix", ""),
                                 "notes": "", "levels": {lv: {} for lv in levels}}
        return {"key": key}
    if kind == "rename_subject":
        _subject(data, op["key"])["name"] = op["name"].strip() or op["key"]
        return {}
    if kind == "delete_subject":
        s = _subject(data, op["key"])
        answered = sum(1 for qs in s["levels"].values() for q in qs.values() if q["history"])
        if answered and not op.get("confirm"):
            raise EditError(f"{answered} answered questions would be lost; confirm to delete")
        del data["subjects"][op["key"]]
        data["rotation"]["skip"] = [k for k in data["rotation"]["skip"] if k != op["key"]]
        return {}
    if kind == "move_subject":
        keys = list(data["subjects"])
        i = keys.index(op["key"]) if op["key"] in keys else -1
        j = i + (-1 if op["direction"] == "up" else 1)
        if i < 0 or not 0 <= j < len(keys):
            return {}
        keys[i], keys[j] = keys[j], keys[i]
        data["subjects"] = {k: data["subjects"][k] for k in keys}
        return {}
    if kind == "add_level":
        s = _subject(data, op["subject"])
        level = op["level"].strip().lower().replace(" ", "_").replace("-", "_")
        if not KEY.match(level) or level in s["levels"]:
            raise EditError(f"invalid or existing level {level}")
        s["levels"][level] = {}
        return {}
    if kind == "delete_level":
        s = _subject(data, op["subject"])
        qs = s["levels"].get(op["level"])
        if qs is None:
            raise EditError("unknown level")
        if any(q["history"] for q in qs.values()) and not op.get("confirm"):
            raise EditError("this level has answered questions; confirm to delete")
        del s["levels"][op["level"]]
        return {}
    if kind == "add_question":
        s = _subject(data, op["subject"])
        if op["level"] not in s["levels"]:
            raise EditError("unknown level")
        text = op.get("question", "").strip()
        if not text:
            raise EditError("the question is empty")
        number = _new_number(s, op["level"], (used_numbers or {}).get(op["subject"], ()))
        s["levels"][op["level"]][number] = normalize({"x": {"l": {number: {"question": text}}}})["subjects"]["x"]["levels"]["l"][number]
        return {"number": number}
    if kind == "update_question":
        _, _, qs = _find(data, op["number"], op.get("subject"))
        q = qs[op["number"]]
        if "question" in op and op["question"] != q["question"] and "question_en" not in op:
            q["question_en"] = None  # the cached English wording belongs to the old text
        for field in ("question", "question_en", "notes", "kind"):
            if field in op:
                q[field] = op[field] if op[field] != "" or field == "notes" else (None if field == "question_en" else "")
        if not q["question"]:
            raise EditError("the question is empty")
        return {}
    if kind == "delete_question":
        _, _, qs = _find(data, op["number"], op.get("subject"))
        if qs[op["number"]]["history"] and not op.get("confirm"):
            raise EditError("this question has answers; confirm to delete")
        del qs[op["number"]]
        return {}
    if kind == "move_question":
        skey, _, qs = _find(data, op["number"], op.get("subject"))
        target = data["subjects"][skey]["levels"].get(op["level"])
        if target is None:
            raise EditError("unknown level")
        target[op["number"]] = qs.pop(op["number"])
        return {}
    raise EditError(f"unknown operation {kind}")


def validate_study(text):
    """Parse and check raw study JSON. Returns the normalized data or raises EditError."""
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as e:
        raise EditError(f"JSON error, line {e.lineno} column {e.colno}: {e.msg}")
    if not isinstance(raw, dict) or not raw:
        raise EditError("the top level must be an object with at least one subject")
    subjects = raw.get("subjects", raw) if isinstance(raw.get("subjects", raw), dict) else None
    if subjects is None:
        raise EditError("subjects must be an object")
    for key, s in (subjects.items() if "subjects" in raw else raw.items()):
        levels = s.get("levels", s) if isinstance(s, dict) else None
        if not isinstance(levels, dict) or not all(isinstance(v, dict) for v in levels.values()):
            raise EditError(f"subject {key}: each level must be an object of questions")
        for lkey, qs in levels.items():
            for number, q in qs.items():
                if not isinstance(q, dict):
                    continue
                dates = [("date", q.get("date"))] + [(f"history[{i}].date", h.get("date"))
                                                     for i, h in enumerate(q.get("history") or []) if isinstance(h, dict)]
                for where, d in dates:
                    if d and not ISO_DATE.match(str(d)):
                        raise EditError(f"{key} / {lkey} / {number}: {where} must be YYYY-MM-DD, got {d!r}")
    return normalize(raw)


def validate_options(text):
    try:
        o = json.loads(text)
    except json.JSONDecodeError as e:
        raise EditError(f"JSON error, line {e.lineno} column {e.colno}: {e.msg}")
    need = ["defaults", "models", "efforts", "font_sizes", "estimate_windows", "system_theme", "themes"]
    missing = [k for k in need if k not in o]
    if missing:
        raise EditError("missing keys: " + ", ".join(missing))
    colors = ["bg", "fg", "muted", "card", "border", "accent", "soft", "ok", "warn", "bad", "on-accent"]
    for k, t in o["themes"].items():
        lacking = [c for c in colors if c not in t.get("colors", {})]
        if lacking or t.get("kind") not in ("light", "dark"):
            raise EditError(f"theme {k}: needs kind light/dark and colors {', '.join(lacking) or ''}".rstrip())
    for side in ("light", "dark"):
        if o["system_theme"].get(side) not in o["themes"]:
            raise EditError(f"system_theme.{side} must name a theme")
    d = o["defaults"]
    checks = [("model", o["models"]), ("effort", o["efforts"]), ("font_size", o["font_sizes"]),
              ("estimate_window", o["estimate_windows"]), ("theme", ["system", *o["themes"]])]
    for key, allowed in checks:
        if d.get(key) not in allowed:
            raise EditError(f"defaults.{key} must be one of the listed options")
    return o


def merge(data, incoming):
    """Merge an imported file into the current data without losing answers.

    New subjects, levels and questions are added. For a question that already
    exists, the text and notes from the file win; grade and history stay,
    unless the current question was never answered and the file brings its own.
    """
    added = updated = 0
    for key, s in incoming["subjects"].items():
        if key not in data["subjects"]:
            data["subjects"][key] = s
            added += sum(len(qs) for qs in s["levels"].values())
            continue
        cur = data["subjects"][key]
        for lkey, qs in s["levels"].items():
            target = cur["levels"].setdefault(lkey, {})
            for number, q in qs.items():
                if number not in target:
                    target[number] = q
                    added += 1
                    continue
                old = target[number]
                if old["question"] != q["question"]:
                    old["question_en"] = q.get("question_en")  # new text: drop the old cached wording
                old["question"] = q["question"]
                if q.get("notes"):
                    old["notes"] = q["notes"]
                if not old["history"] and q["history"]:
                    old["history"], old["grade"], old["date"] = q["history"], q["grade"], q["date"]
                updated += 1
    return {"added": added, "updated": updated}
