const $ = (s) => document.querySelector(s);
const LEVEL_NAMES = {junior: "Junior", mid_senior: "Mid-Senior", senior: "Senior", specialist: "Specialist"};
const LEVEL = new Proxy(LEVEL_NAMES, {get: (o, k) => o[k] || String(k).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())});
const GRADE = {right: "Right", right_with_caveat: "Right, with caveat", right_with_help: "Right, with help",
  partial: "Partial", wrong: "Wrong", didnt_know: "Didn't know", no_answer: "No answer", not_asked: "Not asked"};
let current = null, currentSubject = null;

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(data.detail || r.statusText);
  return data;
}
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));

// Small Markdown: tables, code blocks, inline code, bold, lists, paragraphs.
function md(src) {
  const lines = String(src || "").split("\n"); let out = "", i = 0;
  const inline = (t) => esc(t).replace(/`([^`]+)`/g, "<code>$1</code>").replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>");
  while (i < lines.length) {
    const l = lines[i];
    if (l.startsWith("```")) { let code = []; i++; while (i < lines.length && !lines[i].startsWith("```")) code.push(lines[i++]); i++;
      out += `<pre><code>${esc(code.join("\n"))}</code></pre>`; continue; }
    if (l.trim().startsWith("|")) { const rows = []; while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(lines[i++]);
      const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const body = rows.filter((r, k) => !(k === 1 && /^[\s|:-]+$/.test(r)));
      out += "<table>" + body.map((r, k) => "<tr>" + cells(r).map((c) => k === 0 ? `<th>${inline(c)}</th>` : `<td>${inline(c)}</td>`).join("") + "</tr>").join("") + "</table>"; continue; }
    if (/^\s*[-*] /.test(l)) { let items = []; while (i < lines.length && /^\s*[-*] /.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*] /, ""));
      out += "<ul>" + items.map((t) => `<li>${inline(t)}</li>`).join("") + "</ul>"; continue; }
    if (l.trim()) out += `<p>${inline(l)}</p>`; i++;
  }
  return out;
}

// Views
document.querySelectorAll("nav button").forEach((b) => b.onclick = () => show(b.dataset.view));
function show(view) {
  document.querySelectorAll("nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === view));
  ({practice: loadNext, progress: loadProgress, subjects: loadSubjects, notes: loadNotes, editor: renderEditor, settings: () => renderSettings()})[view]();
}

// Claude sign-in status
async function loadClaude() {
  const s = await api("/api/claude/status");
  const el = $("#claude");
  if (!s.installed) el.textContent = "Claude Code not installed";
  else if (s.logged_in) el.textContent = "Claude: signed in";
  else { el.innerHTML = 'Claude: not signed in <button class="ghost" id="login">Sign in</button>';
    $("#login").onclick = async () => { await api("/api/claude/login", {}); el.textContent = "Finish signing in on the browser page, then reload."; }; }
}

// Practice
async function loadNext() {
  $("#result").hidden = true; $("#q-card").hidden = false; $("#answer").value = ""; $("#status").textContent = "";
  current = await api("/api/next");
  if (current.done) { $("#q-text").textContent = "Nothing left to ask. Every level is done."; return; }
  $("#q-subject").textContent = current.subject_name; $("#q-level").textContent = LEVEL[current.level];
  $("#q-retry").hidden = !current.retry; $("#q-number").textContent = current.number;
  $("#q-pt").textContent = current.question;
  if (current.question_en) { $("#q-text").textContent = current.question_en; return; }
  $("#q-text").textContent = current.question;
  try { $("#status").textContent = "Phrasing in English…"; const p = await api(`/api/phrase/${current.number}`, {});
    $("#q-text").textContent = p.question_en; $("#status").textContent = ""; }
  catch (e) { $("#status").textContent = e.message; }
}
$("#submit").onclick = async () => {
  const answer = $("#answer").value.trim(); if (!answer) return;
  $("#submit").disabled = true; $("#status").textContent = "Grading…";
  try {
    const r = await api("/api/answer", {number: current.number, answer});
    $("#verdict").textContent = r.verdict; $("#verdict").className = "verdict " + r.grade;
    $("#explanation").innerHTML = md(r.explanation); $("#q-notes").value = current.notes || "";
    $("#q-card").hidden = true; $("#result").hidden = false;
  } catch (e) { $("#status").textContent = e.message; }
  $("#submit").disabled = false;
};
$("#skip").onclick = async () => { await api("/api/skip-question", {}); loadNext(); };
$("#next").onclick = loadNext;
$("#save-q-notes").onclick = async () => { await api("/api/notes", {number: current.number, text: $("#q-notes").value}); $("#save-q-notes").textContent = "Saved"; setTimeout(() => $("#save-q-notes").textContent = "Save notes", 1200); };

// Progress
async function loadProgress() {
  const o = await api("/api/overview"), e = o.estimate;
  const eta = e.eta ? new Date(e.eta + "T12:00").toLocaleDateString(undefined, {month: "short", year: "numeric"}) : "—";
  $("#stats").innerHTML = [
    [`${e.done}/${e.total}`, "questions done"],
    [`${e.pace_per_week}`, `per week (last ${e.window_days} days)`],
    [e.weeks_left ? `${e.weeks_left} wk` : "—", "left at this pace"],
    [eta, "specialist estimate"]].map(([b, s]) => `<div class="stat"><b>${b}</b><span>${s}</span></div>`).join("");
  const head = "<tr><th>Subject</th>" + o.levels.map((l) => `<th>${LEVEL[l]}</th>`).join("") + "<th>Working on</th><th>In rotation</th></tr>";
  $("#progress-table").innerHTML = head + o.subjects.map((s) => "<tr><td>" + esc(s.name) + "</td>" + o.levels.map((l) => {
    const v = s.levels[l], pct = v.total ? 100 * v.done / v.total : 0;
    return `<td><div class="bar"><i style="width:${pct}%"></i></div><span class="small muted">${v.done}/${v.total}${v.open ? ` · ${v.open} open` : ""}</span></td>`; }).join("")
    + `<td class="small">${s.working_level === "done" ? "Done" : LEVEL[s.working_level]}</td>`
    + `<td><input type="checkbox" data-subject="${s.key}" ${s.skipped ? "" : "checked"}></td></tr>`).join("");
  document.querySelectorAll("#progress-table input").forEach((c) => c.onchange = () => api("/api/rotation/skip", {subject: c.dataset.subject, skip: !c.checked}));
}
$("#export").onclick = async () => { const r = await api("/api/export", {});
  $("#export-status").textContent = r.rows ? `${r.rows} rows written to ${r.path}` : "Nothing new to export."; };

// Subjects
async function loadSubjects() {
  const o = await api("/api/overview");
  $("#subject-list").innerHTML = o.subjects.map((s) => `<button data-key="${s.key}">${esc(s.name)}</button>`).join("");
  document.querySelectorAll("#subject-list button").forEach((b) => b.onclick = () => openSubject(b.dataset.key));
  openSubject(currentSubject || o.subjects[0].key);
}
async function openSubject(key) {
  currentSubject = key;
  document.querySelectorAll("#subject-list button").forEach((b) => b.classList.toggle("active", b.dataset.key === key));
  const s = await api(`/api/subject/${key}`);
  let h = `<div class="card"><label class="muted small">Notes for ${esc(s.name)}</label><textarea id="subject-notes" rows="3">${esc(s.notes)}</textarea>
    <div class="row"><button class="ghost" id="save-subject-notes">Save</button></div></div>`;
  for (const [lk, qs] of Object.entries(s.levels)) {
    h += `<h2>${LEVEL[lk]}</h2>`;
    for (const [n, q] of Object.entries(qs)) {
      h += `<div class="q"><div class="head"><span class="dot ${q.grade}"></span><span class="muted small">${n}</span><span>${esc(q.question_en || q.question)}</span></div>
        <div class="body"><div class="muted small">${GRADE[q.grade]}${q.date ? " · " + q.date : ""}</div>`
        + q.history.map((a) => `<div class="attempt"><div class="small"><b>${GRADE[a.grade]}</b> ${a.date || ""} <span class="muted">${a.id}</span></div>
          <div class="small">“${esc(a.answer)}”</div><div class="md small">${a.source === "app" ? md(a.feedback) : esc(a.feedback)}</div></div>`).join("")
        + `<textarea rows="2" data-number="${n}" placeholder="Notes">${esc(q.notes)}</textarea></div></div>`;
    }
  }
  $("#subject-detail").innerHTML = h;
  document.querySelectorAll(".q .head").forEach((e) => e.onclick = () => e.parentElement.classList.toggle("open"));
  document.querySelectorAll(".q textarea").forEach((t) => t.onchange = () => api("/api/notes", {number: t.dataset.number, text: t.value}));
  $("#save-subject-notes").onclick = () => api("/api/notes", {subject: key, text: $("#subject-notes").value});
}

// Notes
async function loadNotes() { const o = await api("/api/overview"); $("#general-notes").value = o.general_notes; }
$("#save-general").onclick = async () => { await api("/api/notes", {text: $("#general-notes").value}); $("#notes-status").textContent = "Saved"; };

// Settings (options come from config/options.json, subjects from the study JSON)
let settings = {}, options = {}, settingsSubjects = [];
const darkQuery = window.matchMedia("(prefers-color-scheme: dark)");
function themeKey() {
  return settings.theme === "system" ? options.system_theme[darkQuery.matches ? "dark" : "light"] : settings.theme;
}
function applySettings() {
  const t = options.themes[themeKey()];
  if (t) for (const [name, value] of Object.entries(t.colors)) document.documentElement.style.setProperty("--" + name, value);
  document.documentElement.style.fontSize = (options.font_sizes[settings.font_size] || 15) + "px";
  $("#q-original").hidden = !settings.show_original;
  $("#model-label").textContent = `${options.models[settings.model] || settings.model} · ${settings.effort}`;
}
darkQuery.addEventListener("change", () => settings.theme === "system" && applySettings());
function flash(text) {
  const el = $("#settings-status"); el.textContent = text;
  clearTimeout(flash.t); flash.t = setTimeout(() => el.textContent = "Changes apply right away.", 1800);
}
async function saveSetting(change) {
  try { const r = await api("/api/settings", change); settings = r.settings; applySettings(); renderSettings(false); flash("Saved"); }
  catch (e) { flash("Not saved: " + e.message); }
}
async function loadSettings() {
  const r = await api("/api/settings");
  settings = r.settings; options = r.options; settingsSubjects = r.subjects; options.data_file = r.data_file; applySettings();
}
function swatch(colors) {
  return ["bg", "card", "soft", "accent", "fg"].map((c) => `<i style="background:${colors[c]}"></i>`).join("");
}
async function renderSettings(reload = true) {
  if (reload) await loadSettings();
  const sys = options.system_theme, th = options.themes;
  const cards = [["system", "System", `${th[sys.light].name} / ${th[sys.dark].name}`, th[darkQuery.matches ? sys.dark : sys.light].colors],
    ...Object.entries(th).map(([k, t]) => [k, t.name, t.kind, t.colors])];
  $("#themes").innerHTML = cards.map(([k, name, sub, colors]) => `<button class="theme ${k === settings.theme ? "active" : ""}" data-theme-pick="${k}">
    <div class="swatch">${swatch(colors)}</div>${esc(name)} <small>${esc(sub)}</small></button>`).join("");
  document.querySelectorAll("[data-theme-pick]").forEach((b) => b.onclick = () => saveSetting({theme: b.dataset.themePick}));
  $("#font-sizes").innerHTML = Object.keys(options.font_sizes).map((f) => `<button class="${f === settings.font_size ? "active" : ""}" data-size-pick="${f}">${f[0].toUpperCase() + f.slice(1)}</button>`).join("");
  document.querySelectorAll("[data-size-pick]").forEach((b) => b.onclick = () => saveSetting({font_size: b.dataset.sizePick}));
  $("#model").innerHTML = Object.entries(options.models).map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join("");
  $("#effort").innerHTML = options.efforts.map((e) => `<option value="${e}">${e}</option>`).join("");
  $("#window").innerHTML = options.estimate_windows.map((w) => `<option value="${w}">last ${w} days</option>`).join("");
  $("#model").value = settings.model; $("#effort").value = settings.effort; $("#window").value = settings.estimate_window;
  $("#show-original").checked = settings.show_original; $("#data-file").textContent = options.data_file;
  $("#model").onchange = () => saveSetting({model: $("#model").value});
  $("#effort").onchange = () => saveSetting({effort: $("#effort").value});
  $("#window").onchange = () => saveSetting({estimate_window: Number($("#window").value)});
  $("#show-original").onchange = () => saveSetting({show_original: $("#show-original").checked});
  $("#rotation").innerHTML = settingsSubjects.map((s) => `<label title="${s.levels.map((l) => LEVEL[l]).join(", ")}"><input type="checkbox" data-rot="${s.key}" ${s.skipped ? "" : "checked"}> ${esc(s.name)}</label>`).join("");
  document.querySelectorAll("[data-rot]").forEach((c) => c.onchange = async () => {
    await api("/api/rotation/skip", {subject: c.dataset.rot, skip: !c.checked}); flash("Saved"); });
  const st = await api("/api/claude/status");
  $("#claude-detail").textContent = !st.installed ? "Claude Code not installed" : st.logged_in ? `signed in (${st.method})` : "not signed in";
}
$("#settings-save").onclick = async () => {
  await saveSetting({model: $("#model").value, effort: $("#effort").value, estimate_window: Number($("#window").value),
    show_original: $("#show-original").checked, theme: settings.theme, font_size: settings.font_size});
};
$("#settings-close").onclick = () => show("practice");
$("#export2").onclick = async () => { const r = await api("/api/export", {});
  $("#export2-status").textContent = r.rows ? `${r.rows} rows written to ${r.path}` : "Nothing new to export."; };


// Editor: study JSON (visual or raw) and options file (raw), import and download
let edFile = "study", edMode = "visual", edSubject = null;
function edFlash(text) { const el = $("#ed-status"); el.textContent = text; clearTimeout(edFlash.t); edFlash.t = setTimeout(() => el.textContent = "", 2500); }
async function edOp(op) {
  try { const r = await api("/api/edit", op); edFlash("Saved"); return r; }
  catch (e) {
    if (/confirm/.test(e.message) && confirm(e.message.replace("; confirm to delete", ".") + "\nDelete anyway?")) { const r = await api("/api/edit", {...op, confirm: true}); edFlash("Saved"); return r; }
    edFlash(e.message); throw e;
  }
}
document.querySelectorAll("#ed-file button").forEach((b) => b.onclick = () => { edFile = b.dataset.file; if (edFile === "options") edMode = "raw"; renderEditor(); });
document.querySelectorAll("#ed-mode button").forEach((b) => b.onclick = () => { if (edFile === "options" && b.dataset.mode === "visual") return; edMode = b.dataset.mode; renderEditor(); });
async function renderEditor() {
  document.querySelectorAll("#ed-file button").forEach((b) => b.classList.toggle("active", b.dataset.file === edFile));
  document.querySelectorAll("#ed-mode button").forEach((b) => b.classList.toggle("active", b.dataset.mode === edMode));
  $("#ed-mode").querySelector("[data-mode=visual]").disabled = edFile === "options";
  $("#ed-download").href = `/api/download/${edFile}`;
  $("#ed-import").parentElement.hidden = edFile !== "study";
  $("#ed-visual").hidden = edMode !== "visual"; $("#ed-raw").hidden = edMode !== "raw";
  if (edMode === "raw") { const r = await api(`/api/raw/${edFile}`); $("#ed-text").value = r.text; $("#ed-raw-status").textContent = r.path; return; }
  const o = await api("/api/overview");
  if (!o.subjects.find((s) => s.key === edSubject)) edSubject = o.subjects[0]?.key;
  $("#ed-subjects").innerHTML = o.subjects.map((s) => `<div class="sub"><button class="name ${s.key === edSubject ? "active" : ""}" data-key="${s.key}">${esc(s.name)}</button>
    <button class="mv link" data-up="${s.key}" title="Move up">↑</button><button class="mv link" data-down="${s.key}" title="Move down">↓</button></div>`).join("");
  document.querySelectorAll("#ed-subjects .name").forEach((b) => b.onclick = () => { edSubject = b.dataset.key; renderEditor(); });
  document.querySelectorAll("[data-up]").forEach((b) => b.onclick = async () => { await edOp({op: "move_subject", key: b.dataset.up, direction: "up"}); renderEditor(); });
  document.querySelectorAll("[data-down]").forEach((b) => b.onclick = async () => { await edOp({op: "move_subject", key: b.dataset.down, direction: "down"}); renderEditor(); });
  if (edSubject) renderEditorSubject();
  else $("#ed-detail").innerHTML = '<p class="muted">No subjects yet. Add one on the left, or import a file.</p>';
}
async function renderEditorSubject() {
  const s = await api(`/api/subject/${edSubject}`), levels = Object.keys(s.levels);
  let h = `<div class="ed-head"><input id="ed-name" value="${esc(s.name)}"><span class="muted small">${esc(edSubject)}</span>
    <button class="link" id="ed-del-subject">Delete subject</button></div>`;
  for (const [lk, qs] of Object.entries(s.levels)) {
    h += `<div class="ed-level"><div class="lh"><h2>${LEVEL[lk]} <span class="muted small">${Object.keys(qs).length}</span></h2>
      <button class="link" data-del-level="${lk}">Delete level</button></div>`;
    for (const [n, q] of Object.entries(qs)) {
      h += `<div class="ed-q" data-n="${esc(n)}"><div class="top"><span class="dot ${q.grade}"></span><span>${esc(n)}</span><span>${GRADE[q.grade]}${q.history.length ? ` · ${q.history.length} answer${q.history.length > 1 ? "s" : ""}` : ""}</span>
        <span class="sp"></span><select data-move="${esc(n)}">${levels.map((l) => `<option value="${l}" ${l === lk ? "selected" : ""}>${LEVEL[l]}</option>`).join("")}</select>
        <button class="link" data-del-q="${esc(n)}">Delete</button></div>
        <textarea rows="2" data-field="question">${esc(q.question)}</textarea>
        <input data-field="question_en" placeholder="English wording (filled by Claude when first asked)" value="${esc(q.question_en || "")}"></div>`;
    }
    h += `<div class="add-row"><input data-new-q="${lk}" placeholder="New ${LEVEL[lk]} question"><button class="ghost" data-add-q="${lk}">Add</button></div></div>`;
  }
  h += `<div class="add-row" style="margin-top:22px"><input id="ed-new-level" placeholder="New level (e.g. specialist)"><button class="ghost" id="ed-add-level">Add level</button></div>
    <p class="muted small">Grades and answers are not edited here: they only come from graded answers.</p>`;
  $("#ed-detail").innerHTML = h;
  $("#ed-name").onchange = async () => { await edOp({op: "rename_subject", key: edSubject, name: $("#ed-name").value}); renderEditor(); };
  $("#ed-del-subject").onclick = async () => { if (!confirm(`Delete the subject "${s.name}"?`)) return; await edOp({op: "delete_subject", key: edSubject}); edSubject = null; renderEditor(); };
  document.querySelectorAll("[data-del-level]").forEach((b) => b.onclick = async () => { if (!confirm(`Delete the level ${LEVEL[b.dataset.delLevel]}?`)) return; await edOp({op: "delete_level", subject: edSubject, level: b.dataset.delLevel}); renderEditorSubject(); });
  document.querySelectorAll(".ed-q [data-field]").forEach((f) => f.onchange = () => edOp({op: "update_question", number: f.closest(".ed-q").dataset.n, [f.dataset.field]: f.value}));
  document.querySelectorAll("[data-move]").forEach((sel) => sel.onchange = async () => { await edOp({op: "move_question", number: sel.dataset.move, level: sel.value}); renderEditorSubject(); });
  document.querySelectorAll("[data-del-q]").forEach((b) => b.onclick = async () => { if (!confirm(`Delete ${b.dataset.delQ}?`)) return; await edOp({op: "delete_question", number: b.dataset.delQ}); renderEditorSubject(); });
  document.querySelectorAll("[data-add-q]").forEach((b) => b.onclick = async () => { const inp = document.querySelector(`[data-new-q="${b.dataset.addQ}"]`);
    if (!inp.value.trim()) return; await edOp({op: "add_question", subject: edSubject, level: b.dataset.addQ, question: inp.value}); renderEditorSubject(); });
  $("#ed-add-level").onclick = async () => { if (!$("#ed-new-level").value.trim()) return; await edOp({op: "add_level", subject: edSubject, level: $("#ed-new-level").value}); renderEditorSubject(); };
}
$("#ed-add-subject").onclick = async () => { const v = $("#ed-new-subject").value.trim(); if (!v) return;
  const r = await edOp({op: "add_subject", key: v, name: v}); edSubject = r.key; $("#ed-new-subject").value = ""; renderEditor(); };
$("#ed-check").onclick = async () => {
  try { await fetchJSON("PUT", `/api/raw/${edFile}`, {text: $("#ed-text").value, check_only: true}); $("#ed-raw-status").textContent = "Valid JSON"; }
  catch (e) { $("#ed-raw-status").textContent = e.message; } };
$("#ed-save").onclick = async () => {
  try { await fetchJSON("PUT", `/api/raw/${edFile}`, {text: $("#ed-text").value}); $("#ed-raw-status").textContent = "Saved (backup kept)";
    if (edFile === "options") await loadSettings(); }
  catch (e) { $("#ed-raw-status").textContent = e.message; } };
async function fetchJSON(method, path, body) {
  const r = await fetch(path, {method, headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const d = await r.json().catch(() => ({})); if (!r.ok) throw new Error(d.detail || r.statusText); return d;
}
let pendingImport = null;
$("#ed-import").onchange = async (ev) => {
  const file = ev.target.files[0]; if (!file) return;
  pendingImport = {name: file.name, text: await file.text()}; ev.target.value = "";
  $("#ed-import-name").textContent = file.name; $("#ed-import-panel").hidden = false;
};
async function runImport(mode) {
  $("#ed-import-panel").hidden = true;
  try { const r = await api("/api/import", {text: pendingImport.text, mode});
    edFlash(r.mode === "replace" ? `Replaced: ${r.questions} questions` : `Merged: ${r.added} added, ${r.updated} updated`); edSubject = null; renderEditor(); }
  catch (e) { edFlash("Import failed: " + e.message); }
  pendingImport = null;
}
$("#ed-import-merge").onclick = () => runImport("merge");
$("#ed-import-replace").onclick = () => { if (confirm("Replace ALL study content with this file? A backup is kept.")) runImport("replace"); };
$("#ed-import-cancel").onclick = () => { pendingImport = null; $("#ed-import-panel").hidden = true; };

loadSettings().then(() => { loadClaude(); loadNext(); });