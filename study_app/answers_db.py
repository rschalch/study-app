"""Every answer ever given, kept and categorized in SQLite (data/answers.db).

Append-only: rows are never updated or deleted, even when a question is
edited or removed in the Editor. Categories: subject, level, topic, kind,
grade, section, source (app or imported), date. The grader reads this table
to know what the student answered before, right and wrong.
"""
import contextlib
import datetime
import os
import re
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
    UNIQUE (attempt_id, source, section, subject)
);
CREATE INDEX IF NOT EXISTS answers_by_question ON answers (number);
CREATE INDEX IF NOT EXISTS answers_by_subject ON answers (subject, date);
CREATE INDEX IF NOT EXISTS answers_by_grade ON answers (grade);
"""
FIELDS = ["attempt_id", "number", "subject", "subject_name", "level", "topic", "kind", "section", "question",
          "answer", "grade", "verdict", "missing", "feedback", "date", "source", "model", "effort"]


ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class AnswersDB:
    def __init__(self, path):
        self.path = os.path.abspath(path)
        with self._conn() as c:
            old = c.execute("SELECT sql FROM sqlite_master WHERE name = 'answers'").fetchone()
            if old and "UNIQUE (attempt_id, source, section)" in old[0]:
                # Older files identified an answer without its subject. Copy every row into the
                # new table (nothing is dropped), then remove the old one.
                c.execute("ALTER TABLE answers RENAME TO answers_v1")
                c.executescript(SCHEMA)
                c.execute(f"INSERT INTO answers ({', '.join(FIELDS)}, created_at) "
                          f"SELECT {', '.join(FIELDS)}, created_at FROM answers_v1 ORDER BY pk")
                c.execute("DROP TABLE answers_v1")
            c.executescript(SCHEMA)

    @contextlib.contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _values(row):
        row = dict(row)
        if row.get("date") and not ISO_DATE.match(str(row["date"])):
            row["date"] = ""  # unreadable dates are stored as undated, never as a crash later
        for f in FIELDS:
            if row.get(f) is None and f != "number":
                row[f] = ""
        return [row.get(f) for f in FIELDS] + [datetime.datetime.now().isoformat(timespec="seconds")]

    INSERT = f"INSERT OR IGNORE INTO answers ({', '.join(FIELDS)}, created_at) VALUES ({', '.join('?' * (len(FIELDS) + 1))})"

    def add(self, row):
        """Insert one answer. Returns True if new (a duplicate attempt is ignored)."""
        with self._conn() as c:
            return c.execute(self.INSERT, self._values(row)).rowcount == 1

    def add_new(self, row):
        """Insert an answer given in the app. It must never be lost: if its id is already taken
        (for example by an old answer to a deleted question), a unique suffix is added.
        Returns the attempt id actually stored."""
        if self.add(row):
            return row["attempt_id"]
        row = dict(row, attempt_id=f"{row['attempt_id']}@{datetime.datetime.now().strftime('%Y%m%d%H%M%S%f')}")
        self.add(row)
        return row["attempt_id"]

    def numbers(self, subject):
        """Every question number ever answered in a subject (to avoid reusing one)."""
        with self._conn() as c:
            return {r[0] for r in c.execute("SELECT DISTINCT number FROM answers WHERE subject = ? AND number IS NOT NULL", (subject,))}

    def backfill(self, data):
        """Copy every answer found in the study JSON (question histories and imported records).
        Idempotent; one connection and one batch for the whole file."""
        rows, seen = [], set()
        records = {r.get("id"): r for r in data.get("records", []) if isinstance(r, dict)}
        for skey, s in data["subjects"].items():
            for lkey, qs in s["levels"].items():
                for number, q in qs.items():
                    for h in q.get("history", []):
                        if not isinstance(h, dict) or not h.get("id") or not h.get("grade"):
                            continue
                        rec = records.get(h["id"], {})
                        seen.add(h["id"])
                        rows.append({"attempt_id": h["id"], "number": number, "subject": skey, "subject_name": s.get("name", skey),
                                     "level": lkey, "topic": q.get("topic", ""), "kind": q.get("kind", ""),
                                     "section": rec.get("section", "Trail" if h.get("source") == "app" else ""),
                                     "question": q.get("question_en") or q.get("question", ""), "answer": h.get("answer", ""),
                                     "grade": h["grade"], "verdict": h.get("verdict", ""), "missing": h.get("missing", ""),
                                     "feedback": h.get("feedback", ""), "date": h.get("date", ""),
                                     "source": h.get("source") or "import"})
        for r in records.values():
            if not r.get("id") or r["id"] in seen or not r.get("grade"):
                continue
            rows.append({"attempt_id": r["id"], "section": r.get("section", ""), "question": r.get("question", ""),
                         "answer": r.get("answer", ""), "grade": r["grade"], "verdict": r.get("result", ""),
                         "feedback": r.get("note", ""), "date": r.get("date", ""), "source": "record"})
        with self._conn() as c:
            before = c.total_changes
            c.executemany(self.INSERT, [self._values(r) for r in rows])
            return c.total_changes - before

    def all(self):
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM answers ORDER BY date DESC, pk DESC")]

    def for_question(self, number, subject, limit=8):
        with self._conn() as c:
            rows = c.execute("SELECT * FROM answers WHERE number = ? AND subject = ? ORDER BY date, pk", (number, subject)).fetchall()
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
    same = db.for_question(number, subject, max_same)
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
