"""Progress per subject and level, next question, and the time estimate."""
import datetime

from .subjects import COUNTS


def counted(q):
    return q["grade"] in COUNTS


def subject_progress(subject):
    levels = {}
    for lk in subject["levels"]:
        qs = subject["levels"].get(lk, {})
        levels[lk] = {
            "total": len(qs),
            "done": sum(1 for q in qs.values() if counted(q)),
            "open": sum(1 for q in qs.values() if q["grade"] not in COUNTS and q["grade"] != "not_asked"),
        }
    working = next((lk for lk in subject["levels"] if levels[lk]["done"] < levels[lk]["total"]), None)
    return {"levels": levels, "working_level": working or "done"}


def parse_date(text):
    """A YYYY-MM-DD date, or None when missing or not in that format."""
    try:
        return datetime.date.fromisoformat(text) if text else None
    except (TypeError, ValueError):
        return None


def first_counted_date(q):
    """Date the question first reached a counting grade (None if never, undated or unreadable)."""
    for h in q["history"]:
        if h["grade"] in COUNTS:
            d = parse_date(h.get("date"))
            return d.isoformat() if d else None
    return None


def estimate(data, today=None, window_days=28):
    """Pace = questions that started counting in the last window_days, per week.

    Returns totals and, when the pace is above zero, the weeks and the date to
    finish every level of every subject (that is, reach specialist).
    """
    today = today or datetime.date.today()
    start = today - datetime.timedelta(days=window_days)
    total = done = recent = 0
    per_subject = {}
    for key, s in data["subjects"].items():
        st = sd = sr = 0
        for qs in s["levels"].values():
            for q in qs.values():
                st += 1
                if counted(q):
                    sd += 1
                    d = first_counted_date(q)
                    if d and parse_date(d) > start:
                        sr += 1
        per_subject[key] = {"total": st, "done": sd, "recent": sr}
        total, done, recent = total + st, done + sd, recent + sr
    pace = recent / (window_days / 7)
    remaining = total - done
    result = {"total": total, "done": done, "remaining": remaining, "window_days": window_days,
              "counted_in_window": recent, "pace_per_week": round(pace, 1),
              "weeks_left": None, "eta": None, "per_subject": per_subject}
    if pace > 0:
        weeks = remaining / pace
        result["weeks_left"] = round(weeks, 1)
        result["eta"] = (today + datetime.timedelta(weeks=weeks)).isoformat()
    return result


def next_question(subject, today=None):
    """His rule: finish each level before the next. NEW first, then retries not answered today."""
    today = (today or datetime.date.today()).isoformat()
    for lk, qs in subject["levels"].items():
        if all(counted(q) for q in qs.values()):
            continue
        for number, q in qs.items():
            if q["grade"] == "not_asked":
                return lk, number, False
        for number, q in qs.items():
            if not counted(q) and q["date"] != today:
                return lk, number, True
        return None
    return None


def rotation_next(data, today=None):
    """Next subject with a question, walking the FULL subject order from `next_subject`
    and passing over the subjects set aside (so a skipped subject never sends the
    rotation back to the start)."""
    keys = list(data["subjects"])
    skip = set(data["rotation"].get("skip", []))
    if not keys:
        return None
    start = data["rotation"].get("next_subject")
    i = keys.index(start) if start in keys else 0
    for step in range(len(keys)):
        key = keys[(i + step) % len(keys)]
        if key in skip:
            continue
        found = next_question(data["subjects"][key], today)
        if found:
            return (key,) + found
    return None
