const isAdmin = document.body.dataset.role === "admin";
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const query = (o) => new URLSearchParams(o).toString();
const niceDate = (d) => new Date(d + "T00:00:00").toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
const initials = (name) => name.trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
const hue = (name) => [...name].reduce((t, c) => (t * 31 + c.charCodeAt(0)) % 360, 0);
const avatar = (name) => `<span class="avatar" style="--hue:${hue(name)}" aria-hidden="true">${esc(initials(name))}</span>`;
const list = (items, render, empty) => (items.length ? items.map((x, i) => render(x, i, Math.min(i, 14))).join("") : `<div class="empty">${empty}</div>`);

let today = "";
let rows = [];          // register rows on screen
let loadedKey = null;   // class/date/lecture those rows belong to
let loadSeq = 0;
let dirty = false;      // marks changed but not saved
let sessions = [];
let students = [];
let editingId = null;
let leavingId = null;

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 3000);
}

function celebrate() {
  const el = $("success");
  el.classList.remove("go");
  void el.offsetWidth;  // restart the animation
  el.classList.add("go");
}

async function api(url, body, method) {
  const options = body || method
    ? { method: method || "POST", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) }
    : undefined;
  let res, data;
  try {
    res = await fetch(url, options);
    if (res.status === 401) location.href = "/login";
    data = await res.json();
  } catch (e) {
    toast("Could not reach the server. Please try again.");
    throw e;
  }
  if (!res.ok) {
    toast(data.error || "Something went wrong. Please try again.");
    throw new Error(data.error);
  }
  return data;
}

function ask(title, text, action = "Delete") {
  const d = $("confirmDialog");
  $("confirmTitle").textContent = title;
  $("confirmText").textContent = text;
  $("confirmYes").textContent = action;
  d.returnValue = "no";
  d.showModal();
  return new Promise((done) => d.addEventListener("close", () => done(d.returnValue === "yes"), { once: true }));
}

function fill(select, items, allLabel) {
  select.innerHTML = (allLabel ? `<option value="All">${allLabel}</option>` : "") + items.map((v) => `<option>${esc(v)}</option>`).join("");
}

// Select a value even if it has since been removed from the list.
function choose(select, value) {
  if (![...select.options].some((o) => o.value === value)) select.add(new Option(value, value));
  select.value = value;
}

/* ---------- standards and subjects ---------- */
function refill(select, items, allLabel) {
  const chosen = select.value;
  fill(select, items, allLabel);
  if ([...select.options].some((o) => o.value === chosen)) select.value = chosen;
}

function applyLists(cfg) {
  refill($("attStandard"), cfg.standards);
  refill($("attLecture"), cfg.subjects);
  if (!isAdmin) return;
  refill($("stuStandard"), cfg.standards);
  refill($("stuFilter"), cfg.report_standards, "All standards");
  refill($("repStandard"), cfg.report_standards, "All courses");
  refill($("repLecture"), cfg.lectures, "All subjects");
  [["standard", cfg.standards], ["subject", cfg.subjects]].forEach(([kind, names]) => {
    $(`${kind}Chips`).innerHTML = names.map((n) => (kind === "subject" && n === "General"
      ? `<li class="fixed">${esc(n)}</li>`
      : `<li>${esc(n)}<button type="button" data-name="${esc(n)}" aria-label="Remove ${esc(n)}">&times;</button></li>`)).join("");
  });
}

const refreshLists = async () => applyLists(await api("/api/config"));

async function addOption(event) {
  event.preventDefault();
  const form = event.target;
  await api(`/api/options/${form.dataset.kind}`, { name: form.elements.name.value });
  form.reset();
  toast("Added");
  await refreshLists();
}

async function removeOption(event) {
  const { name } = event.target.dataset;
  if (!name) return;
  const kind = event.currentTarget.dataset.kind;
  if (!(await ask(`Remove ${name}?`, `It will no longer be offered as a ${kind}. Past attendance and reports are kept.`, "Remove"))) return;
  await api(`/api/options/${kind}`, { name }, "DELETE");
  toast("Removed");
  await refreshLists();
}

function countUp(el, to) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !to) return (el.textContent = to);
  const start = performance.now();
  const step = (now) => {
    const t = Math.min((now - start) / 700, 1);
    el.textContent = Math.round(to * (1 - (1 - t) ** 3));
    if (t < 1) requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}

/* ---------- attendance register ---------- */
const lectureName = () => $("attLecture").value || "General";
const currentKey = () => JSON.stringify([$("attStandard").value, $("attBatch").value, $("attDate").value, lectureName()]);

async function loadRegister() {
  const key = currentKey();
  const seq = ++loadSeq;
  loadedKey = null;
  $("saveBar").hidden = $("bulk").hidden = true;
  const data = await api(`/api/attendance?${query({ standard: $("attStandard").value, batch: $("attBatch").value, date: $("attDate").value, lecture: lectureName() })}`);
  if (seq !== loadSeq) return;   // a newer load has started
  rows = data;
  loadedKey = key;
  dirty = false;
  if (!rows.length) {
    $("register").innerHTML = `<li class="empty">There are no students in this class yet. ${isAdmin ? "Add them in the Students tab." : "Ask the Admin to add them."}</li>`;
    return;
  }
  $("register").innerHTML = rows.map((s, i) => `
    <li class="row" style="--i:${Math.min(i, 14)}" data-status="${s.status}">
      ${avatar(s.name)}
      <span class="who"><b>${esc(s.name)}</b><small>Roll ${esc(s.roll_no)}, ${esc(s.batch)}</small></span>
      <span class="marks">${["Present", "Absent", "Leave"].map((st) =>
        `<button type="button" class="mark ${st}" data-i="${i}" data-status="${st}" aria-pressed="${s.status === st}" aria-label="${st}: ${esc(s.name)}">${st[0]}</button>`).join("")}</span>
    </li>`).join("");
  const saved = rows.some((s) => s.is_saved);
  $("sheetState").textContent = saved ? "Already saved. Change any mark and save to correct it." : "Not saved yet";
  $("saveBtn").textContent = saved ? "Save correction" : "Save attendance";
  $("saveBar").hidden = $("bulk").hidden = false;
  updateMeter();
}

function setStatus(i, status) {
  rows[i].status = status;
  dirty = true;
  document.querySelectorAll(`.mark[data-i="${i}"]`).forEach((b) => b.setAttribute("aria-pressed", b.dataset.status === status));
  document.querySelectorAll(".row")[i].dataset.status = status;
}

function updateMeter() {
  const n = (s) => rows.filter((r) => r.status === s).length;
  const [p, a, l] = [n("Present"), n("Absent"), n("Leave")];
  $("counts").textContent = `Present ${p}, Absent ${a}, Leave ${l}`;
  [["p", p], ["a", a], ["l", l]].forEach(([c, v]) => (document.querySelector(`.meter .${c}`).style.width = `${(v / rows.length) * 100}%`));
}

async function saveRegister() {
  if (loadedKey !== currentKey()) {
    toast("Lecture details changed. Check the marks, then save.");
    return loadRegister();
  }
  $("saveBtn").disabled = true;
  try {
    await api("/api/attendance", { date: $("attDate").value, lecture: lectureName(), records: rows.map((r) => ({ student_id: r.student_id, status: r.status })) });
    celebrate();
    toast("Attendance saved");
    await Promise.all([loadRegister(), loadSessions()]);
  } finally {
    $("saveBtn").disabled = false;
  }
}

const tags = (r) => `<span class="tags"><span class="tag Present">P ${r.present}</span><span class="tag Absent">A ${r.absent}</span><span class="tag Leave">L ${r.on_leave}</span></span>`;
const savedBy = (r) => `Saved by ${r.marked_by === "assistant" ? "Assistant" : "Admin"}, ${esc(r.marked_at.slice(11))}`;

async function loadSessions() {
  sessions = await api("/api/sessions");
  $("sessions").innerHTML = list(sessions, (r, i, d) => `
    <div class="item" style="--i:${d}"><div class="main"><div><b>${esc(r.standard)}, ${esc(r.lecture)}</b><small>${niceDate(r.date)}, ${esc(r.batch)}. ${savedBy(r)}</small></div></div>
    ${tags(r)}<div class="actions"><button class="btn small" data-fix="${i}">Correct</button><button class="btn small danger" data-remove="${i}">Delete</button></div></div>`,
    "Nothing has been saved yet.");
}

async function sessionAction(event) {
  const { fix, remove } = event.target.dataset;
  const s = sessions[fix ?? remove];
  if (!s) return;
  if (fix !== undefined) {
    choose($("attStandard"), s.standard);
    $("attBatch").value = s.batch;
    $("attDate").value = s.date;
    choose($("attLecture"), s.lecture);
    await loadRegister();
    $("tab-attendance").scrollIntoView({ behavior: "smooth" });
    toast("Change the wrong marks, then tap Save correction");
  } else if (await ask("Delete this attendance?", `${s.standard}, ${s.lecture}, ${niceDate(s.date)}, ${s.batch} batch. Use this only if it was saved for the wrong class, date or lecture.`)) {
    await api("/api/sessions", { date: s.date, lecture: s.lecture, standard: s.standard, batch: s.batch }, "DELETE");
    toast("Saved attendance removed");
    await Promise.all([loadRegister(), loadSessions()]);
  }
}

/* ---------- admin: overview ---------- */
async function loadOverview() {
  const d = await api(`/api/overview?${query({ date: $("ovDate").value })}`);
  const sum = (k) => d.lectures.reduce((t, r) => t + Number(r[k]), 0);
  const total = d.classes.reduce((t, r) => t + Number(r.students), 0);
  const [p, a, l] = [sum("present"), sum("absent"), sum("on_leave")];
  const percent = p + a + l ? Math.round((100 * p) / (p + a + l)) : 0;
  $("ovCaption").textContent = d.lectures.length ? `${d.lectures.length} attendance sheet(s) saved on ${niceDate(d.date)}` : `No attendance saved on ${niceDate(d.date)} yet`;
  $("donut").querySelector(".arc").style.strokeDashoffset = 314.16 * (1 - percent / 100);
  $("donut").querySelector(".arc").style.opacity = percent ? 1 : 0;
  $("donutValue").textContent = `${percent}%`;
  const stats = [["", "Current students", total], ["p", "Present", p], ["a", "Absent", a], ["l", "Leave", l], ["", "Left", d.left]];
  $("ovTotals").innerHTML = stats.map(([c, label]) => `<div class="stat ${c}"><b></b>${label}</div>`).join("");
  $("ovTotals").querySelectorAll("b").forEach((el, i) => countUp(el, Number(stats[i][2])));
  $("ovLectures").innerHTML = list(d.lectures, (r, i, n) => `
    <div class="item" style="--i:${n}"><div class="main"><div><b>${esc(r.standard)}, ${esc(r.lecture)}</b><small>${esc(r.batch)}. ${savedBy(r)}</small></div></div>${tags(r)}</div>`, "No attendance has been taken for this date.");
  $("ovAbsent").innerHTML = list(d.absentees, (r, i, n) => `
    <div class="item" style="--i:${n}"><div class="main">${avatar(r.name)}<div><b>${esc(r.name)}</b><small>${esc(r.standard)}, roll ${esc(r.roll_no)}, ${esc(r.lecture)}</small></div></div>
    ${r.parent_phone ? `<a href="tel:${esc(r.parent_phone)}">Call parent</a>` : ""}</div>`, "No absent students.");
  $("ovClasses").innerHTML = list(d.classes, (r, i, n) => `<div class="item" style="--i:${n}"><span>${esc(r.standard)}</span><span class="tag">${r.students}</span></div>`, "No students have been added yet.");
}

/* ---------- admin: students ---------- */
const statusChosen = () => document.querySelector("[name=status]:checked").value;

let summary = [];      // per standard: count, usual batch, next roll number

async function loadSummary() {
  summary = await api("/api/students/summary");
  $("standardTiles").innerHTML = summary.map((s, i) => `
    <button type="button" class="tile" style="--i:${Math.min(i, 14)}" data-standard="${esc(s.standard)}">
      <b>${esc(s.standard.replace("Standard ", "").replace(/\s*\(.*\)$/, ""))}</b><small class="stream">${esc((s.standard.match(/\((.*)\)$/) || [])[1] || "")}</small><small>${s.students} student${s.students === 1 ? "" : "s"}</small><span aria-hidden="true">+</span></button>`).join("");
}

const bulkRows = () => [...$("bulkRows").children];

const bulkEntries = () => bulkRows().map((row) => ({
  name: row.querySelector(".rowName").value.trim(),
  phone: row.querySelector(".rowPhone").value.trim(),
})).filter((e) => e.name);

// Roll numbers follow the filled lines; empty lines are not counted.
function numberRows() {
  const info = summary.find((s) => s.standard === $("bulkStandard").value);
  let next = info ? info.next_roll : 1;
  let last = next;
  for (const row of bulkRows()) {
    const filled = row.querySelector(".rowName").value.trim();
    row.querySelector(".rowRoll").textContent = filled ? next : last;
    if (filled) last = ++next;
  }
  const count = bulkEntries().length;
  $("bulkSubmit").textContent = count > 1 ? `Add ${count} students` : "Add student";
}

function addRow(name = "", after = null) {
  const row = document.createElement("li");
  row.innerHTML = `<span class="rowRoll" title="Roll number"></span>
    <input class="rowName" maxlength="80" placeholder="Student name" aria-label="Student name" autocomplete="off" enterkeyhint="next">
    <button type="button" class="btn rowPhoneBtn" aria-expanded="false">+ Phone</button>
    <input class="rowPhone" type="tel" maxlength="20" placeholder="Parent phone number" aria-label="Parent phone number" autocomplete="off" hidden>`;
  row.querySelector(".rowName").value = name;
  if (after) after.after(row); else $("bulkRows").append(row);
  numberRows();
  return row;
}

function togglePhone(event) {
  const button = event.target.closest(".rowPhoneBtn");
  if (!button) return;
  const input = button.parentElement.querySelector(".rowPhone");
  input.hidden = !input.hidden;
  button.textContent = input.hidden ? "+ Phone" : "Remove phone";
  button.setAttribute("aria-expanded", String(!input.hidden));
  if (input.hidden) input.value = "";
  else input.focus();
}

// Enter moves to the next line instead of saving the whole list.
function nextRow(event) {
  if (event.key !== "Enter" || event.target.tagName !== "INPUT") return;
  event.preventDefault();
  const row = event.target.closest("li");
  if (!row.querySelector(".rowName").value.trim()) return;
  const next = row.nextElementSibling || addRow();
  next.querySelector(".rowName").focus();
}

// A pasted list becomes one line per name.
function pasteNames(event) {
  const lines = event.clipboardData.getData("text").split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!event.target.classList.contains("rowName") || lines.length < 2) return;
  event.preventDefault();
  let row = event.target.closest("li");
  event.target.value = lines.shift().slice(0, 80);
  for (const line of lines) row = addRow(line.slice(0, 80), row);
  numberRows();
  row.querySelector(".rowName").focus();
}

function pickStandard() {
  const info = summary.find((s) => s.standard === $("bulkStandard").value);
  if (info) $("bulkBatch").value = info.batch;
  numberRows();
}

async function openBulk(standard) {
  await loadSummary();
  fill($("bulkStandard"), summary.map((s) => s.standard));
  const wanted = standard || ($("stuFilter").value !== "All" ? $("stuFilter").value : openBulk.last);
  if (summary.some((s) => s.standard === wanted)) $("bulkStandard").value = wanted;
  $("bulkRows").innerHTML = "";
  addRow();
  pickStandard();
  $("bulkDialog").showModal();
  $("bulkRows").querySelector(".rowName").focus();
}

async function submitBulk(event) {
  event.preventDefault();
  const students = bulkEntries();
  if (!students.length) return toast("Type at least one name.");
  $("bulkSubmit").disabled = true;
  try {
    const standard = $("bulkStandard").value;
    const r = await api("/api/students/bulk", { standard, batch: $("bulkBatch").value, students });
    openBulk.last = standard;
    $("bulkDialog").close();
    if (r.added) celebrate();
    toast(r.skipped.length ? `${r.added} added. Already there: ${r.skipped.join(", ")}` : `${r.added} added to ${standard}`);
    choose($("stuFilter"), standard);
    await loadStudents();
  } finally {
    $("bulkSubmit").disabled = false;
  }
}

async function loadStudents() {
  loadSummary();
  students = await api(`/api/students?${query({ standard: $("stuFilter").value, status: statusChosen() })}`);
  drawStudents();
}

function drawStudents() {
  const term = $("stuSearch").value.trim().toLowerCase();
  const left = statusChosen() === "left";
  const shown = students.filter((s) => `${s.roll_no} ${s.name}`.toLowerCase().includes(term));
  $("studentsList").innerHTML = list(shown, (s, i, n) => `
    <div class="item" style="--i:${n}"><div class="main">${avatar(s.name)}<div><b>${esc(s.name)}</b>
    <small>Roll ${esc(s.roll_no)}, ${esc(s.standard)}, ${esc(s.batch)}${s.parent_phone ? ", " + esc(s.parent_phone) : ""}</small>
    ${left ? `<small>Left on ${niceDate(s.left_on)}${s.left_reason ? ": " + esc(s.left_reason) : ""}</small>` : ""}</div></div>
    <div class="actions"><button class="btn small" data-act="edit" data-id="${s.id}">Edit</button>
    <button class="btn small" data-act="${left ? "rejoin" : "leave"}" data-id="${s.id}">${left ? "Rejoin" : "Mark as left"}</button>
    ${Number(s.records) ? "" : `<button class="btn small danger" data-act="delete" data-id="${s.id}">Delete</button>`}</div></div>`,
    term ? "No student matches that name or roll number." : left ? "No students have left." : "No students have been added yet.");
}

function openStudentForm(s) {
  editingId = s ? s.id : null;
  $("studentForm").reset();
  if (s) [["stuRoll", s.roll_no], ["stuName", s.name], ["stuBatch", s.batch], ["stuPhone", s.parent_phone]].forEach(([id, v]) => ($(id).value = v));
  if (s) choose($("stuStandard"), s.standard);
  $("formTitle").textContent = s ? "Edit student" : "New student";
  $("stuSubmit").textContent = s ? "Save changes" : "Add student";
  $("studentDialog").showModal();
}

async function submitStudent(event) {
  event.preventDefault();
  const body = { roll_no: $("stuRoll").value, name: $("stuName").value, standard: $("stuStandard").value, batch: $("stuBatch").value, parent_phone: $("stuPhone").value };
  $("stuSubmit").disabled = true;
  try {
    await api(editingId ? `/api/students/${editingId}` : "/api/students", body, editingId ? "PUT" : "POST");
    $("studentDialog").close();
    celebrate();
    toast(editingId ? "Student updated" : "Student added");
    await loadStudents();
  } catch (e) {
    $("studentDialog").close();  // so the error message is visible
  } finally {
    $("stuSubmit").disabled = false;
  }
}

async function studentAction(event) {
  const { act, id } = event.target.dataset;
  const s = students.find((x) => String(x.id) === id);
  if (!s) return;
  if (act === "edit") return openStudentForm(s);
  if (act === "leave") {
    leavingId = s.id;
    $("leaveWho").textContent = `${s.name}, ${s.standard}. All attendance records are kept.`;
    $("leftOn").value = today;
    $("leftReason").value = "";
    return $("leaveDialog").showModal();
  }
  if (act === "rejoin") {
    await api(`/api/students/${s.id}/rejoin`, {});
    toast("Student is current again");
  } else if (await ask("Delete this entry?", `${s.name} has no attendance records. Delete only if this entry was made by mistake.`)) {
    await api(`/api/students/${s.id}`, null, "DELETE");
    toast("Entry deleted");
  } else return;
  await loadStudents();
}

async function submitLeave(event) {
  event.preventDefault();
  await api(`/api/students/${leavingId}/leave`, { left_on: $("leftOn").value, reason: $("leftReason").value });
  $("leaveDialog").close();
  toast("Marked as left. All records are kept.");
  await loadStudents();
}

/* ---------- admin: reports (nothing is shown until asked for) ---------- */
const periodChosen = () => document.querySelector("[name=period]:checked").value;
const reportQuery = () => query({
  period: periodChosen(),
  value: $({ day: "repDay", month: "repMonth", year: "repYear" }[periodChosen()]).value,
  standard: $("repStandard").value, batch: $("repBatch").value,
  lecture: $("repLecture").value, students: $("repStudents").value, q: $("repName").value,
});

function resetReport() {
  $("reportOut").innerHTML = `<div class="empty">Choose your filters, then tap Show report.</div>`;
}

async function showReport(event) {
  event.preventDefault();
  const r = await api(`/api/reports?${reportQuery()}`);
  const day = r.period === "day";
  const head = day ? ["Roll", "Name", "Standard", "Batch", "Lecture", "Status"] : ["Roll", "Name", "Standard", "Batch", "Total", "P", "A", "L", "Attendance"];
  const left = (x) => (x.left_on ? ` <span class="tag">Left</span>` : "");
  const line = (x) => `<tr><td>${esc(x.roll_no)}</td><td><b>${esc(x.name)}</b>${left(x)}</td><td>${esc(x.standard.replace("Standard ", ""))}</td><td>${esc(x.batch)}</td>` +
    (day ? `<td>${esc(x.lecture)}</td><td><span class="tag ${x.status}">${x.status}</span></td>`
      : `<td>${x.total}</td><td>${x.present}</td><td>${x.absent}</td><td>${x.on_leave}</td><td><span class="bar ${x.percentage < 75 ? "low" : ""}"><i style="width:${x.percentage}%"></i></span>${x.percentage}%</td>`) + "</tr>";
  $("reportOut").innerHTML = r.rows.length
    ? `<div class="table-wrap view active"><table><thead><tr>${head.map((h) => `<th>${h}</th>`).join("")}</tr></thead><tbody>${r.rows.map(line).join("")}</tbody></table></div>`
    : `<div class="empty">No attendance matches these filters.</div>`;
}

/* ---------- account ---------- */
async function changePassword(event) {
  event.preventDefault();
  const form = event.target;
  if (form.new.value !== form.repeat.value) return toast("The two new passwords do not match.");
  await api("/api/password", { role: form.dataset.role, current: form.current.value, new: form.new.value });
  form.reset();
  celebrate();
  toast("Password changed");
}

/* ---------- navigation and start ---------- */
const loaders = {
  overview: () => loadOverview(),
  attendance: () => Promise.all([dirty ? null : loadRegister(), loadSessions()]),
  students: () => loadStudents(),
  reports: () => refreshLists(),
  account: () => (isAdmin ? refreshLists() : null),
};

function movePill() {
  const b = document.querySelector(".nav button.active");
  const pill = document.querySelector(".pill");
  Object.assign(pill.style, { width: `${b.offsetWidth}px`, height: `${b.offsetHeight}px`, transform: `translate(${b.offsetLeft}px, ${b.offsetTop}px)` });
}

function openTab(tab) {
  document.querySelectorAll(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
  document.querySelectorAll("main > .view").forEach((v) => v.classList.toggle("active", v.id === `tab-${tab}`));
  movePill();
  scrollTo(0, 0);
  loaders[tab]();
}

async function init() {
  movePill();
  addEventListener("resize", movePill);
  document.fonts?.ready.then(movePill);
  document.querySelector(".nav").addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (b) openTab(b.dataset.tab);
  });
  document.querySelectorAll(".pwform").forEach((f) => f.addEventListener("submit", changePassword));
  document.querySelectorAll("[data-close]").forEach((b) => b.addEventListener("click", () => b.closest("dialog").close()));

  const cfg = await api("/api/config");
  today = cfg.today;
  $("storageBanner").hidden = cfg.storage !== "sqlite_temp";
  fill($("attBatch"), cfg.batches, "All");
  $("attDate").value = $("attDate").max = today;
  applyLists(cfg);
  ["attStandard", "attBatch", "attDate", "attLecture"].forEach((id) => $(id).addEventListener("change", loadRegister));
  $("register").addEventListener("click", (e) => {
    const b = e.target.closest(".mark");
    if (b) { setStatus(Number(b.dataset.i), b.dataset.status); updateMeter(); }
  });
  $("bulk").addEventListener("click", (e) => {
    const status = e.target.dataset.all;
    if (status) { rows.forEach((_, i) => setStatus(i, status)); updateMeter(); }
  });
  $("saveBtn").addEventListener("click", saveRegister);
  $("sessions").addEventListener("click", sessionAction);

  if (!isAdmin) return Promise.all([loadRegister(), loadSessions()]);

  fill($("stuBatch"), cfg.batches);
  fill($("repBatch"), cfg.batches, "All batches");
  document.querySelectorAll(".addform").forEach((f) => f.addEventListener("submit", addOption));
  document.querySelectorAll(".chips").forEach((c) => c.addEventListener("click", removeOption));
  const year = Number(today.slice(0, 4));
  fill($("repYear"), Array.from({ length: 6 }, (_, i) => year - i));
  $("repDay").value = $("ovDate").value = today;
  $("repMonth").value = today.slice(0, 7);
  $("ovDate").addEventListener("change", loadOverview);
  $("addBtn").addEventListener("click", () => openBulk());
  $("standardTiles").addEventListener("click", (e) => {
    const tile = e.target.closest(".tile");
    if (tile) openBulk(tile.dataset.standard);
  });
  $("bulkForm").addEventListener("submit", submitBulk);
  $("bulkStandard").addEventListener("change", pickStandard);
  $("bulkRows").addEventListener("input", numberRows);
  $("bulkRows").addEventListener("click", togglePhone);
  $("bulkRows").addEventListener("keydown", nextRow);
  $("bulkRows").addEventListener("paste", pasteNames);
  $("bulkMore").addEventListener("click", () => addRow().querySelector(".rowName").focus());
  fill($("bulkBatch"), cfg.batches);
  $("studentForm").addEventListener("submit", submitStudent);
  $("leaveForm").addEventListener("submit", submitLeave);
  $("statusSeg").addEventListener("change", loadStudents);
  $("stuFilter").addEventListener("change", loadStudents);
  $("stuSearch").addEventListener("input", drawStudents);
  $("studentsList").addEventListener("click", studentAction);
  $("reportForm").addEventListener("submit", showReport);
  $("reportForm").addEventListener("input", () => {
    const p = periodChosen();
    $("pickDay").hidden = p !== "day";
    $("pickMonth").hidden = p !== "month";
    $("pickYear").hidden = p !== "year";
    resetReport();
  });
  $("csvBtn").addEventListener("click", () => {
    if (!$({ day: "repDay", month: "repMonth", year: "repYear" }[periodChosen()]).value) return toast("Choose a day, month or year first.");
    location.href = `/api/reports/export?${reportQuery()}`;
  });
  resetReport();
  return loadOverview();
}

init();
