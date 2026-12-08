"""Load and save the app JSON (one file, written atomically)."""
import json
import os
import tempfile
import threading

DEFAULT_PATH = os.path.join(os.path.dirname(__file__), "..", "data", "study.json")
_lock = threading.Lock()


class Store:
    def __init__(self, path=DEFAULT_PATH):
        self.path = os.path.abspath(path)

    def load(self):
        with open(self.path) as f:
            return normalize(json.load(f))

    def save(self, data):
        with _lock:
            folder = os.path.dirname(self.path)
            fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
            with os.fdopen(fd, "w") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.path)

    @staticmethod
    def find(data, number):
        """Return (subject_key, level_key, question dict) for a trail number like PL-J03."""
        for skey, subject in data["subjects"].items():
            for lkey, questions in subject["levels"].items():
                if number in questions:
                    return skey, lkey, questions[number]
        raise KeyError(number)


def title(key):
    return key.replace("_", " ").title()


def normalize(data):
    """Accept the plain shape too: {"python_language": {"junior": {"question 1": value}}}.

    A value may be a string (the question) or an object (question, grade, date, notes).
    Subjects and levels keep the order of the file; names come from the keys.
    """
    if "subjects" not in data:
        data = {"version": 1, "subjects": {k: {"levels": v} for k, v in data.items()}}
    data.setdefault("rotation", {})
    data["rotation"].setdefault("skip", [])
    data.setdefault("general_notes", "")
    data.setdefault("records", [])
    data.setdefault("notes", [])
    if data.get("general_notes", "").strip() and not any(n.get("id") == "general" for n in data["notes"]):
        # the old single "general notes" box becomes the first free note
        data["notes"].append({"id": "general", "title": "General notes", "body": data["general_notes"], "subject": "",
                              "level": "", "pinned": True, "color": "", "created": "", "updated": ""})
        data["general_notes"] = ""
    data.setdefault("journal", [])
    data.setdefault("documents", [])
    for key, subject in data["subjects"].items():
        subject.setdefault("name", title(key))
        subject.setdefault("notes", "")
        for questions in subject["levels"].values():
            for number, q in list(questions.items()):
                if not isinstance(q, dict):
                    q = questions[number] = {"question": str(q)}
                q.setdefault("question", number)
                q.setdefault("question_en", None)
                q.setdefault("kind", "")
                q.setdefault("grade", "not_asked")
                q.setdefault("date", "")
                q.setdefault("notes", "")
                q.setdefault("history", [])
    keys = list(data["subjects"])
    if keys and data["rotation"].get("next_subject") not in keys:
        data["rotation"]["next_subject"] = keys[0]
    return data
