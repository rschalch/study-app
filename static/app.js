const $ = (s) => document.querySelector(s);
const LEVEL_NAMES = {junior: "Junior", mid_senior: "Mid-Senior", senior: "Senior", specialist: "Specialist"};
// Labels and class names built from data are escaped here, once (a level or grade key comes from the user's file).
const LEVEL = new Proxy(LEVEL_NAMES, {get: (o, k) => o[k] || esc(String(k).replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase()))});
const cls = (v) => String(v ?? "").replace(/[^a-z0-9_-]/gi, "");
const GRADE_NAMES = {right: "Right", right_with_caveat: "Right, with caveat", right_with_help: "Right, with help",
  partial: "Partial", partial_with_help: "Partial, with help", wrong: "Wrong", forgot: "Forgot", didnt_know: "Didn't know",
  no_answer: "No answer", other: "Other", not_asked: "Not asked"};
const GRADE = new Proxy(GRADE_NAMES, {get: (o, k) => o[k] || esc(k)});
let current = null, currentSubject = null;

async function api(path, body) {
  const opt = body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail || r.statusText));
  return data;
}
function esc(s) { return String(s ?? "").replace(/[&<>"']/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c])); }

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
    const hm = /^(#{1,4}) (.*)/.exec(l);
    if (hm) { out += `<h${hm[1].length}>${inline(hm[2])}</h${hm[1].length}>`; i++; continue; }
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
  ({practice: () => loadNext(false), progress: loadProgress, subjects: loadSubjects, notes: () => loadNotes(), journal: () => renderJournal(true), editor: renderEditor, settings: () => renderSettings()})[view]();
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
let practiceToken = 0, grading = false;
async function loadNext(force = true) {
  // Coming back to Practice must not wipe a typed answer or a result on screen.
  if (!force && current && !current.done && ($("#answer").value.trim() || !$("#result").hidden || grading)) return;
  const token = ++practiceToken;
  $("#result").hidden = true; $("#q-card").hidden = false; $("#answer").value = ""; $("#status").textContent = "";
  const next = await api("/api/next");
  if (token !== practiceToken) return;          // a newer load started meanwhile
  current = next;
  const done = !!current.done;
  ["#answer", "#submit", "#skip"].forEach((s) => $(s).disabled = done);
  if (done) {
    ["#q-subject", "#q-level", "#q-number", "#q-pt"].forEach((s) => $(s).textContent = "");
    $("#q-retry").hidden = true;
    $("#q-text").textContent = "Nothing to ask right now. Every level is done, or the only questions left were already answered today.";
    return;
  }
  $("#q-subject").textContent = current.subject_name; $("#q-level").textContent = LEVEL_NAMES[current.level] || current.level;
  $("#q-retry").hidden = !current.retry; $("#q-number").textContent = current.number;
  $("#q-pt").textContent = current.question;
  if (current.question_en) { $("#q-text").textContent = current.question_en; return; }
  $("#q-text").textContent = current.question;
  const asked = current;
  try {
    $("#status").textContent = "Phrasing in English…";
    const p = await api("/api/phrase", {number: asked.number, subject: asked.subject});
    if (current !== asked || token !== practiceToken) return;   // the card moved on: do not paint the old wording
    current.question_en = p.question_en; $("#q-text").textContent = p.question_en; $("#status").textContent = "";
  } catch (e) { if (current === asked) $("#status").textContent = e.message; }
}
$("#submit").onclick = async () => {
  const answer = $("#answer").value.trim(); if (!answer || !current || current.done) return;
  const asked = current;
  grading = true; $("#submit").disabled = $("#skip").disabled = true; $("#status").textContent = "Grading…";
  try {
    const r = await api("/api/answer", {number: asked.number, subject: asked.subject, answer});
    $("#verdict").textContent = r.verdict; $("#verdict").className = "verdict " + cls(r.grade);
    $("#explanation").innerHTML = md(r.explanation); $("#q-notes").value = asked.notes || "";
    $("#q-card").hidden = true; $("#result").hidden = false;
  } catch (e) { $("#status").textContent = e.message; }
  grading = false; $("#submit").disabled = $("#skip").disabled = false;
};
$("#skip").onclick = async () => { if (grading) return; await api("/api/skip-question", {}); loadNext(); };
$("#next").onclick = () => loadNext();
$("#save-q-notes").onclick = async () => { await api("/api/notes", {number: current.number, subject: current.subject, text: $("#q-notes").value}); $("#save-q-notes").textContent = "Saved"; setTimeout(() => $("#save-q-notes").textContent = "Save notes", 1200); };

// Progress: colored tiles, donut, level ladder, weekly chart, heatmap, subject bars
const ORDER = ["right", "right_with_caveat", "right_with_help", "partial", "partial_with_help", "wrong", "forgot", "didnt_know", "no_answer", "other"];
const gc = (g) => `var(--g-${cls(g)})`;
function donutSVG(parts, size = 170, width = 26, center = "") {
  const total = parts.reduce((a, p) => a + p.value, 0) || 1, r = (size - width) / 2, C = 2 * Math.PI * r;
  let off = 0, arcs = "";
  for (const p of parts) { if (!p.value) continue; const len = C * p.value / total;
    arcs += `<circle r="${r}" cx="${size / 2}" cy="${size / 2}" fill="none" stroke="${p.color}" stroke-width="${width}"
      stroke-dasharray="${len} ${C - len}" stroke-dashoffset="${-off}" transform="rotate(-90 ${size / 2} ${size / 2})"><title>${p.label}: ${p.value}</title></circle>`;
    off += len; }
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle r="${r}" cx="${size / 2}" cy="${size / 2}" fill="none" stroke="var(--soft)" stroke-width="${width}"/>${arcs}${center}</svg>`;
}
function ringSVG(pct, size = 84) {
  const r = 34, C = 2 * Math.PI * r;
  return `<svg width="${size}" height="${size}" viewBox="0 0 84 84"><circle r="${r}" cx="42" cy="42" fill="none" stroke="rgba(255,255,255,.25)" stroke-width="9"/>
    <circle r="${r}" cx="42" cy="42" fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" stroke-dasharray="${C * pct} ${C}" transform="rotate(-90 42 42)"/>
    <text x="42" y="47" text-anchor="middle" style="fill:#fff;font-size:17px;font-weight:700">${Math.round(pct * 100)}%</text></svg>`;
}
const stackHTML = (by, total) => `<div class="stack">${ORDER.concat(["not_asked"]).map((g) => by[g] ? `<i style="width:${100 * by[g] / total}%;background:${gc(g)}" title="${GRADE[g]}: ${by[g]}"></i>` : "").join("")}</div>`;
// Light violet for a little done, deep green for all done; text color follows the lightness.
function heatColor(pct) {
  if (pct <= 0) return {bg: "var(--soft)", fg: "var(--muted)"};
  const light = 78 - 40 * pct;
  return {bg: `hsl(${255 - 115 * pct} 72% ${light}%)`, fg: light < 60 ? "#fff" : "#1e1b4b"};
}
let pgResize;
window.addEventListener("resize", () => { clearTimeout(pgResize); pgResize = setTimeout(() => $("#progress").classList.contains("active") && loadProgress(), 200); });
async function loadProgress() {
  const st = await api("/api/stats"), e = st.estimate;
  const eta = e.eta ? new Date(e.eta + "T12:00").toLocaleDateString(undefined, {month: "short", year: "numeric"}) : "—";
  const icon = (path) => `<svg class="bg" width="110" height="110" viewBox="0 0 24 24" fill="#fff">${path}</svg>`;
  $("#pg-hero").innerHTML = `
    <div class="tile t1 ring">${ringSVG(e.total ? e.done / e.total : 0)}<div><b>${e.done}<span style="font-size:16px"> / ${e.total}</span></b><span>questions done</span><small>${e.remaining} to go for Specialist</small></div></div>
    <div class="tile t2">${icon('<path d="M3 17l6-6 4 4 8-8v6h2V3h-10v2h6l-6 6-4-4-8 8z"/>')}<b>${e.pace_per_week}</b><span>done per week</span><small>last ${e.window_days} days · ${e.counted_in_window} done</small></div>
    <div class="tile t3">${icon('<path d="M12 2a10 10 0 100 20 10 10 0 000-20zm1 11h-5v-2h3V6h2z"/>')}<b>${e.weeks_left ? Math.round(e.weeks_left) : "—"}</b><span>weeks left at this pace</span><small>${e.weeks_left ? "about " + Math.round(e.weeks_left / 4.35) + " months" : "no pace yet"}</small></div>
    <div class="tile t4">${icon('<path d="M12 2l3 7h7l-5.5 4.5L18.5 21 12 16.5 5.5 21l2-7.5L2 9h7z"/>')}<b>${eta}</b><span>Specialist estimate</span><small>${st.answers_total} answers on record</small></div>`;
  // Donut of every answer
  const parts = ORDER.map((g) => ({label: GRADE[g], value: st.answers_by_grade[g] || 0, color: gc(g)}));
  const center = `<text x="75" y="74" text-anchor="middle" style="font-size:26px;font-weight:700;fill:var(--fg)">${st.answers_total}</text><text x="75" y="92" text-anchor="middle">answers</text>`;
  $("#pg-donut").innerHTML = donutSVG(parts, 150, 22, center) + `<div>${parts.filter((p) => p.value).map((p) =>
    `<div style="font-size:13px;margin:3px 0"><span class="sw" style="background:${p.color}"></span>${p.label} <b>${p.value}</b> <span class="muted">${Math.round(100 * p.value / st.answers_total)}%</span></div>`).join("")}</div>`;
  // Level ladder (latest grade of each question)
  const lv = {}; st.subjects.forEach((s) => Object.entries(s.levels).forEach(([l, v]) => {
    lv[l] = lv[l] || {total: 0, by: {}}; lv[l].total += v.total; Object.entries(v.by_grade).forEach(([g, n]) => lv[l].by[g] = (lv[l].by[g] || 0) + n); }));
  $("#pg-ladder").innerHTML = Object.entries(lv).map(([l, v]) => `<div class="ladder-row"><b>${LEVEL[l]}</b>${stackHTML(v.by, v.total)}
    <span class="muted">${v.by.right || 0}/${v.total}</span></div>`).join("") + `<div class="legend"><span><i style="background:var(--g-right)"></i>Right</span>
    <span><i style="background:var(--g-partial)"></i>Partial and caveats</span><span><i style="background:var(--g-wrong)"></i>Wrong</span><span><i style="background:var(--g-not_asked);border:1px solid var(--border)"></i>Not asked</span></div>`;
  // Weekly stacked bars
  const W = Math.max(280, $("#pg-weeks").clientWidth || 600), H = 200, pad = 26, weeks = st.weeks.slice(-16);
  const max = Math.max(1, ...weeks.map((w) => Object.values(w.by_grade).reduce((a, b) => a + b, 0)));
  const bw = (W - pad * 2) / Math.max(weeks.length, 1);
  let bars = "";
  weeks.forEach((w, i) => { let y = H - pad;
    ORDER.forEach((g) => { const n = w.by_grade[g] || 0; if (!n) return; const h = (H - pad * 2) * n / max; y -= h;
      bars += `<rect x="${pad + i * bw + bw * .15}" y="${y}" width="${bw * .7}" height="${h}" rx="3" fill="${gc(g)}"><title>${w.week}: ${GRADE[g]} ${n}</title></rect>`; });
    const d = new Date(w.week + "T12:00");
    bars += `<text x="${pad + i * bw + bw / 2}" y="${H - 8}" text-anchor="middle">${d.toLocaleDateString(undefined, {day: "numeric", month: "short"})}</text>`; });
  const grid = [0, .5, 1].map((t) => `<line x1="${pad}" x2="${W - pad}" y1="${H - pad - (H - pad * 2) * t}" y2="${H - pad - (H - pad * 2) * t}" stroke="var(--border)"/>
    <text x="${pad - 6}" y="${H - pad - (H - pad * 2) * t + 4}" text-anchor="end">${Math.round(max * t)}</text>`).join("");
  $("#pg-weeks").innerHTML = weeks.length ? `<svg width="100%" viewBox="0 0 ${W} ${H}">${grid}${bars}</svg>` : '<p class="muted">No dated answers yet.</p>';
  $("#pg-legend").innerHTML = ORDER.filter((g) => st.answers_by_grade[g]).map((g) => `<span><i style="background:${gc(g)}"></i>${GRADE[g]}</span>`).join("")
    + (st.answers_undated ? `<span>· ${st.answers_undated} early answers have no date</span>` : "");
  // Heatmap subjects x levels
  const levels = Object.keys(lv);
  $("#pg-heat").innerHTML = `<div class="heat" style="grid-template-columns:160px repeat(${levels.length},1fr)"><div></div>${levels.map((l) => `<div class="h">${LEVEL[l]}</div>`).join("")}`
    + st.subjects.map((s) => `<div class="n" title="${esc(s.name)}">${esc(s.name)}</div>` + levels.map((l) => { const v = s.levels[l] || {total: 0, by_grade: {}};
      const done = v.by_grade.right || 0, asked = v.total - (v.by_grade.not_asked || 0), pct = v.total ? done / v.total : 0;
      return `<div class="c" style="background:${heatColor(pct).bg};color:${heatColor(pct).fg}" title="${done} done, ${asked} asked, ${v.total} questions">${done}/${v.total}</div>`; }).join("")).join("") + "</div>";
  // Subject bars
  const lvlColor = {junior: "#0ea5e9", mid_senior: "#8b5cf6", senior: "#f59e0b", specialist: "#ef4444", done: "#22c55e"};
  $("#pg-bars").innerHTML = st.subjects.map((s) => { const by = {}; let total = 0;
    Object.values(s.levels).forEach((v) => { total += v.total; Object.entries(v.by_grade).forEach(([g, n]) => by[g] = (by[g] || 0) + n); });
    return `<div class="subj-row"><span title="${esc(s.name)}">${esc(s.name)}</span>${stackHTML(by, total || 1)}
      <span class="lvl" style="background:${lvlColor[s.working_level] || "#64748b"}">${s.working_level === "done" ? "Done" : LEVEL[s.working_level]}</span></div>`; }).join("");
}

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
      h += `<div class="q"><div class="head"><span class="dot ${cls(q.grade)}"></span><span class="muted small">${esc(n)}</span><span>${esc(q.question_en || q.question)}</span></div>
        <div class="body"><div class="muted small">${GRADE[q.grade]}${q.date ? " · " + esc(q.date) : ""}</div>`
        + q.history.map((a) => `<div class="attempt"><div class="small"><b>${GRADE[a.grade]}</b> ${esc(a.date)} <span class="muted">${esc(a.id)}</span></div>
          <div class="small">“${esc(a.answer)}”</div><div class="md small">${a.source === "app" ? md(a.feedback) : esc(a.feedback)}</div></div>`).join("")
        + `<textarea rows="2" data-number="${esc(n)}" placeholder="Notes">${esc(q.notes)}</textarea></div></div>`;
    }
  }
  $("#subject-detail").innerHTML = h;
  document.querySelectorAll(".q .head").forEach((e) => e.onclick = () => e.parentElement.classList.toggle("open"));
  document.querySelectorAll(".q textarea").forEach((t) => t.onchange = () => api("/api/notes", {number: t.dataset.number, subject: currentSubject, text: t.value}));
  $("#save-subject-notes").onclick = () => api("/api/notes", {subject: key, text: $("#subject-notes").value});
}

// Notebook: free notes plus question and subject notes; filter by subject, level, pin and text
let nb = {data: null, subject: "all", level: "all", editing: null};
const nbHue = (key) => { if (!key) return 230; let h = 0; for (const c of key) h = (h * 31 + c.charCodeAt(0)) % 360; return h; };
const nbColor = (key) => key ? `hsl(${nbHue(key)} 65% 52%)` : "var(--accent)";
const subjName = (key) => (nb.data.subjects.find((s) => s.key === key) || {}).name || "General";
async function loadNotes(reload = true) {
  if (reload || !nb.data) nb.data = await api("/api/notebook");
  const d = nb.data;
  $("#nb-subject").innerHTML = `<option value="all">All subjects</option><option value="">General</option>` + d.subjects.map((s) => `<option value="${s.key}">${esc(s.name)}</option>`).join("");
  $("#nb-subject").value = nb.subject;
  $("#nb-levels").innerHTML = ["all", ...d.levels].map((l) => `<button data-l="${esc(l)}" class="${nb.level === l ? "active" : ""}">${l === "all" ? "All levels" : LEVEL[l]}</button>`).join("");
  document.querySelectorAll("#nb-levels button").forEach((b) => b.onclick = () => { nb.level = b.dataset.l; loadNotes(false); });
  const q = $("#nb-search").value.trim().toLowerCase();
  const list = d.items.filter((n) => (nb.subject === "all" || n.subject === nb.subject) && (nb.level === "all" || n.level === nb.level)
    && (!$("#nb-pinned").checked || n.pinned) && (!q || `${n.title} ${n.body}`.toLowerCase().includes(q)))
    .sort((a, b) => (b.pinned - a.pinned) || String(b.updated).localeCompare(String(a.updated)));
  $("#nb-count").textContent = `${list.length} of ${d.items.length} notes`;
  $("#nb-grid").innerHTML = list.length ? list.map((n) => `<div class="nb-card" data-id="${esc(n.id)}" style="--nb:${nbColor(n.subject)}">
      <h4>${n.pinned ? "📌" : ""}<span title="${esc(n.title)}">${esc(n.title || "Untitled")}</span></h4>
      <div class="md">${md(n.body)}</div>
      <div class="nb-tags"><span class="nb-tag">${esc(subjName(n.subject))}</span>${n.level ? `<span class="nb-tag soft">${LEVEL[n.level]}</span>` : ""}
      ${n.kind === "question" ? `<span class="nb-tag soft">question ${esc(n.number)}</span>` : n.kind === "subject" ? '<span class="nb-tag soft">subject note</span>' : ""}
      ${n.updated ? `<span class="nb-tag soft">${String(n.updated).slice(0, 10)}</span>` : ""}</div></div>`).join("")
    : `<div class="nb-empty">No notes here yet. Click <b>+ New note</b> to write one.</div>`;
  document.querySelectorAll(".nb-card").forEach((c) => c.onclick = () => nbOpen(d.items.find((n) => n.id === c.dataset.id)));
}
function nbOpen(note) {
  const d = nb.data, fresh = !note;
  nb.editing = note || {id: null, kind: "note", title: "", body: "", subject: nb.subject === "all" ? "" : nb.subject, level: nb.level === "all" ? "" : nb.level, pinned: false};
  const n = nb.editing, fixed = n.kind !== "note";
  $("#nb-title").value = n.title; $("#nb-title").disabled = fixed; $("#nb-pin").checked = !!n.pinned; $("#nb-pin").parentElement.hidden = fixed;
  $("#nb-m-subject").innerHTML = `<option value="">General</option>` + d.subjects.map((s) => `<option value="${s.key}">${esc(s.name)}</option>`).join("");
  $("#nb-m-level").innerHTML = `<option value="">Any level</option>` + d.levels.map((l) => `<option value="${esc(l)}">${LEVEL[l]}</option>`).join("");
  $("#nb-m-subject").value = n.subject; $("#nb-m-level").value = n.level;
  $("#nb-m-subject").disabled = $("#nb-m-level").disabled = fixed;
  $("#nb-m-kind").textContent = n.kind === "question" ? `Note on question ${n.number} (also shown in Practice and Subjects)` : n.kind === "subject" ? "Subject note" : "";
  $("#nb-body").value = n.body; $("#nb-preview").innerHTML = md(n.body);
  $("#nb-delete").hidden = fresh; $("#nb-status").textContent = "";
  $("#nb-modal").hidden = false; (fixed ? $("#nb-body") : $("#nb-title")).focus();
}
$("#nb-body").oninput = () => $("#nb-preview").innerHTML = md($("#nb-body").value);
$("#nb-new").onclick = () => nbOpen(null);
$("#nb-cancel").onclick = () => $("#nb-modal").hidden = true;
$("#nb-modal").onclick = (e) => { if (e.target.id === "nb-modal") $("#nb-modal").hidden = true; };
document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !$("#nb-modal").hidden) $("#nb-modal").hidden = true; });
$("#nb-save").onclick = async () => {
  const n = nb.editing, body = {title: $("#nb-title").value, body: $("#nb-body").value, subject: $("#nb-m-subject").value,
    level: $("#nb-m-level").value, pinned: $("#nb-pin").checked, color: ""};
  try {
    if (n.id) await fetchJSON("PUT", `/api/notebook/${encodeURIComponent(n.id)}`, body); else await api("/api/notebook", body);
    $("#nb-modal").hidden = true; loadNotes();
  } catch (e) { $("#nb-status").textContent = e.message; }
};
$("#nb-delete").onclick = async () => {
  const n = nb.editing; if (!confirm(`Delete "${n.title || "this note"}"?`)) return;
  await fetchJSON("DELETE", `/api/notebook/${encodeURIComponent(n.id)}`, {}); $("#nb-modal").hidden = true; loadNotes();
};
$("#nb-search").oninput = () => loadNotes(false);
$("#nb-subject").onchange = () => { nb.subject = $("#nb-subject").value; loadNotes(false); };
$("#nb-pinned").onchange = () => loadNotes(false);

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
  return ["bg", "card", "soft", "accent", "fg"].map((c) => `<i style="background:${esc(colors[c])}"></i>`).join("");
}
async function renderSettings(reload = true) {
  if (reload) await loadSettings();
  const sys = options.system_theme, th = options.themes;
  const cards = [["system", "System", `${th[sys.light].name} / ${th[sys.dark].name}`, th[darkQuery.matches ? sys.dark : sys.light].colors],
    ...Object.entries(th).map(([k, t]) => [k, t.name, t.kind, t.colors])];
  $("#themes").innerHTML = cards.map(([k, name, sub, colors]) => `<button class="theme ${k === settings.theme ? "active" : ""}" data-theme-pick="${esc(k)}">
    <div class="swatch">${swatch(colors)}</div>${esc(name)} <small>${esc(sub)}</small></button>`).join("");
  document.querySelectorAll("[data-theme-pick]").forEach((b) => b.onclick = () => saveSetting({theme: b.dataset.themePick}));
  $("#font-sizes").innerHTML = Object.keys(options.font_sizes).map((f) => `<button class="${f === settings.font_size ? "active" : ""}" data-size-pick="${esc(f)}">${esc(f[0].toUpperCase() + f.slice(1))}</button>`).join("");
  document.querySelectorAll("[data-size-pick]").forEach((b) => b.onclick = () => saveSetting({font_size: b.dataset.sizePick}));
  $("#model").innerHTML = Object.entries(options.models).map(([id, name]) => `<option value="${id}">${esc(name)}</option>`).join("");
  $("#effort").innerHTML = options.efforts.map((e) => `<option value="${esc(e)}">${esc(e)}</option>`).join("");
  $("#window").innerHTML = options.estimate_windows.map((w) => `<option value="${esc(w)}">last ${esc(w)} days</option>`).join("");
  $("#model").value = settings.model; $("#effort").value = settings.effort; $("#window").value = settings.estimate_window;
  $("#show-original").checked = settings.show_original; $("#data-file").innerHTML = `<bdi dir="ltr">${esc(options.data_file)}</bdi>`; $("#data-file").title = options.data_file;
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
    <button class="mv link" data-up="${esc(s.key)}" title="Move up">↑</button><button class="mv link" data-down="${esc(s.key)}" title="Move down">↓</button></div>`).join("");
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
      <button class="link" data-del-level="${esc(lk)}">Delete level</button></div>`;
    for (const [n, q] of Object.entries(qs)) {
      h += `<div class="ed-q" data-n="${esc(n)}"><div class="top"><span class="dot ${cls(q.grade)}"></span><span>${esc(n)}</span><span>${GRADE[q.grade]}${q.history.length ? ` · ${q.history.length} answer${q.history.length > 1 ? "s" : ""}` : ""}</span>
        <span class="sp"></span><select data-move="${esc(n)}">${levels.map((l) => `<option value="${l}" ${l === lk ? "selected" : ""}>${LEVEL[l]}</option>`).join("")}</select>
        <button class="link" data-del-q="${esc(n)}">Delete</button></div>
        <textarea rows="2" data-field="question">${esc(q.question)}</textarea>
        <input data-field="question_en" placeholder="English wording (filled by Claude when first asked)" value="${esc(q.question_en || "")}"></div>`;
    }
    h += `<div class="add-row"><input data-new-q="${esc(lk)}" placeholder="New ${LEVEL[lk]} question"><button class="ghost" data-add-q="${esc(lk)}">Add</button></div></div>`;
  }
  h += `<div class="add-row" style="margin-top:22px"><input id="ed-new-level" placeholder="New level (e.g. specialist)"><button class="ghost" id="ed-add-level">Add level</button></div>
    <p class="muted small">Grades and answers are not edited here: they only come from graded answers.</p>`;
  $("#ed-detail").innerHTML = h;
  $("#ed-name").onchange = async () => { await edOp({op: "rename_subject", key: edSubject, name: $("#ed-name").value}); renderEditor(); };
  $("#ed-del-subject").onclick = async () => { if (!confirm(`Delete the subject "${s.name}"?`)) return; await edOp({op: "delete_subject", key: edSubject}); edSubject = null; renderEditor(); };
  document.querySelectorAll("[data-del-level]").forEach((b) => b.onclick = async () => { if (!confirm(`Delete the level ${LEVEL[b.dataset.delLevel]}?`)) return; await edOp({op: "delete_level", subject: edSubject, level: b.dataset.delLevel}); renderEditorSubject(); });
  document.querySelectorAll(".ed-q [data-field]").forEach((f) => f.onchange = () => edOp({op: "update_question", number: f.closest(".ed-q").dataset.n, subject: edSubject, [f.dataset.field]: f.value}));
  document.querySelectorAll("[data-move]").forEach((sel) => sel.onchange = async () => { await edOp({op: "move_question", number: sel.dataset.move, subject: edSubject, level: sel.value}); renderEditorSubject(); });
  document.querySelectorAll("[data-del-q]").forEach((b) => b.onclick = async () => { if (!confirm(`Delete ${b.dataset.delQ}?`)) return; await edOp({op: "delete_question", number: b.dataset.delQ, subject: edSubject}); renderEditorSubject(); });
  document.querySelectorAll("[data-add-q]").forEach((b) => b.onclick = async () => { const inp = document.querySelector(`[data-new-q="${CSS.escape(b.dataset.addQ)}"]`);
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

// Journal: every answer (imported and in the app), dated log entries, study documents
let jr = {tab: "answers", data: null, grade: "all", section: "all", level: "all", doc: 0};
document.querySelectorAll("#jr-tabs button").forEach((b) => b.onclick = () => { jr.tab = b.dataset.tab; renderJournal(); });
$("#jr-search").oninput = () => renderJournal();
const hit = (q, ...fields) => !q || fields.some((f) => String(f || "").toLowerCase().includes(q));
async function renderJournal(reload = false) {
  if (reload || !jr.data) jr.data = await api("/api/registry");
  document.querySelectorAll("#jr-tabs button").forEach((b) => b.classList.toggle("active", b.dataset.tab === jr.tab));
  const q = $("#jr-search").value.trim().toLowerCase(), d = jr.data;
  $("#jr-search").hidden = jr.tab === "docs";
  if (jr.tab === "answers") {
    const counts = {}; d.answers.forEach((a) => counts[a.grade] = (counts[a.grade] || 0) + 1);
    const sections = [...new Set(d.answers.map((a) => a.section))];
    $("#jr-filters").innerHTML = `<button data-g="all" class="${jr.grade === "all" ? "active" : ""}">All <span class="muted">${d.answers.length}</span></button>`
      + Object.keys(GRADE).filter((g) => counts[g]).map((g) => `<button data-g="${esc(g)}" class="${jr.grade === g ? "active" : ""}"><span class="dot ${cls(g)}"></span>${GRADE[g]} <span class="muted">${counts[g]}</span></button>`).join("")
      + `<select id="jr-section"><option value="all">All subjects and sections</option>${sections.map((x) => `<option ${x === jr.section ? "selected" : ""}>${esc(x)}</option>`).join("")}</select>`
      + `<select id="jr-level"><option value="all">All levels</option>${["junior", "mid_senior", "senior", "specialist"].map((l) => `<option value="${l}" ${l === jr.level ? "selected" : ""}>${LEVEL[l]}</option>`).join("")}</select>`;
    document.querySelectorAll("#jr-filters [data-g]").forEach((b) => b.onclick = () => { jr.grade = b.dataset.g; renderJournal(); });
    $("#jr-section").onchange = () => { jr.section = $("#jr-section").value; renderJournal(); };
    $("#jr-level").onchange = () => { jr.level = $("#jr-level").value; renderJournal(); };
    const list = d.answers.filter((a) => (jr.grade === "all" || a.grade === jr.grade) && (jr.section === "all" || a.section === jr.section) && (jr.level === "all" || a.level === jr.level)
      && hit(q, a.question, a.answer, a.note, a.id, a.section));
    $("#jr-count").textContent = `${list.length} answers`;
    $("#jr-body").innerHTML = list.map((a) => `<div class="entry"><div class="eh"><span class="dot ${cls(a.grade)}"></span><b>${GRADE[a.grade]}</b>
      <span>${esc(a.id)}</span><span>${esc(a.date || "undated")}</span><span>${esc(a.section)}</span>${a.level ? `<span>${LEVEL[a.level]}</span>` : ""}${a.source === "app" ? '<span class="chip">in the app</span>' : ""}</div>
      <div class="q">${esc(a.question)}</div>${a.answer ? `<div class="a">“${esc(a.answer)}”</div>` : ""}
      ${a.note ? `<div class="n md">${md(a.note)}</div>` : ""}</div>`).join("") || '<p class="muted">Nothing found.</p>';
  } else if (jr.tab === "log") {
    $("#jr-filters").innerHTML = "";
    const list = d.journal.filter((e) => hit(q, e.text, e.section, e.date));
    $("#jr-count").textContent = `${list.length} entries`;
    $("#jr-body").innerHTML = list.map((e) => `<div class="entry"><div class="eh"><b>${e.date}</b><span>${e.kind === "revisado" ? "plan change" : "note"}</span><span>${esc(e.section)}</span></div>
      <div class="a">${esc(e.text)}</div></div>`).join("") || '<p class="muted">Nothing found.</p>';
  } else {
    $("#jr-count").textContent = "";
    $("#jr-filters").innerHTML = `<div class="doc-list chips">${d.documents.map((x) => `<button data-doc="${x.index}" class="${x.index === jr.doc ? "active" : ""}">${esc(x.title)}</button>`).join("")}</div>`;
    document.querySelectorAll("[data-doc]").forEach((b) => b.onclick = () => { jr.doc = Number(b.dataset.doc); renderJournal(); });
    if (!d.documents.length) { $("#jr-body").innerHTML = '<p class="muted">No documents yet.</p>'; return; }
    const doc = await api(`/api/document/${jr.doc}`);
    $("#jr-body").innerHTML = `<div class="card md">${md(doc.markdown)}</div>`;
  }
}

loadSettings().then(() => { loadClaude(); loadNext(); });