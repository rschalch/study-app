"""Grade an answer and phrase questions through the official Claude Code CLI.

The app never handles a Claude login: it runs the unmodified `claude` binary,
which uses the plan the user signed in with through Anthropic's own flow
(`claude auth login`). Personal, local use only.
"""
import json
import shutil
import subprocess

GRADE_SCHEMA = {
    "type": "object",
    "properties": {
        "grade": {"type": "string", "enum": ["right", "right_with_caveat", "partial", "wrong", "didnt_know"]},
        "verdict": {"type": "string"},
        "explanation": {"type": "string"},
        "missing": {"type": "string"},
    },
    "required": ["grade", "verdict", "explanation", "missing"],
}

PHRASE_SCHEMA = {
    "type": "object",
    "properties": {"question_en": {"type": "string"}},
    "required": ["question_en"],
}

RULES = """You are a patient and demanding backend study instructor.
Grade ONLY from what the student wrote. Grades:
- right: the core is correct; missing extras are extensions, not gaps.
- right_with_caveat: correct core, but one asked part is missing or loose.
- partial: part of what was asked is right, a key part is missing or wrong.
- wrong: the main claim is wrong.
- didnt_know: the student said they do not know, or gave nothing usable.
Rules:
- Grade the idea, not the vocabulary: a correct idea in the student's own words counts. A label developers commonly use is fine.
- Never penalize something the question did not ask. Never invent an API, command or behavior; if unsure, say "from memory, not checked".
- Answers may be dictated by voice: obvious transcription slips (several -> severe) are not errors; mention the reading you assumed.
- Missing imports or typos in code are not errors; only logic and concepts are.
Write in plain, short English. "verdict": one line starting with the grade word (Right., Right, with one caveat., Partial., Wrong., Didn't know.).
"explanation": short Markdown (a small table is welcome), what was right, what was missing, the correct idea.
"missing": one short line with the gap, or "nothing essential"."""

PHRASE_RULES = """Rewrite this study question in clear English for an interview-style quiz.
Keep its meaning and level. Do not add parts it does not ask. Make vague parts explicit:
if the answer is a list, say how many items are expected; for a "difference" question, name the axis
being compared, without giving away the answer. Return only the question."""


# Model and effort come from config/options.json (defaults) and the saved settings.
DEFAULT_SETTINGS = {"model": "claude-opus-5-5", "effort": "high"}


class ClaudeUnavailable(RuntimeError):
    pass


def _run(prompt, system, schema, settings=None, timeout=300):
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeUnavailable("The `claude` command was not found. Install Claude Code first.")
    cmd = [exe, "-p", prompt, "--output-format", "json", "--tools", "", "--no-session-persistence",
           "--system-prompt", system, "--json-schema", json.dumps(schema)]
    settings = {**DEFAULT_SETTINGS, **{k: v for k, v in (settings or {}).items() if k in DEFAULT_SETTINGS}}
    cmd += ["--model", settings["model"], "--effort", settings["effort"]]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        raise ClaudeUnavailable((proc.stderr or proc.stdout or "no output from claude")[:500])
    if out.get("is_error"):
        msg = out.get("result") or out.get("api_error") or "claude returned an error"
        if out.get("api_error") == "no_credential":
            msg = "Claude Code is not signed in. Use the Sign in button (it opens Anthropic's own login page)."
        raise ClaudeUnavailable(msg)
    structured = out.get("structured_output")
    if structured is None:
        try:
            structured = json.loads(out.get("result", ""))
        except (TypeError, json.JSONDecodeError):
            raise ClaudeUnavailable("Claude did not return the expected JSON.")
    return structured


def grade(question, answer, history_gaps="", settings=None):
    prompt = f"Question: {question}\n\nThe student's answer: {answer}"
    if history_gaps:
        prompt += f"\n\nThis is a retry. Gaps noted last time: {history_gaps}\nIf the same gap is back, say 'same caveat as last time'."
    return _run(prompt, RULES, GRADE_SCHEMA, settings)


def phrase(question, settings=None):
    return _run(f"Question: {question}", PHRASE_RULES, PHRASE_SCHEMA, settings)["question_en"]


def auth_status():
    exe = shutil.which("claude")
    if not exe:
        return {"installed": False, "logged_in": False}
    proc = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30)
    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError:
        info = {}
    return {"installed": True, "logged_in": bool(info.get("loggedIn")), "method": info.get("authMethod")}


def start_login():
    """Start Anthropic's own login flow (it opens the browser). The app never sees the credentials."""
    exe = shutil.which("claude")
    if not exe:
        raise ClaudeUnavailable("The `claude` command was not found.")
    subprocess.Popen([exe, "auth", "login"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
