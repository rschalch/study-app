# Study App

A local app to study for backend interviews, one question at a time.
Questions are grouped by subject and level (junior, mid-senior, senior, specialist).
Answers are graded by Claude through the official Claude Code CLI, using your own Claude plan.

## Features

- **Practice**: one question at a time, rotating between subjects; a level is finished (including retries) before the next one.
- **Grading**: right, right with caveat, partial, wrong, didn't know, with a short explanation.
- **Progress**: done per subject and level, pace per week, and an estimate of when every level is done.
- **Subjects**: every question with all attempts and notes.
- **Editor**: edit the study JSON visually or as raw JSON, import a file (merge or replace), download it. A backup is kept before every change.
- **Settings**: 8 themes (4 light, 4 dark) plus System, text size, model and effort, subjects in the rotation. All options live in `config/options.json`.

## Requirements

- Python 3.13 and [uv](https://docs.astral.sh/uv/)
- [Claude Code](https://docs.claude.com/en/docs/claude-code) installed and signed in (`claude auth login`). The app runs the unmodified `claude` binary and never handles your credentials. Personal, local use only.

## Run

```
uv sync
scripts/make_launcher.sh
```

This creates **Study App** in `~/Applications`. Double-click it: it starts the server if needed and opens
http://127.0.0.1:8770. The server log is `~/Library/Logs/study-app.log`.

Without the launcher: `uv run uvicorn study_app.main:app --host 127.0.0.1 --port 8770`.
On the first run `data/study.json` is created from `data/example.json`.

## Data format

The simplest file is subject > level > question:

```json
{"python_language": {"junior": {"question 1": "What is a tuple?"}}}
```

A question may also be an object with `question`, `grade`, `date`, `notes` and `history`.
Your own `data/study.json` and its backups are ignored by git.

## Tests

```
uv run pytest
```

## Roadmap

The UI talks to the backend only through a JSON API, so the backend can later be replaced (for example by a Rust app).
