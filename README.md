# Study App

A local, private app to prepare for backend developer interviews, **one question at a time**.

You answer in your own words, **Claude grades the answer** and explains what was right and what was
missing, and the app keeps every answer, so the grading gets more useful the more you study:
it knows what you got wrong before and says so.

Everything runs on your own computer. Your answers never leave it, except the text sent to Claude
for grading, through the official Claude Code program signed in with **your own Claude plan**.

---

## What it does

| Screen | What you do there |
|---|---|
| **Practice** | Get the next question, write your answer, get a grade and a short explanation. Questions rotate between subjects (one subject per question), and each subject finishes a level, including retries, before moving to the next level |
| **Progress** | A dashboard: done vs. total, pace per week, an estimate of when every level is done, all answers by result, levels, answers per week, a subject × level heat map |
| **Subjects** | Every question of a subject, grouped by level, with all your attempts and notes |
| **Journal** | Every answer you ever gave, filterable by result, subject and level. If your data file has them, also dated log entries and study documents (`journal` and `documents` in the JSON) |
| **Notes** | Your notebook: add, edit, pin and delete notes, each tagged with a subject and a level. Notes written on a question show up here too |
| **Editor** | Edit the study content (subjects, levels, questions) visually or as raw JSON, import a file (merge or replace) and download a copy. A backup is kept before every change |
| **Settings** | 8 color themes (4 light, 4 dark) or follow the system, text size, Claude model and effort, which subjects are in the rotation |

### Grades

| Grade | Meaning |
|---|---|
| Right | The core is correct. Only **Right** counts as done |
| Right, with caveat | Correct core, but one asked part is missing or loose |
| Partial | Part is right, a key part is missing or wrong |
| Wrong | The main claim is wrong |
| Forgot | You knew it once but cannot remember it now |
| Didn't know | You said you do not know |

Imported history may also contain *Right, with help*, *Partial, with help*, *No answer* and *Other*.
Anything that is not **Right** comes back later as a retry.

### How grading uses your history

When you submit an answer, the grader also receives:

- every earlier attempt at the **same question**, with what was missing;
- your totals per grade in that **subject**;
- your 20 most recent answers in that subject, **right and wrong**.

It is told to grade the current answer on its own merits (history must not raise or lower the grade),
and to point out a gap that came back ("Same gap as on 2026-12-07"), a pattern across answers (with the sample
size), or a gap you have now fixed. It only sees the history listed above; it is not asked to remember anything else.

---

## Requirements

- macOS (the launcher is a macOS app; the server itself runs anywhere Python runs)
- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- [Claude Code](https://docs.claude.com/en/docs/claude-code), installed and signed in with your Claude plan:
  `claude auth login`. The app can also start that sign-in from its header.
  The app runs the **unmodified** `claude` binary and never sees or stores your credentials.
  This is meant for personal, local use with your own plan.

## Install and run

```
git clone https://github.com/rschalch/study-app.git
cd study-app
uv sync
scripts/make_launcher.sh
```

`make_launcher.sh` creates **Study App** in `~/Applications`. Double-click it: it starts the server if
it is not running and opens http://127.0.0.1:8770 in your browser. The server keeps running in the
background; its log is `~/Library/Logs/study-app.log`.

Without the launcher:

```
uv run uvicorn study_app.main:app --host 127.0.0.1 --port 8770
```

On the first run `data/study.json` is created from `data/example.json` (a few sample questions).
Replace it with your own questions in **Editor → Import file**.

## Your data

| File | What it holds | In git? |
|---|---|---|
| `data/study.json` | Subjects, levels, questions, the latest grade of each question, attempts, notes, settings | No |
| `data/answers.db` | SQLite: **every answer ever given**, categorized, append-only | No |
| `data/backups/` | A copy of `study.json` before every edit or import (last 20) | No |
| `config/options.json` | The options shown in Settings (themes and colors, models, efforts, defaults) | Yes |
| `data/example.json` | Sample questions for a first run | Yes |

### The simplest question file

Subject → level → question. Keys become names (`python_language` shows as "Python Language"):

```json
{
  "python_language": {
    "junior": {
      "question 1": "What is the difference between a list and a tuple?",
      "question 2": "What does `is` compare?"
    },
    "mid_senior": {
      "question 1": "When would you use a generator instead of a list?"
    }
  },
  "postgresql": {
    "junior": {
      "question 1": "What does an INNER JOIN return?"
    }
  }
}
```

A question can also be an object: `{"question": "...", "grade": "right", "date": "2026-01-10", "notes": "..."}`.
The levels used by the app's charts are `junior`, `mid_senior`, `senior` and `specialist`, but any level
names work.

## Tests

```
uv run pytest
```

The tests use made-up data only and never call Claude.

## How it works

See [CONTRIBUTING.md](CONTRIBUTING.md) for the architecture, the data model, the API and the rules
for changing the app.

## License

MIT, see [LICENSE](LICENSE).
