"""Export app attempts as rows in the wiki bank format, for the wiki owner to port.

The app never writes to the wiki. It writes exports/<date>-bank-rows.md with
the attempts made in the app since the last export; the wiki owner reviews and ports them.
"""
import datetime
import os

from .subjects import WIKI_GRADE

APP_TO_WIKI = {"right": "acerto", "right_with_caveat": "acerto com ressalva", "right_with_help": "acerto com ajuda",
               "partial": "parcial", "wrong": "erro", "didnt_know": "não soube"}
assert set(APP_TO_WIKI.values()) <= set(WIKI_GRADE)


def _clean(text):
    return " ".join(str(text).replace("|", "/").split())


def export(data, folder):
    rows = []
    for s in data["subjects"].values():
        for qs in s["levels"].values():
            for number, q in qs.items():
                for h in q["history"]:
                    if h.get("source") == "app" and not h.get("exported"):
                        rows.append((h, f"| {h['id']} | {h['date']} | {s['name']}: {_clean(q['question'])} | "
                                        f"{APP_TO_WIKI[h['grade']]} | '{_clean(h['answer'])}' | {_clean(h.get('missing', ''))} |"))
    if not rows:
        return None, 0
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{datetime.date.today().isoformat()}-bank-rows.md")
    with open(path, "a") as f:
        f.write("\n".join(r for _, r in rows) + "\n")
    for h, _ in rows:
        h["exported"] = True
    return path, len(rows)
