/* AI Resume Screener - frontend. No API keys here: all Claude calls happen on the server. */
"use strict";

const state = { jobs: [], jobId: null, status: null, page: "dashboard" };
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

/* Escape everything that came from resumes / Claude before putting it in HTML. */
function esc(v) {
  return String(v ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
}

async function api(path, opts = {}) {
  const init = { method: opts.method || "GET", headers: {} };
  if (opts.json !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(opts.json); }
  if (opts.form) init.body = opts.form;
  const res = await fetch(path, init);
  let data = null;
  try { data = await res.json(); } catch { /* non-JSON */ }
  if (!res.ok) throw new Error((data && data.error) || `Request failed (${res.status})`);
  return data;
}

let toastTimer;
function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (isErr ? " err" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => t.classList.add("hidden"), 5000);
}

const scoreClass = n => (n == null ? "na" : n >= 70 ? "hi" : n >= 45 ? "mid" : "lo");
const fmtScore = n => (n == null ? "—" : Math.round(n));
const chips = (arr, cls = "") => (arr && arr.length ? arr.map(s => `<span class="chip ${cls}">${esc(s)}</span>`).join("") : '<span class="muted">none</span>');
const list = arr => (arr && arr.length ? `<ul>${arr.map(x => `<li>${esc(x)}</li>`).join("")}</ul>` : '<span class="muted">Not found / not stated</span>');

/* ------------------------------------------------------------- navigation */
const TITLES = { dashboard: "Dashboard", jobs: "Job Descriptions", upload: "Upload Resumes", ranking: "Candidate Ranking" };
function show(page) {
  state.page = page;
  $$(".page").forEach(p => p.classList.toggle("active", p.id === "page-" + page));
  $$(".nav-item").forEach(b => b.classList.toggle("active", b.dataset.page === page));
  $("#pageTitle").textContent = TITLES[page];
  $("#sidebar").classList.remove("open");
  ({ dashboard: loadDashboard, jobs: loadJobs, upload: loadCandidates, ranking: loadRanking })[page]();
}

/* ------------------------------------------------------------------ status */
async function loadStatus() {
  try {
    const s = await api("/api/status");
    state.status = s;
    const pill = $("#claudeStatus");
    pill.textContent = s.claude_ready ? `Claude ready · ${s.model}` : "Claude NOT configured";
    pill.className = "status-pill " + (s.claude_ready ? "ok" : "off");
    pill.title = s.claude_reason;
    $("#engineInfo").textContent = `PDF engine: ${s.pdf_engine}`;
    $("#disclaimer").textContent = "⚠ " + s.disclaimer;
    $("#uploadLimits").textContent = `or click to browse · PDF/DOCX · max ${s.max_file_mb} MB each · up to ${s.max_files} files`;
  } catch (e) { toast(e.message, true); }
}

/* -------------------------------------------------------------------- jobs */
async function refreshJobs() {
  state.jobs = await api("/api/jobs");
  const saved = Number(localStorage.getItem("activeJob"));
  if (!state.jobs.some(j => j.id === state.jobId)) {
    state.jobId = state.jobs.some(j => j.id === saved) ? saved : (state.jobs[0] ? state.jobs[0].id : null);
  }
  const sel = $("#jobSelect");
  sel.innerHTML = state.jobs.length
    ? state.jobs.map(j => `<option value="${j.id}" ${j.id === state.jobId ? "selected" : ""}>${esc(j.title)}</option>`).join("")
    : '<option value="">No jobs yet</option>';
}

async function loadJobs() {
  await refreshJobs();
  const box = $("#jobList");
  if (!state.jobs.length) { box.innerHTML = '<div class="empty">No job descriptions yet. Create one on the left.</div>'; return; }
  box.innerHTML = state.jobs.map(j => {
    const a = j.analysis || {};
    const local = a.local || {};
    const c = a.claude;
    return `<div class="job-item ${j.id === state.jobId ? "active" : ""}">
      <h4>${esc(j.title)} <small>#${j.id}</small></h4>
      <div class="muted">${esc(j.description.slice(0, 160))}${j.description.length > 160 ? "…" : ""}</div>
      <div style="margin-top:8px"><small>Skills detected by keyword matching:</small><br>${chips(local.skills)}</div>
      ${c ? `<div class="notice"><strong>Claude analysis</strong> <small>(${esc(a.claude_model || "")})</small><br>${esc(c.summary)}
        <div class="section"><h5>Required skills</h5>${chips(c.required_skills)}</div>
        <div class="section"><h5>Preferred skills</h5>${chips(c.preferred_skills)}</div>
        <div class="section"><h5>Qualifications</h5>${list(c.qualifications)}</div>
        <div class="section"><h5>Experience</h5>${c.min_years_experience == null ? "Not stated" : esc(c.min_years_experience) + "+ years"}</div></div>` : ""}
      <div class="row" style="margin-top:10px">
        <button class="btn sm primary" data-act="use" data-id="${j.id}">Use this job</button>
        <button class="btn sm" data-act="analyze" data-id="${j.id}">Analyze with Claude</button>
        <button class="btn sm bad" data-act="del" data-id="${j.id}">Delete</button>
      </div></div>`;
  }).join("");
}

$("#jobList").addEventListener("click", async e => {
  const b = e.target.closest("button[data-act]");
  if (!b) return;
  const id = Number(b.dataset.id);
  try {
    if (b.dataset.act === "use") { setJob(id); await loadJobs(); toast("Active job changed."); }
    if (b.dataset.act === "analyze") {
      b.disabled = true; b.textContent = "Analyzing…";
      await api(`/api/jobs/${id}/analyze`, { method: "POST" });
      toast("Claude analysis saved."); await loadJobs();
    }
    if (b.dataset.act === "del") {
      if (!confirm("Delete this job and all its screening results?")) return;
      await api(`/api/jobs/${id}`, { method: "DELETE" });
      await loadJobs();
    }
  } catch (err) { toast(err.message, true); await loadJobs(); }
});

$("#jobForm").addEventListener("submit", async e => {
  e.preventDefault();
  try {
    const j = await api("/api/jobs", { method: "POST", json: { title: $("#jobTitle").value, description: $("#jobDesc").value } });
    $("#jobTitle").value = ""; $("#jobDesc").value = "";
    setJob(j.id); await loadJobs();
    toast("Job saved and set as active.");
  } catch (err) { toast(err.message, true); }
});

function setJob(id) { state.jobId = id; localStorage.setItem("activeJob", id); $("#jobSelect").value = id; }
$("#jobSelect").addEventListener("change", e => { setJob(Number(e.target.value) || null); show(state.page); });

/* ------------------------------------------------------------------ upload */
const dz = $("#dropzone"), fi = $("#fileInput");
dz.addEventListener("click", () => fi.click());
fi.addEventListener("change", () => uploadFiles(fi.files));
["dragenter", "dragover"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.add("over"); }));
["dragleave", "drop"].forEach(ev => dz.addEventListener(ev, e => { e.preventDefault(); dz.classList.remove("over"); }));
dz.addEventListener("drop", e => uploadFiles(e.dataTransfer.files));

async function uploadFiles(files) {
  if (!files || !files.length) return;
  const max = state.status ? state.status.max_files : 10;
  const all = Array.from(files);
  const out = $("#uploadResults");
  out.innerHTML = "";
  for (let i = 0; i < all.length; i += max) {
    const form = new FormData();
    all.slice(i, i + max).forEach(f => form.append("files", f));
    try {
      const r = await api("/api/candidates/upload", { method: "POST", form });
      out.insertAdjacentHTML("beforeend", r.results.map(x => {
        const ok = x.status === "ok";
        const msg = ok ? `Imported — ${esc(x.name || "name not detected")}, ${x.skills_found} skills detected` : esc(x.message);
        return `<div class="result-line ${ok ? "ok" : "err"}"><strong>${esc(x.filename)}</strong>: ${msg}</div>`;
      }).join(""));
    } catch (err) { out.insertAdjacentHTML("beforeend", `<div class="result-line err">${esc(err.message)}</div>`); }
  }
  fi.value = "";
  loadCandidates();
}

async function loadCandidates() {
  await refreshJobs();
  const cands = await api("/api/candidates");
  $("#candCount").textContent = `(${cands.length})`;
  const box = $("#candList");
  if (!cands.length) { box.innerHTML = '<div class="empty">No resumes uploaded yet.</div>'; return; }
  box.innerHTML = `<div class="table-wrap"><table><thead><tr><th>Name</th><th>Email</th><th>Phone</th><th>Skills</th><th>File</th><th></th></tr></thead><tbody>` +
    cands.map(c => `<tr><td>${esc(c.name || "— not detected —")}</td><td>${esc(c.email || "—")}</td><td>${esc(c.phone || "—")}</td>
      <td>${esc(c.skills.length)}</td><td class="muted">${esc(c.filename)}</td>
      <td><button class="btn sm" data-view="${c.id}">View</button> <button class="btn sm bad" data-del="${c.id}">Delete</button></td></tr>`).join("") +
    "</tbody></table></div>";
}
$("#candList").addEventListener("click", async e => {
  const v = e.target.closest("[data-view]"), d = e.target.closest("[data-del]");
  if (v) openCandidate(Number(v.dataset.view));
  if (d && confirm("Permanently delete this candidate and their data?")) {
    try { await api(`/api/candidates/${d.dataset.del}`, { method: "DELETE" }); loadCandidates(); } catch (err) { toast(err.message, true); }
  }
});

/* ----------------------------------------------------------------- ranking */
function rankQuery() {
  const p = new URLSearchParams({ job_id: state.jobId, basis: $("#fBasis").value });
  if ($("#fQ").value.trim()) p.set("q", $("#fQ").value.trim());
  if ($("#fSkill").value.trim()) p.set("skill", $("#fSkill").value.trim());
  if ($("#fMin").value !== "") p.set("min_score", $("#fMin").value);
  if ($("#fDecision").value) p.set("decision", $("#fDecision").value);
  return p;
}

async function loadRanking() {
  await refreshJobs();
  const box = $("#rankTable");
  if (!state.jobId) { box.innerHTML = '<div class="empty">Create or select a job description first.</div>'; return; }
  $("#exportBtn").href = `/api/export.csv?job_id=${state.jobId}`;
  try {
    const r = await api("/api/ranking?" + rankQuery());
    if (!r.candidates.length) { box.innerHTML = '<div class="empty">No screened candidates match. Click “Run screening for active job”.</div>'; return; }
    box.innerHTML = `<div class="table-wrap"><table><thead><tr><th>#</th><th>Candidate</th><th>Claude score</th><th>ML score</th><th>Matched skills</th><th>Decision</th><th></th></tr></thead><tbody>` +
      r.candidates.map(c => {
        const cl = c.claude_score;
        const note = c.claude_status === "unavailable" ? "Claude not configured" : c.claude_status === "error" ? "Claude error" : c.claude_status === "not_run" ? "not run" : "";
        return `<tr><td><strong>${c.rank}</strong></td>
          <td>${esc(c.name || c.filename)}<br><small>${esc(c.email)}</small></td>
          <td><span class="score ${scoreClass(cl)}">${fmtScore(cl)}</span>${cl == null ? `<br><span class="tag-ml">${esc(note)}</span>` : ""}</td>
          <td><span class="score ${scoreClass(c.ml_score)}">${fmtScore(c.ml_score)}</span><br><span class="tag-ml">TF-IDF ${Math.round((c.tfidf_cosine || 0) * 100)}%</span></td>
          <td>${esc(c.matched_skills.length)} matched</td>
          <td><span class="badge ${esc(c.decision)}">${esc(c.decision)}</span></td>
          <td><button class="btn sm" data-view="${c.candidate_id}">Details</button></td></tr>`;
      }).join("") + "</tbody></table></div>";
  } catch (err) { box.innerHTML = `<div class="empty">${esc(err.message)}</div>`; }
}
["fQ", "fSkill", "fMin"].forEach(id => $("#" + id).addEventListener("input", debounce(loadRanking, 300)));
["fDecision", "fBasis"].forEach(id => $("#" + id).addEventListener("change", loadRanking));
$("#rankTable").addEventListener("click", e => { const v = e.target.closest("[data-view]"); if (v) openCandidate(Number(v.dataset.view)); });

function debounce(fn, ms) { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; }

async function runScreening(force) {
  if (!state.jobId) { toast("Create or select a job first.", true); return; }
  const cands = await api("/api/candidates");
  if (!cands.length) { toast("Upload resumes first.", true); return; }
  const useClaude = $("#useClaude").checked;
  const btns = [$("#screenBtn"), $("#rescreenBtn")];
  btns.forEach(b => (b.disabled = true));
  const bar = $("#progressBar"); $("#progress").classList.remove("hidden"); bar.style.width = "0";
  const msg = $("#screenMsg");
  let done = 0, aborted = null, notReady = null;
  try {
    for (const c of cands) {
      msg.textContent = `Screening ${done + 1} of ${cands.length}…`;
      const r = await api("/api/screen", { method: "POST", json: { job_id: state.jobId, candidate_ids: [c.id], use_claude: useClaude, force_claude: force } });
      done++; bar.style.width = (done / cands.length * 100) + "%";
      if (!r.claude_ready && useClaude) notReady = r.claude_reason;
      if (r.claude_aborted) aborted = r.claude_abort_reason;
      if (aborted) { // stop calling Claude; finish ML-only for the rest so nothing is skipped
        for (const rest of cands.slice(done)) {
          await api("/api/screen", { method: "POST", json: { job_id: state.jobId, candidate_ids: [rest.id], use_claude: false } });
          done++; bar.style.width = (done / cands.length * 100) + "%";
        }
        break;
      }
    }
    msg.textContent = `Done: ${done} candidate(s) processed.`;
    if (notReady) toast("Claude is not configured, so only ML scores were produced. " + notReady, true);
    else if (aborted) toast("Claude stopped: " + aborted + " Remaining candidates got ML scores only.", true);
    else toast("Screening complete. Review every candidate before deciding.");
  } catch (err) { msg.textContent = ""; toast(err.message, true); }
  btns.forEach(b => (b.disabled = false));
  setTimeout(() => $("#progress").classList.add("hidden"), 1200);
  loadRanking();
}
$("#screenBtn").addEventListener("click", () => runScreening(false));
$("#rescreenBtn").addEventListener("click", () => runScreening(true));

/* --------------------------------------------------------------- dashboard */
async function loadDashboard() {
  await refreshJobs();
  const d = await api("/api/dashboard" + (state.jobId ? `?job_id=${state.jobId}` : ""));
  const kpi = (v, l) => `<div class="kpi"><div class="v">${esc(v)}</div><div class="l">${esc(l)}</div></div>`;
  $("#kpis").innerHTML = kpi(d.total_resumes, "Resumes uploaded") + kpi(d.screened, "Screened for active job") +
    kpi(d.avg_claude ?? "—", "Avg Claude score") + kpi(d.avg_ml ?? "—", "Avg ML score") +
    kpi(d.shortlisted, "Shortlisted by humans") + kpi(d.claude_errors, "Without Claude result");
  const max = Math.max(1, ...d.distribution.map(b => b.count));
  $("#distChart").innerHTML = d.distribution.length
    ? `<div class="bars">${d.distribution.map(b => `<div class="bar-row"><span>${esc(b.bucket)}</span><div class="bar-track"><div class="bar-fill" style="width:${b.count / max * 100}%"></div></div><strong>${b.count}</strong></div>`).join("")}</div>`
    : '<div class="empty">Select a job and run screening.</div>';
  const total = d.shortlisted + d.rejected + d.pending;
  const parts = [["Shortlisted", d.shortlisted, "#1f9d63"], ["Pending review", d.pending, "#9aa6c6"], ["Rejected", d.rejected, "#d6454a"]];
  if (!total) { $("#decisionChart").innerHTML = '<div class="empty">No screened candidates yet.</div>'; }
  else {
    let off = 0; const R = 15.9155;
    const arcs = parts.map(([, n, col]) => { const pct = n / total * 100; const s = `<circle r="${R}" cx="21" cy="21" fill="none" stroke="${col}" stroke-width="6" stroke-dasharray="${pct} ${100 - pct}" stroke-dashoffset="${-off}" transform="rotate(-90 21 21)"/>`; off += pct; return s; }).join("");
    $("#decisionChart").innerHTML = `<div class="donut-wrap"><svg width="150" height="150" viewBox="0 0 42 42">${arcs}<text x="21" y="23" text-anchor="middle" font-size="7" font-weight="700" fill="#1b2438">${total}</text></svg>
      <div class="legend">${parts.map(([l, n, c]) => `<div><span class="dot" style="background:${c}"></span>${esc(l)}: <strong>${n}</strong></div>`).join("")}</div></div>`;
  }
  $("#topTable").innerHTML = d.top.length
    ? `<div class="table-wrap"><table><thead><tr><th>#</th><th>Candidate</th><th>Claude</th><th>ML</th><th>Decision</th><th></th></tr></thead><tbody>${d.top.map(c =>
      `<tr><td>${c.rank}</td><td>${esc(c.name || "(name not detected)")}</td><td>${fmtScore(c.claude_score)}</td><td>${fmtScore(c.ml_score)}</td><td><span class="badge ${esc(c.decision)}">${esc(c.decision)}</span></td><td><button class="btn sm" data-view="${c.candidate_id}">Details</button></td></tr>`).join("")}</tbody></table></div>`
    : '<div class="empty">Nothing to show yet.</div>';
}
$("#topTable").addEventListener("click", e => { const v = e.target.closest("[data-view]"); if (v) openCandidate(Number(v.dataset.view)); });

/* -------------------------------------------------------- candidate detail */
async function openCandidate(id) {
  const body = $("#modalBody");
  body.innerHTML = '<div class="empty">Loading…</div>';
  $("#modal").classList.remove("hidden");
  try {
    const { candidate: c, result: r } = await api(`/api/candidates/${id}` + (state.jobId ? `?job_id=${state.jobId}` : ""));
    let html = `<h2 style="margin:0">${esc(c.name || "Name not detected")}</h2>
      <div class="muted">${esc(c.email || "no email")} · ${esc(c.phone || "no phone")} · ${esc(c.filename)}</div>
      <small>Profile source: ${esc(c.profile_source)} (rule-based extraction, verify against the resume)</small>`;
    if (!r) {
      html += '<div class="notice warn">This candidate has not been screened for the active job yet. Use “Run screening” on the ranking page.</div>';
    } else {
      const cl = r.claude, ml = r.ml, a = cl.analysis;
      html += `<div class="score-cards">
        <div class="score-card"><h4>Claude AI analysis <small>(advisory)</small></h4>
          <div class="big score ${scoreClass(cl.score)}">${fmtScore(cl.score)}${cl.score != null ? '<small> /100</small>' : ""}</div>
          ${a ? `<span class="badge pending">${esc(a.recommendation.replace("_", " "))}</span> <small>${esc(cl.model || "")}</small>` : ""}
          ${!a ? `<div class="notice ${cl.status === "error" ? "err" : "warn"}">${esc(cl.status === "not_run" ? "Claude analysis was not run." : cl.error || "No Claude result.")}</div>` : ""}</div>
        <div class="score-card"><h4>TF-IDF / ML matching</h4>
          <div class="big score ${scoreClass(ml.score)}">${fmtScore(ml.score)}<small> /100</small></div>
          <small>Cosine similarity ${(ml.tfidf_cosine * 100).toFixed(1)}% · skill coverage ${ml.skill_coverage == null ? "n/a" : Math.round(ml.skill_coverage * 100) + "%"}</small></div></div>`;
      if (a) {
        html += `<div class="section"><h5>Claude summary</h5><p>${esc(a.summary)}</p></div>
          <div class="section"><h5>Score rationale</h5><p>${esc(a.score_rationale)}</p></div>
          <div class="grid-2"><div class="section"><h5>Strengths</h5>${list(a.strengths)}</div><div class="section"><h5>Concerns to verify</h5>${list(a.concerns)}</div></div>
          <div class="section"><h5>Matched skills (Claude)</h5>${chips(a.matched_skills, "good")}</div>
          <div class="section"><h5>Missing skills (Claude)</h5>${chips(a.missing_skills, "bad")}</div>
          <div class="section"><h5>Experience</h5><p>${esc(a.experience_assessment)}</p><h5>Education</h5><p>${esc(a.education_assessment)}</p></div>`;
      }
      html += `<div class="section"><h5>ML explanation</h5><p>${esc(ml.explanation)}</p>
        <div><small>Found in resume:</small> ${chips(ml.matched_skills, "good")}</div>
        <div><small>Not found in resume:</small> ${chips(ml.missing_skills, "bad")}</div></div>
        <div class="notice">Claude and the ML score measure different things and can disagree. Neither is a hiring decision.</div>
        <div class="decision-box"><h5>Human decision</h5>
          <label>Reviewer note<textarea id="decNote" rows="2" maxlength="1000">${esc(r.decision_note || "")}</textarea></label>
          <div class="row"><span>Current: <span class="badge ${esc(r.decision)}">${esc(r.decision)}</span></span>
            <button class="btn good sm" data-dec="shortlisted">Shortlist</button>
            <button class="btn bad sm" data-dec="rejected">Reject</button>
            <button class="btn sm" data-dec="pending">Reset</button></div></div>`;
    }
    html += `<div class="grid-2" style="margin-top:14px">
        <div class="section"><h5>Education</h5>${list(c.education)}</div><div class="section"><h5>Certifications</h5>${list(c.certifications)}</div></div>
      <div class="section"><h5>Skills detected</h5>${chips(c.skills)}</div>
      <div class="grid-2"><div class="section"><h5>Experience</h5>${list(c.experience)}</div><div class="section"><h5>Projects</h5>${list(c.projects)}</div></div>
      <details class="section"><summary>Extracted resume text</summary><pre class="resume">${esc(c.resume_text)}</pre></details>`;
    body.innerHTML = html;
    body.onclick = async e => {
      const b = e.target.closest("[data-dec]");
      if (!b || !r) return;
      try {
        await api(`/api/results/${r.id}/decision`, { method: "PATCH", json: { decision: b.dataset.dec, note: $("#decNote").value } });
        toast("Decision saved."); openCandidate(id); if (state.page === "ranking") loadRanking(); if (state.page === "dashboard") loadDashboard();
      } catch (err) { toast(err.message, true); }
    };
  } catch (err) { body.innerHTML = `<div class="notice err">${esc(err.message)}</div>`; }
}
const closeModal = () => $("#modal").classList.add("hidden");
$("#modalClose").addEventListener("click", closeModal);
$("#modal").addEventListener("click", e => { if (e.target.id === "modal") closeModal(); });
document.addEventListener("keydown", e => { if (e.key === "Escape") closeModal(); });

/* -------------------------------------------------------------------- init */
$$(".nav-item").forEach(b => b.addEventListener("click", () => show(b.dataset.page)));
$("#menuBtn").addEventListener("click", () => $("#sidebar").classList.toggle("open"));
(async () => { await loadStatus(); await refreshJobs(); show("dashboard"); })();
