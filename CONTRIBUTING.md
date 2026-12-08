# Contributing to Study App

This file explains how the app works inside, for people and for AI assistants that change it.
Read it before editing. Keep it true: if you change a behavior described here, update this file in the
same commit.

## Principles

1. **Local and private.** The server binds to `127.0.0.1`. Personal data (`data/study.json`,
   `data/answers.db`, `data/backups/`) is git-ignored and must never be committed, printed in issues or
   used as test data. Tests use made-up data only.
2. **Grades come only from answers.** A grade is produced by the grader for an answer the student gave,
   or imported with that answer. Nothing in the app invents, edits or "fixes" a grade. The Editor cannot
   change grades or history.
3. **Every answer is kept.** `answers.db` is append-only: rows are never updated or deleted, even when
   the question is edited or deleted.
4. **Claude through the official CLI only.** The app runs the unmodified `claude` binary
   (`claude -p ...`), which uses the plan the user signed in with through Anthropic's own login flow.
   The app never asks for, reads, stores or forwards credentials or session tokens. Do not add a login
   form, an OAuth flow or token handling. Personal, local use.
5. **No build step, no frontend dependencies.** Plain HTML, CSS and JavaScript in `static/`; charts are
   hand-written SVG. The backend talks to the UI only through the JSON API below, so either side can be
   replaced later (a Rust backend is a possible future).
6. **Options are data.** Lists shown in Settings (themes and their colors, models, efforts, text sizes,
   estimate windows, defaults) live in `config/options.json`, not in code.

## Layout

```
study_app/
  main.py         FastAPI app: every endpoint, wiring between the modules
  store.py        load/save of data/study.json (atomic write) and normalize() (accepts the plain shape)
  progress.py     progress per level, next question (rotation and level rule), time estimate
  grader.py       calls `claude -p` to grade answers and to rephrase questions; grading rules (prompt)
  answers_db.py   SQLite answer registry (append-only) and the history text sent to the grader
  editor.py       structured edits, raw JSON validation, merge on import, backups
  subjects.py     the list of grades and which grade counts as done
static/
  index.html      all screens (one <section class="view"> per tab)
  app.js          UI logic, Markdown renderer, SVG charts
  app.css         layout and themes (theme colors are applied from config/options.json at runtime)
config/options.json   Settings options and defaults
data/example.json     first-run sample questions
scripts/make_launcher.sh   builds ~/Applications/Study App.app (macOS)
scripts/icon.icns          launcher icon
tests/test_app.py          API and logic tests (no Claude calls)
```

## Data model

### `data/study.json`

```jsonc
{
  "version": 1,
  "settings": {"model": "claude-opus-5-5", "effort": "high", "theme": "system",
               "font_size": "medium", "estimate_window": 28, "show_original": true},
  "rotation": {"next_subject": "python_language", "skip": ["python_coding_exercises"]},
  "subjects": {
    "python_language": {                      // subject key: lowercase, digits, _
      "name": "Python Language", "prefix": "PL", "notes": "",
      "levels": {
        "junior": {
          "PL-J03": {                          // question number (any string key)
            "question": "Original wording",
            "question_en": "Wording rephrased by Claude, cached",   // null until first shown
            "kind": "concept", "topic": "mutability",
            "grade": "right", "date": "2026-12-07",                // latest attempt
            "notes": "",
            "history": [                       // every attempt, oldest first
              {"id": "PL-J03", "date": "2026-12-07", "grade": "right", "answer": "...",
               "feedback": "markdown explanation", "verdict": "Right.", "missing": "nothing essential",
               "source": "app"}                // app | wiki | import
            ]
          }
        },
        "mid_senior": {}, "senior": {}, "specialist": {}
      }
    }
  },
  "notes":     [{"id": "n1733...", "title": "", "body": "markdown", "subject": "", "level": "",
                 "pinned": false, "color": "", "created": "", "updated": ""}],
  "records":   [],   // imported answers that are not tied to a question (see Journal)
  "journal":   [],   // dated log entries {date, kind, section, text}
  "documents": []    // study documents {file, title, markdown}
}
```

- `store.normalize()` runs on every load. It accepts the **plain shape**
  `{"subject": {"level": {"question": "text" | {...}}}}` and fills every missing field, so older or
  hand-written files keep working. Add new fields there with a default.
- **A question is identified by subject + number.** Numbers are only unique inside a subject (the example
  file has `question 1` in every subject). Every endpoint and Editor op that takes a `number` also takes
  `subject`; without it, a number that exists in several subjects is refused with HTTP 409.
- Attempt IDs: the first attempt uses the question number; later ones are `<number>-R<k>` where `k` is
  the number of earlier attempts. If that id is already taken in `answers.db` (an old answer to a
  deleted question), `AnswersDB.add_new` stores it as `<id>@<timestamp>`: an answer is never dropped.
- New question numbers never reuse a number that was ever answered in that subject (the Editor asks
  `answers.numbers(subject)`), even if the old question was deleted.
- Dates are `YYYY-MM-DD` or empty. Imports and raw saves refuse other formats; a bad date already in a
  file is read as undated (`progress.parse_date`) and stored in `answers.db` as empty.
- **Every read-modify-write goes through `store.transaction()`** (one lock: load, change, save). Never
  hold it during a Claude call: grade or phrase first, then open the transaction, reload and apply, so
  changes made while Claude was working are kept. Replacing the whole file uses `store.locked()`.
- Structured edits, raw saves and imports call `editor.backup()` first (last 20 copies in `data/backups/`).

### `data/answers.db` (SQLite)

Table `answers`: `attempt_id, number, subject, subject_name, level, topic, kind, section, question,
answer, grade, verdict, missing, feedback, date, source, model, effort, created_at`, unique on
`(attempt_id, source, section, subject)`. Databases created with the older key
`(attempt_id, source, section)` are migrated on start by copying every row into the new table.

- `AnswersDB.add()` is `INSERT OR IGNORE`. There is no update or delete method; do not add one.
- `backfill(data)` copies every attempt found in `study.json` (histories, then `records` not already
  present) in one connection and one batch, skipping malformed entries. It is idempotent and runs at start-up, after imports and raw saves, and when the Journal
  or the stats load, so answers written to the JSON by an outside script appear automatically.
- New answers given in the app are written to both the question history and the database in the same
  request.

## Main flows

### Next question (`GET /api/next`)

`progress.rotation_next()` walks the **full** subject order, starting at `rotation.next_subject`, and
passes over the subjects in `rotation.skip` (so a skipped subject never sends the rotation back to the
start). For a subject, `next_question()` picks the lowest level that is not complete
(complete = every question **Right**): first a question never asked, then a retry of a question whose
latest grade is not Right and that was not answered today. Answering or skipping moves
`next_subject` to the following subject, so subjects alternate.

### Question wording (`POST /api/phrase`, body `{number, subject}`)

If `question_en` is empty, `grader.phrase()` asks Claude to rewrite the question in clear English
without adding parts, stating how many items are expected for list answers and naming the axis of a
"difference" question. The result is cached in `question_en`. Editing a question's text (Editor or merge import) clears
`question_en`, so the new text is rephrased.

### Grading (`POST /api/answer`)

1. `answers_db.context()` builds the history text: earlier attempts at this question, totals per grade
   in the subject, and the 20 latest answers in the subject (right and wrong).
2. `grader.grade()` runs:
   `claude -p <prompt> --output-format json --tools "" --no-session-persistence --system-prompt <RULES + MEMORY_RULES> --json-schema <GRADE_SCHEMA> --model <m> --effort <e>`
   No tools are enabled; the reply is read from `structured_output` (fallback: `result` parsed as JSON).
3. Then, inside `store.transaction()`, the file is reloaded, the attempt is appended to the question
   history and to `answers.db`, and the rotation advances.

Grading takes about 10 to 20 seconds with Opus at high effort. Errors from the CLI (not installed,
not signed in, bad output) become HTTP 503 with a readable message.

When you change the grading rules in `grader.py`, keep: grade only what was written; a correct idea in
the student's own words counts; never penalize what the question did not ask; the past must not change
the grade; "same gap" only for the same question, repeats elsewhere are a "Pattern" with a sample size;
never invent past answers or API behavior.

### Progress estimate

`progress.estimate()`: pace = questions whose first **Right** falls inside the last
`estimate_window` days, divided by the window in weeks; remaining = total questions - done;
weeks left = remaining / pace. Undated answers count as done but not in the pace.

## API

All JSON. Errors use FastAPI's `{"detail": "..."}` with 400 (bad input), 404 (unknown id), 409 (a number
that exists in several subjects, sent without its subject) or 503 (Claude).

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/next` | Next question in the rotation |
| POST | `/api/phrase` | `{number, subject}` → English wording (cached) |
| POST | `/api/answer` | `{number, subject, answer}` → grade, verdict, explanation, missing, attempt_id |
| POST | `/api/skip-question` | Move the rotation without answering |
| GET | `/api/overview` | Subjects with progress per level, estimate |
| GET | `/api/stats` | Numbers for the Progress charts |
| GET | `/api/subject/{key}` | One subject with all questions and history |
| GET | `/api/registry` | Journal: all answers (from `answers.db`), log entries, document titles |
| GET | `/api/document/{index}` | One document's Markdown |
| GET/POST/PUT/DELETE | `/api/notebook[/{id}]` | Notes; ids `question:<subject>:<number>` and `subject:<key>` edit those notes in place |
| POST | `/api/notes` | `{text, number?, subject?}` note on a question (number + subject) or on a subject (subject only) |
| POST | `/api/rotation/skip` | `{subject, skip}` take a subject out of / back into the rotation |
| GET/POST | `/api/settings` | Current settings plus options; POST takes any subset, validated against `config/options.json` |
| POST | `/api/edit` | One structured edit `{op, ...}`: add/rename/delete/move subject, add/delete level, add/update/move/delete question. Deleting answered content needs `confirm: true` |
| GET/PUT | `/api/raw/{study\|options}` | Raw JSON; PUT validates (`check_only: true` validates without saving) |
| POST | `/api/import` | `{text, mode: merge\|replace}`. Merge adds new content and keeps existing answers |
| GET | `/api/download/{study\|options}` | File download |
| GET/POST | `/api/claude/status`, `/api/claude/login` | Sign-in status; start `claude auth login` (Anthropic's own page) |

Responses carry `Cache-Control: no-store` so a reload always gets the latest UI.

## UI rules

- One `<section class="view">` per tab; only the active one is visible. Any rule that sets `display` on
  a view must be scoped to `.active` (an unscoped `#settings{display:grid}` once showed Settings under
  every page).
- Every screen except Practice uses the full window width, with **no horizontal scrollbar** at any width.
- **No word may break across lines and no label may wrap.** Long values stay on one line with an
  ellipsis and a `title` tooltip. Never use `overflow-wrap: anywhere`.
- **Escape everything that comes from data** before putting it into HTML: `esc()` for text and
  attributes, `cls()` for class names, `CSS.escape()` in selectors. `LEVEL[...]` and `GRADE[...]` already
  escape unknown keys. The Markdown renderer escapes first, then formats.
- The `hidden` attribute always hides (`[hidden]{display:none !important}`); do not fight it with CSS.
- Practice: switching tabs must not reload a typed answer or a result on screen; a late reply (wording,
  grade) must not be painted on a different question; Skip is disabled while grading.
- Colors come from CSS variables set by the theme (`--bg --fg --muted --card --border --accent --soft
  --ok --warn --bad --on-accent`) and the grade palette (`--g-<grade>`). Do not hard-code theme colors.
- Before calling a UI change done, check every tab at 1920, 1280 and 800 px wide: one visible view,
  `scrollWidth - clientWidth == 0`, no split words, no console errors, and look at a screenshot,
  including empty states.

## Tests

```
uv run pytest
```

`tests/test_app.py` builds a temporary data file and database per test (`STUDY_APP_DATA`,
`STUDY_APP_DB`) and replaces `grader.grade` / `grader.phrase` with stubs, so no test calls Claude.
Add a test with every behavior change. Run the full suite before committing.

## Environment variables

| Variable | Default | Use |
|---|---|---|
| `STUDY_APP_DATA` | `data/study.json` | Data file |
| `STUDY_APP_DB` | `data/answers.db` next to the data file | Answer registry |
| `STUDY_APP_NO_OPEN` | unset | Launcher starts the server without opening the browser |

## Before you commit

1. `uv run pytest` passes.
2. `git status` shows no personal data (`data/study.json`, `data/answers.db`, `data/backups/`).
3. Search the staged files for personal names, machine paths (`/Users/...`), e-mails and keys.
4. Update README.md (user-facing) and this file (internals) if behavior changed.
