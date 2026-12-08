"""Build the app JSON from the wiki trail and question bank (read-only on the wiki).

Run: python -m study_app.wiki_import [wiki_study_dir] [output.json]
Questions keep their trail number (PL-J03) as key. Each value holds the
question text, the latest grade and date, notes and the full history of
attempts found in the bank (original ID, then the retries listed in the
trail's "Refeitas" column).
"""
import datetime
import json
import os
import re
import sys

from .subjects import LEVELS, SUBJECTS, WIKI_GRADE

DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
DEFAULT_WIKI = os.environ.get("STUDY_WIKI_DIR", "")


def _cells(line):
    return [c.strip() for c in line.strip().strip("|").split("|")]


def read_bank(text):
    """Map bank ID -> {date, grade, wiki_result, answer, gap}. Last row wins."""
    out = {}
    for line in text.splitlines():
        if not line.startswith("| "):
            continue
        c = _cells(line)
        if len(c) < 3 or c[0] in ("ID", "Nº") or set(c[0]) <= set("-:"):
            continue
        dated = bool(DATE.match(c[1])) and len(c) > 3
        off = 1 if dated else 0
        result = c[2 + off] if len(c) > 2 + off else ""
        out[c[0]] = {
            "date": c[1] if dated else "",
            "wiki_result": result,
            "grade": WIKI_GRADE.get(result.lower().strip()),
            "answer": (c[3 + off] if len(c) > 3 + off else "").strip("'\""),
            "gap": c[4 + off] if len(c) > 4 + off else "",
        }
    return out


def read_trail(text):
    """Return trail rows: dicts with number, bank_id, kind, topic, question, retries."""
    rows = []
    for line in text.splitlines():
        if not line.startswith("| "):
            continue
        c = _cells(line)
        if len(c) < 8 or not re.match(r"^[A-Z]{2}-[JMSE]\d+$", c[0]):
            continue
        rows.append({
            "number": c[0], "bank_id": c[1], "kind": c[4], "topic": c[5],
            "question": c[6], "retries": [x.strip() for x in c[7].split(",") if x.strip()],
        })
    return rows


def build(wiki_dir=DEFAULT_WIKI, today=None):
    today = today or datetime.date.today().isoformat()
    trail = read_trail(open(os.path.join(wiki_dir, "trilha-de-especialista.md")).read())
    bank = read_bank(open(os.path.join(wiki_dir, "banco-de-perguntas.md")).read())
    data = {
        "version": 1,
        "imported_from_wiki": today,
        "rotation": {"next_subject": SUBJECTS[0][1], "skip": []},
        "general_notes": "",
        "subjects": {},
    }
    by_prefix = {}
    for r in trail:
        by_prefix.setdefault(r["number"][:2], []).append(r)
    for prefix, key, name in SUBJECTS:
        subject = {"name": name, "prefix": prefix, "notes": "", "levels": {lk: {} for _, lk in LEVELS}}
        for r in by_prefix.get(prefix, []):
            level = dict(LEVELS)[r["number"][3]]
            history = []
            for attempt_id in [r["bank_id"]] + r["retries"]:
                b = bank.get(attempt_id)
                if b and b["grade"]:
                    history.append({"id": attempt_id, "date": b["date"], "grade": b["grade"],
                                    "answer": b["answer"], "feedback": b["gap"], "source": "wiki"})
            last = history[-1] if history else None
            subject["levels"][level][r["number"]] = {
                "question": r["question"],
                "question_en": None,
                "kind": r["kind"],
                "topic": r["topic"],
                "grade": last["grade"] if last else "not_asked",
                "date": last["date"] if last else "",
                "notes": "",
                "history": history,
            }
        data["subjects"][key] = subject
    return data


def main(argv):
    wiki_dir = argv[1] if len(argv) > 1 else DEFAULT_WIKI
    if not wiki_dir:
        sys.exit("usage: python -m study_app.wiki_import <wiki_study_dir> [output.json]  (or set STUDY_WIKI_DIR)")
    out = argv[2] if len(argv) > 2 else os.path.join(os.path.dirname(__file__), "..", "data", "study.json")
    data = build(wiki_dir)
    with open(out, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    total = sum(len(q) for s in data["subjects"].values() for q in s["levels"].values())
    print(f"wrote {out}: {len(data['subjects'])} subjects, {total} questions")


if __name__ == "__main__":
    main(sys.argv)
