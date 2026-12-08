"""Every answer ever given, kept and categorized in SQLite (data/answers.db).

Append-only: rows are never updated or deleted, even when a question is
edited or removed in the Editor. Categories: subject, level, topic, kind,
grade, section, source (app or imported), date. The grader reads this table
to know what the student answered before, right and wrong.
"""
import datetime
import os
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS answers (
    pk          INTEGER PRIMARY KEY AUTOINCREMENT,
    attempt_id  TEXT NOT NULL,          -- PL-J03, PL-J03-R1, P7 ...
    number      TEXT,                   -- trail number of the question, when known
    subject     TEXT,                   -- subject key (python_language)
    subject_name TEXT,
    level       TEXT,                   -- junior, mid_senior, senior, specialist
    topic       TEXT,
    kind        TEXT,                   -- concept, exercise ...
    section     TEXT,                   -- where it was asked (trail, diagnostic, interview prep ...)
    question    TEXT NOT NULL,
    answer      TEXT,
    grade       TEXT NOT NULL,          -- right, partial, wrong, forgot, didnt_know ...
    verdict     TEXT,
    missing     TEXT,
    feedback    TEXT,
    date        TEXT,                   -- YYYY-MM-DD, '' when unknown
    source      TEXT NOT NULL,          -- app | wiki | record | import
    model       TEXT,
    effort      TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE (attempt_id, source, section)
);
CREATE INDEX IF NOT EXISTS answers_by_question ON answers (number);
CREATE INDEX IF NOT EXISTS answers_by_subject ON answers (subject, date);
CREATE INDEX IF NOT EXISTS answers_by_grade ON answers (grade);
"""
FIELDS = ["attempt_id", "number", "subject", "subject_name", "level", "topic", "kind", "section", "question",
          "answer", "grade", "verdict", "missing", "feedback", "date", "source", "model", "effort"]


class AnswersDB:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        with self._conn() as c:
            c.executescript(SCHEMA)

    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, row):
        """Insert one answer. Returns True if new (a duplicate attempt is ignored)."""
        values = [row.get(f) if row.get(f) is not None else ("" if f not in ("number",) else None) for f in FIELDS]
        with self._conn() as c:
            cur = c.execute(f"INSERT OR IGNORE INTO answers ({', '.join(FIELDS)}, created_at) VALUES "
                            f"({', '.join('?' * len(FIELDS))}, ?)", values + [datetime.datetime.now().isoformat(timespec="seconds")])
            return cur.rowcount == 1

    def backfill(self, data):
        """Copy every answer found in the study JSON (question histories and imported records). Idempotent."""
        added = 0
        records = {r["id"]: r for r in data.get("records", [])}
        seen = set()
        for skey, s in data["subjects"].items():
            for lkey, qs in s["levels"].items():
                for number, q in qs.items():
                    for h in q.get("history", []):
                        rec = records.get(h["id"], {})
                        seen.add(h["id"])
                        added += self.add({"attempt_id": h["id"], "number": number, "subject": skey, "subject_name": s["name"],
                                           "level": lkey, "topic": q.get("topic", ""), "kind": q.get("kind", ""),
                                           "section": rec.get("section", "Trail" if h.get("source") == "app" else ""),
                                           "question": q.get("question_en") or q["question"], "answer": h.get("answer", ""),
                                           "grade": h["grade"], "verdict": h.get("verdict", ""), "missing": h.get("missing", ""),
                                           "feedback": h.get("feedback", ""), "date": h.get("date", ""),
                                           "source": h.get("source") or "import"})
        for r in data.get("records", []):
            if r["id"] in seen:
                continue
            added += self.add({"attempt_id": r["id"], "section": r["section"], "question": r["question"],
                               "answer": r.get("answer", ""), "grade": r["grade"], "verdict": r.get("result", ""),
                               "feedback": r.get("note", ""), "date": r.get("date", ""), "source": "record"})
        return added

    def all(self):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM answers ORDER BY date DESC, pk DESC")]

    def for_question(self, number, limit=8):
        with self._conn() as c:
            rows = c.execute("SELECT * FROM answers WHERE number = ? ORDER BY date, pk", (number,)).fetchall()
        return [dict(r) for r in rows][-limit:]

    def for_subject(self, subject, exclude_number=None, limit=30):
        with self._conn() as c:
            rows = c.execute("SELECT * FROM answers WHERE subject = ? AND (number IS NULL OR number != ?) "
                             "ORDER BY date DESC, pk DESC LIMIT ?", (subject, exclude_number or "", limit)).fetchall()
        return [dict(r) for r in rows]

    def summary(self, subject=None):
        sql = "SELECT grade, COUNT(*) AS n FROM answers" + (" WHERE subject = ?" if subject else "") + " GROUP BY grade"
        with self._conn() as c:
            return {r["grade"]: r["n"] for r in c.execute(sql, (subject,) if subject else ())}


def _short(text, limit=260):
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit] + "…"


def context(db, subject, number, max_same=8, max_subject=20):
    """Plain-text memory for the grader: this question's attempts, the subject's
    totals by grade, and its most recent answers (right and wrong) with what was missing."""
    lines = []
    same = db.for_question(number, max_same)
    if same:
        lines.append("Earlier attempts at THIS question (oldest first):")
        for a in same:
            lines.append(f"- {a['date'] or 'undated'} | {a['grade']} | answer: {_short(a['answer'])} | "
                         f"missing: {_short(a['missing'] or a['feedback'])}")
    totals = db.summary(subject)
    if totals:
        lines.append("Totals in this subject by grade: " + ", ".join(f"{g} {n}" for g, n in sorted(totals.items())))
    recent = db.for_subject(subject, number, max_subject)
    if recent:
        lines.append("Most recent answers in this subject, right and wrong (newest first):")
        for a in recent:
            lines.append(f"- {a['date'] or 'undated'} | {a['grade']} | {a['topic'] or ''} | {_short(a['question'], 120)} | "
                         f"missing: {_short(a['missing'] or a['feedback'], 160) or '-'}")
    return "\n".join(lines)
