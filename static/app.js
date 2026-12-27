const isAdmin = document.body.dataset.role === "admin";
const $ = (id) => document.getElementById(id);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

let rows = [];          // register rows on screen
let loadedKey = null;   // class/date/lecture those rows belong to
let loadSeq = 0;
let students = [];
let editingId = null;

function toast(message) {
  const el = $("toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 2800);
}

async function api(url, body, method) {
  const options = body || method
    ? { method: method || "POST", headers: { "Content-Type": "application/json" }, body: body && JSON.stringify(body) }
    : undefined;
  let res, data;
  try {
    res = await fetch(url, options);
    if (res.status === 401) { location.href = "/login"; }
    data = await res.json();
  } catch (e) {
    toast("Server se connect nahi hua. Dobara try karein.");
    throw e;
  }
  if (!res.ok) {
    toast(data.error || "Kuch galat hua. Dobara try karein.");
    throw new Error(data.error);
  }
  return data;
}

function fill(select, items, allLabel) {
  select.innerHTML = (allLabel ? `<option value="All">${allLabel}</option>` : "") +
    items.map((v) => `<option>${esc(v)}</option>`).join("");
}

const lectureName = () => $("attLecture").value.trim() || "General";
const currentKey = () => JSON.stringify([$("attStandard").value, $("attBatch").value, $("attDate").value, lectureName()]);

/* ---------- attendance register ---------- */
async function loadRegister() {
  const key = currentKey();
  const seq = ++loadSeq;
  loadedKey = null;
  $("saveBar").hidden = $("bulk").hidden = true;
  const q = new URLSearchParams({ standard: $("attStandard").value, batch: $("attBatch").value, date: $("attDate").value, lecture: lectureName() });
  const data = await api(`/api/attendance?${q}`);
  if (seq !== loadSeq) return;   // a newer load has started
  rows = data;
  loadedKey = key;
  if (!rows.length) {
    $("register").innerHTML = `<li class="empty">Is class me abhi koi student nahi hai. ${isAdmin ? "Students tab se add karein." : "Admin se add karwayein."}</li>`;
    return;
  }
  $("register").innerHTML = rows.map((s, i) => `
    <li class="row">
      <span class="roll">${esc(s.roll_no)}</span>
      <span class="who"><b>${esc(s.name)}</b><small>${esc(s.batch)}${s.is_saved ? ", saved" : ""}</small></span>
      <span class="marks">${["Present", "Absent", "Leave"].map((st) =>
        `<button type="button" class="mark ${st}" data-i="${i}" data-status="${st}" aria-pressed="${s.status === st}" aria-label="${st}: ${esc(s.name)}">${st[0]}</button>`).join("")}</span>
    </li>`).join("");
  $("saveBar").hidden = $("bulk").hidden = false;
  updateMeter();
}

function setStatus(i, status) {
  rows[i].status = status;
  document.querySelectorAll(`.mark[data-i="${i}"]`).forEach((b) => b.setAttribute("aria-pressed", b.dataset.status === status));
}

function updateMeter() {
  const n = (s) => rows.filter((r) => r.status === s).length;
  const [p, a, l] = [n("Present"), n("Absent"), n("Leave")];
  $("counts").textContent = `Present ${p}, Absent ${a}, Leave ${l}`;
  [["p", p], ["a", a], ["l", l]].forEach(([c, v]) => (document.querySelector(`.meter .${c}`).style.width = `${(v / rows.length) * 100}%`));
}

async function saveRegister() {
  if (loadedKey !== currentKey()) {
    toast("Lecture details badal gayi hain. Marks check karke save karein.");
    return loadRegister();
  }
  $("saveBtn").disabled = true;
  try {
    await api("/api/attendance", { date: $("attDate").value, lecture: lectureName(), records: rows.map((r) => ({ student_id: r.student_id, status: r.status })) });
    toast("Attendance saved");
    await loadRegister();
  } finally {
    $("saveBtn").disabled = false;
  }
}

/* ---------- admin: overview ---------- */
const list = (items, render, empty) => (items.length ? items.map(render).join("") : `<div class="empty">${empty}</div>`);

async function loadOverview() {
  const d = await api(`/api/overview?date=${encodeURIComponent($("ovDate").value)}`);
  const sum = (k) => d.lectures.reduce((t, r) => t + Number(r[k]), 0);
  const total = d.classes.reduce((t, r) => t + Number(r.students), 0);
  $("ovTotals").innerHTML = `<div><b>${total}</b>Students</div><div class="p"><b>${sum("present")}</b>Present</div><div class="a"><b>${sum("absent")}</b>Absent</div><div class="l"><b>${sum("on_leave")}</b>Leave</div>`;
  $("ovLectures").innerHTML = list(d.lectures, (r) => `
    <div class="item"><div><b>${esc(r.standard)}, ${esc(r.lecture)}</b><small>${esc(r.batch)} batch. Saved by ${r.marked_by === "assistant" ? "Assistant" : "Admin"} at ${esc(r.marked_at.slice(11))}</small></div>
    <div>P ${r.present}, A ${r.absent}, L ${r.on_leave}</div></div>`, "Is din ki attendance abhi nahi li gayi.");
  $("ovAbsent").innerHTML = list(d.absentees, (r) => `
    <div class="item"><div><b>${esc(r.name)}</b><small>${esc(r.standard)}, roll ${esc(r.roll_no)}, ${esc(r.lecture)}</small></div>
    ${r.parent_phone ? `<a href="tel:${esc(r.parent_phone)}">Call parent</a>` : ""}</div>`, "Koi absent nahi.");
  $("ovClasses").innerHTML = list(d.classes, (r) => `<div class="item"><div>${esc(r.standard)}</div><b>${r.students}</b></div>`, "Abhi koi student add nahi hua.");
}

/* ---------- admin: students ---------- */
async function loadStudents() {
  students = await api(`/api/students?${new URLSearchParams({ standard: $("stuFilter").value })}`);
  drawStudents();
}

function drawStudents() {
  const term = $("stuSearch").value.trim().toLowerCase();
  const shown = students.filter((s) => `${s.roll_no} ${s.name}`.toLowerCase().includes(term));
  $("studentsList").innerHTML = list(shown, (s) => `
    <div class="item"><div><b>${esc(s.roll_no)}. ${esc(s.name)}</b><small>${esc(s.standard)}, ${esc(s.batch)}${s.parent_phone ? ", " + esc(s.parent_phone) : ""}</small></div>
    <div class="actions"><button class="btn small" data-edit="${s.id}">Edit</button><button class="btn small danger" data-del="${s.id}">Delete</button></div></div>`,
    term ? "Is naam ya roll no ka koi student nahi mila." : "Abhi koi student add nahi hua.");
}

function resetForm() {
  editingId = null;
  $("stuRoll").value = $("stuName").value = $("stuPhone").value = "";
  $("formTitle").textContent = "Naya student";
  $("stuSubmit").textContent = "Add student";
  $("stuCancel").hidden = true;
}

async function submitStudent(event) {
  event.preventDefault();
  const body = { roll_no: $("stuRoll").value, name: $("stuName").value, standard: $("stuStandard").value, batch: $("stuBatch").value, parent_phone: $("stuPhone").value };
  $("stuSubmit").disabled = true;
  try {
    await api(editingId ? `/api/students/${editingId}` : "/api/students", body, editingId ? "PUT" : "POST");
    toast(editingId ? "Student updated" : "Student added");
    resetForm();
    await loadStudents();
  } finally {
    $("stuSubmit").disabled = false;
  }
}

async function studentAction(event) {
  const { edit, del } = event.target.dataset;
  const s = students.find((x) => String(x.id) === (edit || del));
  if (!s) return;
  if (edit) {
    editingId = s.id;
    [["stuRoll", s.roll_no], ["stuName", s.name], ["stuStandard", s.standard], ["stuBatch", s.batch], ["stuPhone", s.parent_phone]].forEach(([id, v]) => ($(id).value = v));
    $("formTitle").textContent = "Student edit karein";
    $("stuSubmit").textContent = "Save changes";
    $("stuCancel").hidden = false;
    $("studentForm").scrollIntoView({ block: "start" });
  } else if (confirm(`'${s.name}' aur uska poora attendance record delete karein?`)) {
    await api(`/api/students/${s.id}`, null, "DELETE");
    toast("Student deleted");
    if (editingId === s.id) resetForm();
    await loadStudents();
  }
}

/* ---------- admin: reports ---------- */
const reportQuery = () => new URLSearchParams({ standard: $("repStandard").value, batch: $("repBatch").value, month: $("repMonth").value });

async function loadReports() {
  const data = await api(`/api/reports?${reportQuery()}`);
  $("reportsWrap").innerHTML = !data.length ? `<div class="empty">Is filter me koi student nahi hai.</div>` : `
    <table><thead><tr><th>Roll</th><th>Name</th><th>Standard</th><th>Total</th><th>P</th><th>A</th><th>L</th><th>Attendance</th></tr></thead>
    <tbody>${data.map((r) => `<tr><td>${esc(r.roll_no)}</td><td>${esc(r.name)}</td><td>${esc(r.standard.replace("Standard ", ""))}</td><td>${r.total_lectures}</td><td>${r.present}</td><td>${r.absent}</td><td>${r.leave}</td>
    <td class="${r.total_lectures && r.percentage < 75 ? "low" : ""}">${r.total_lectures ? r.percentage + "%" : "-"}</td></tr>`).join("")}</tbody></table>`;
}

/* ---------- start ---------- */
const loaders = { overview: () => loadOverview(), attendance: () => loadRegister(), students: () => loadStudents(), reports: () => loadReports() };

async function init() {
  const cfg = await api("/api/config");
  $("storageBanner").hidden = cfg.storage !== "sqlite_temp";
  fill($("attStandard"), cfg.standards);
  fill($("attBatch"), cfg.batches, "All");
  $("attDate").value = cfg.today;
  ["attStandard", "attBatch", "attDate", "attLecture"].forEach((id) => $(id).addEventListener("change", loadRegister));
  $("attLecture").addEventListener("input", () => ($("saveBar").hidden = true));
  $("register").addEventListener("click", (e) => {
    const b = e.target.closest(".mark");
    if (b) { setStatus(Number(b.dataset.i), b.dataset.status); updateMeter(); }
  });
  $("bulk").addEventListener("click", (e) => {
    const status = e.target.dataset.all;
    if (status) { rows.forEach((_, i) => setStatus(i, status)); updateMeter(); }
  });
  $("saveBtn").addEventListener("click", saveRegister);

  if (!isAdmin) return loadRegister();

  fill($("stuStandard"), cfg.standards);
  fill($("stuBatch"), cfg.batches);
  fill($("stuFilter"), cfg.standards, "All standards");
  fill($("repStandard"), cfg.standards, "All standards");
  fill($("repBatch"), cfg.batches, "All");
  $("repMonth").value = cfg.month;
  $("ovDate").value = cfg.today;
  $("ovDate").addEventListener("change", loadOverview);
  $("studentForm").addEventListener("submit", submitStudent);
  $("stuCancel").addEventListener("click", resetForm);
  $("stuFilter").addEventListener("change", loadStudents);
  $("stuSearch").addEventListener("input", drawStudents);
  $("studentsList").addEventListener("click", studentAction);
  ["repStandard", "repBatch", "repMonth"].forEach((id) => $(id).addEventListener("change", loadReports));
  $("csvBtn").addEventListener("click", () => (location.href = `/api/reports/export?${reportQuery()}`));
  document.querySelector(".tabs").addEventListener("click", (e) => {
    const tab = e.target.dataset.tab;
    if (!tab) return;
    document.querySelectorAll(".tabs button").forEach((b) => b.classList.toggle("active", b === e.target));
    document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `tab-${tab}`));
    loaders[tab]();
  });
  return loadOverview();
}

init();
