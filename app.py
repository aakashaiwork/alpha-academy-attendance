"""
Alpha Academy — Standard-Wise Attendance Web App
Backend: Python (Flask) — Ready for Vercel Serverless Deployment
Database: PostgreSQL (via DATABASE_URL for permanent cloud storage)
          with automatic SQLite fallback for local testing / quick demo.
"""

import csv
import hashlib
import hmac
import io
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

try:
    import psycopg2
    import psycopg2.extras
    HAS_PSYCOPG2 = True
except ImportError:
    HAS_PSYCOPG2 = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app = Flask(
    __name__,
    template_folder=os.path.join(BASE_DIR, "templates"),
    static_folder=os.path.join(BASE_DIR, "static"),
)

# Starting list only. The Admin adds and removes standards and subjects in the app.
DEFAULT_STANDARDS = [
    "Standard 1",
    "Standard 2",
    "Standard 3",
    "Standard 4",
    "Standard 5",
    "Standard 6",
    "Standard 7",
    "Standard 8",
    "Standard 9",
    "Standard 10",
    "Standard 11 (Science)",
    "Standard 11 (Commerce)",
    "Standard 12 (Science)",
    "Standard 12 (Commerce)",
]

DEFAULT_BATCHES = ["Morning", "Afternoon", "Evening"]

DATABASE_URL = os.environ.get("DATABASE_URL") or os.environ.get("POSTGRES_URL")
IS_VERCEL = bool(os.environ.get("VERCEL"))
USE_POSTGRES = bool(DATABASE_URL and HAS_PSYCOPG2)

SQLITE_PATH = (
    "/tmp/alpha_academy.db"
    if IS_VERCEL
    else os.path.join(BASE_DIR, "alpha_academy.db")
)

_DB_INITIALIZED = False

# Two logins. Admin has full access; Assistant only handles attendance.
# The environment passwords are the starting passwords. Once someone changes a
# password in the app, the hashed copy in the database takes over.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or os.environ.get("APP_PASSWORD", "")
ASSISTANT_PASSWORD = os.environ.get("ASSISTANT_PASSWORD", "")
ENV_PASSWORDS = {"admin": ADMIN_PASSWORD, "assistant": ASSISTANT_PASSWORD}
# Endpoints an assistant may call. Everything else is admin only.
ASSISTANT_ENDPOINTS = {
    "index", "logout", "get_config", "get_attendance", "save_attendance",
    "list_sessions", "delete_session", "change_password",
}
MIN_PASSWORD = 8

app.secret_key = hashlib.sha256(
    "|".join([os.environ.get("SECRET_KEY", ""), ADMIN_PASSWORD, ASSISTANT_PASSWORD]).encode()
).digest() if ADMIN_PASSWORD else os.urandom(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_VERCEL,
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist():
    return datetime.now(IST).date()


def now_ist():
    return datetime.now(IST).strftime("%Y-%m-%d %H:%M")


def csv_safe(value):
    """Stop spreadsheet apps from running a typed value as a formula."""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


# ---------- database ----------
def get_conn():
    if USE_POSTGRES:
        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        return psycopg2.connect(url, connect_timeout=10)
    conn = sqlite3.connect(SQLITE_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def db():
    """A cursor that commits on success and rolls back on any error."""
    conn = get_conn()
    try:
        yield conn.cursor()
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def run(cur, query, params=()):
    cur.execute(query.replace("?", "%s") if USE_POSTGRES else query, params)


def fetch(cur, query, params=()):
    run(cur, query, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def roll_order(column="s.roll_no"):
    if USE_POSTGRES:
        return f"CASE WHEN {column} ~ '^[0-9]+$' THEN CAST({column} AS BIGINT) ELSE 999999 END, {column}"
    return f"CAST({column} AS INTEGER), {column}"


def init_db():
    """Creates the local SQLite tables. Supabase is set up by db/supabase.sql."""
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return
    if not USE_POSTGRES:
        with db() as cur:
            cur.execute(
                """CREATE TABLE IF NOT EXISTS students (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, roll_no TEXT NOT NULL, name TEXT NOT NULL,
                    standard TEXT NOT NULL, batch TEXT NOT NULL DEFAULT 'Morning',
                    parent_phone TEXT DEFAULT '', left_on TEXT NOT NULL DEFAULT '',
                    left_reason TEXT NOT NULL DEFAULT '')"""
            )
            cur.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS students_active_roll "
                "ON students (roll_no, standard, batch) WHERE left_on = ''"
            )
            cur.execute(
                """CREATE TABLE IF NOT EXISTS attendance (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, student_id INTEGER NOT NULL,
                    att_date TEXT NOT NULL, lecture TEXT NOT NULL DEFAULT 'General',
                    status TEXT NOT NULL CHECK(status IN ('Present', 'Absent', 'Leave')),
                    marked_by TEXT NOT NULL DEFAULT '', marked_at TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
                    UNIQUE(student_id, att_date, lecture))"""
            )
            cur.execute(
                "CREATE TABLE IF NOT EXISTS users (role TEXT PRIMARY KEY, "
                "password_hash TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1)"
            )
            run(cur, "CREATE TABLE IF NOT EXISTS options (kind TEXT NOT NULL, name TEXT NOT NULL, PRIMARY KEY (kind, name))")
            if not fetch(cur, "SELECT name FROM options LIMIT 1"):
                for kind, name in [("standard", n) for n in DEFAULT_STANDARDS] + [("subject", "General")]:
                    run(cur, "INSERT INTO options (kind, name) VALUES (?, ?)", (kind, name))
    _DB_INITIALIZED = True


def natural_key(name):
    """Standard 9 sorts before Standard 10."""
    digits = re.search(r"\d+", name)
    return (int(digits.group()) if digits else 999, name.lower())


def options(cur, kind):
    names = [r["name"] for r in fetch(cur, "SELECT name FROM options WHERE kind = ?", (kind,))]
    if kind == "subject":
        return sorted(names, key=lambda n: (n != "General", n.lower()))
    return sorted(names, key=natural_key)


# ---------- login ----------
def stored_user(role):
    with db() as cur:
        rows = fetch(cur, "SELECT password_hash, version FROM users WHERE role = ?", (role,))
    return rows[0] if rows else None


def password_matches(role, entered):
    user = stored_user(role)
    if user:
        return check_password_hash(user["password_hash"], entered)
    expected = ENV_PASSWORDS.get(role, "")
    return bool(expected) and hmac.compare_digest(entered.encode(), expected.encode())


def password_version(role):
    user = stored_user(role)
    return user["version"] if user else 0


@app.before_request
def require_login():
    if request.endpoint in ("static", "health"):
        return None
    init_db()
    if request.endpoint == "login":
        return None
    role = session.get("role")
    # A changed password signs out every older session of that login.
    if role not in ENV_PASSWORDS or session.get("ver", 0) != password_version(role):
        session.clear()
        if request.path.startswith("/api/"):
            return jsonify({"error": "Please log in again."}), 401
        return redirect(url_for("login"))
    if role != "admin" and request.endpoint not in ASSISTANT_ENDPOINTS:
        return jsonify({"error": "Only the Admin can do this."}), 403
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    role = request.form.get("role", "assistant")
    if not ADMIN_PASSWORD:
        error = "ADMIN_PASSWORD is not set on the server, so login is disabled."
    elif request.method == "POST":
        if role in ENV_PASSWORDS and password_matches(role, request.form.get("password", "")):
            session.clear()
            session.permanent = True
            session["role"] = role
            session["ver"] = password_version(role)
            return redirect(url_for("index"))
        time.sleep(1)  # slows down password guessing
        error = "Wrong password. Check that the correct login type is selected."
    return render_template("login.html", error=error, role=role), (401 if error else 200)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/api/password", methods=["POST"])
def change_password():
    data = request.get_json(silent=True) or {}
    me = session["role"]
    target = str(data.get("role") or me)
    new = str(data.get("new", ""))
    if target not in ENV_PASSWORDS or (target != me and me != "admin"):
        return jsonify({"error": "You cannot change that password."}), 403
    if not password_matches(me, str(data.get("current", ""))):
        time.sleep(1)
        return jsonify({"error": "Your current password is wrong."}), 400
    if len(new) < MIN_PASSWORD:
        return jsonify({"error": f"Use at least {MIN_PASSWORD} characters."}), 400
    with db() as cur:
        run(
            cur,
            "INSERT INTO users (role, password_hash, version) VALUES (?, ?, 1) "
            "ON CONFLICT(role) DO UPDATE SET password_hash = excluded.password_hash, version = users.version + 1",
            (target, generate_password_hash(new, method="pbkdf2:sha256")),
        )
    if target == me:
        session["ver"] = password_version(me)
    return jsonify({"message": "Password changed."})


# ---------- pages ----------
@app.route("/api/health")
def health():
    """Public: says only whether the database answers."""
    try:
        init_db()
        with db() as cur:
            cur.execute("SELECT COUNT(left_on) FROM students")
            cur.fetchone()
    except Exception:
        app.logger.exception("Database check failed")
        return jsonify({"database": "error"}), 503
    return jsonify({"database": "ok", "storage": "postgres" if USE_POSTGRES else "sqlite"})


@app.route("/")
def index():
    return render_template("index.html", role=session["role"])


@app.route("/api/config")
def get_config():
    storage = "postgres" if USE_POSTGRES else ("sqlite_temp" if IS_VERCEL else "sqlite_local")
    with db() as cur:
        standards = options(cur, "standard")
        subjects = options(cur, "subject")
        # Reports also offer names that were removed but still have history.
        used_lectures = {r["lecture"] for r in fetch(cur, "SELECT DISTINCT lecture FROM attendance")}
        used_standards = {r["standard"] for r in fetch(cur, "SELECT DISTINCT standard FROM students")}
    return jsonify(
        {
            "standards": standards,
            "subjects": subjects,
            "report_standards": sorted(used_standards | set(standards), key=natural_key),
            "batches": DEFAULT_BATCHES,
            "lectures": sorted(used_lectures | set(subjects), key=str.lower),
            "today": today_ist().isoformat(),
            "storage": storage,
        }
    )


# ---------- standards and subjects (Admin only) ----------
OPTION_KINDS = {"standard": "Standard", "subject": "Subject"}


@app.route("/api/options/<kind>", methods=["POST", "DELETE"])
def change_option(kind):
    if kind not in OPTION_KINDS:
        return jsonify({"error": "Unknown list."}), 404
    label = OPTION_KINDS[kind]
    name = " ".join(str((request.get_json(silent=True) or {}).get("name", "")).split())
    if not name or len(name) > 40:
        return jsonify({"error": f"Enter a {label.lower()} name of up to 40 characters."}), 400
    with db() as cur:
        existing = options(cur, kind)
        if request.method == "POST":
            if name.lower() in (n.lower() for n in existing) or name.lower() == "all":
                return jsonify({"error": f"{label} '{name}' already exists."}), 409
            run(cur, "INSERT INTO options (kind, name) VALUES (?, ?)", (kind, name))
            return jsonify({"message": f"{label} added."}), 201
        if name not in existing:
            return jsonify({"error": f"{label} not found."}), 404
        if kind == "subject" and name == "General":
            return jsonify({"error": "'General' is the default and stays."}), 409
        if kind == "standard":
            count = fetch(cur, "SELECT COUNT(*) AS n FROM students WHERE standard = ? AND left_on = ''", (name,))[0]["n"]
            if count:
                return jsonify({"error": f"{count} current student(s) are in {name}. Move them or mark them as left first."}), 409
            if len(existing) == 1:
                return jsonify({"error": "Keep at least one standard."}), 409
        run(cur, "DELETE FROM options WHERE kind = ? AND name = ?", (kind, name))
    return jsonify({"message": f"{label} removed. Past records are kept."})


# ---------- students ----------
def next_roll(cur, standard):
    """One running number per standard. Numbers of students who left are not reused."""
    rows = fetch(cur, "SELECT roll_no FROM students WHERE standard = ?", (standard,))
    return max((int(r["roll_no"]) for r in rows if r["roll_no"].isdecimal()), default=0) + 1


@app.route("/api/students/summary")
def students_summary():
    with db() as cur:
        names = options(cur, "standard")
        counts = fetch(cur, "SELECT standard, batch, COUNT(*) AS n FROM students WHERE left_on = '' GROUP BY standard, batch")
        summary = []
        for name in names:
            mine = [r for r in counts if r["standard"] == name]
            summary.append({
                "standard": name,
                "students": sum(r["n"] for r in mine),
                "batch": max(mine, key=lambda r: r["n"])["batch"] if mine else DEFAULT_BATCHES[0],
                "next_roll": next_roll(cur, name),
            })
    return jsonify(summary)


@app.route("/api/students/bulk", methods=["POST"])
def add_students():
    """Adds a list of names to one standard and batch, numbering them automatically."""
    data = request.get_json(silent=True) or {}
    standard, batch = str(data.get("standard", "")), str(data.get("batch", ""))
    entries = data.get("students")
    if not isinstance(entries, list) or not entries or len(entries) > 100:
        return jsonify({"error": "Enter between 1 and 100 names."}), 400
    added, skipped = [], []
    try:
        with db() as cur:
            if standard not in options(cur, "standard") or batch not in DEFAULT_BATCHES:
                return jsonify({"error": "Standard or batch is not valid."}), 400
            rows = fetch(cur, "SELECT name FROM students WHERE standard = ? AND left_on = ''", (standard,))
            taken = {r["name"].lower() for r in rows}
            roll = next_roll(cur, standard)
            for entry in entries:
                name = " ".join(str(entry.get("name", "")).split())[:80]
                if not name:
                    continue
                if name.lower() in taken:
                    skipped.append(name)
                    continue
                run(cur, "INSERT INTO students (roll_no, name, standard, batch, parent_phone) VALUES (?, ?, ?, ?, ?)",
                    (str(roll), name, standard, batch, str(entry.get("phone", "")).strip()[:20]))
                taken.add(name.lower())
                added.append(name)
                roll += 1
    except Exception as exc:
        if is_duplicate(exc):
            return jsonify({"error": "The list changed while saving. Please try again."}), 409
        raise
    return jsonify({"added": len(added), "skipped": skipped}), 201


# ---------- student editing ----------
def student_fields(data, standards):
    fields = {k: str(data.get(k, "")).strip() for k in ("roll_no", "name", "standard", "batch", "parent_phone")}
    if not fields["roll_no"] or not fields["name"]:
        return None, "Roll number and student name are required."
    if fields["standard"] not in standards or fields["batch"] not in DEFAULT_BATCHES:
        return None, "Standard or batch is not valid."
    return fields, None


def is_duplicate(exc):
    text = str(exc).lower()
    return "unique" in text or "duplicate" in text


DUPLICATE_ROLL = "Another current student has this roll number in the same standard and batch."


@app.route("/api/students", methods=["GET"])
def list_students():
    left = request.args.get("status") == "left"
    conditions = ["s.left_on <> ''" if left else "s.left_on = ''"]
    params = []
    standard = request.args.get("standard", "All")
    if standard != "All":
        conditions.append("s.standard = ?")
        params.append(standard)
    with db() as cur:
        rows = fetch(
            cur,
            f"""SELECT s.id, s.roll_no, s.name, s.standard, s.batch, s.parent_phone, s.left_on, s.left_reason,
                       (SELECT COUNT(*) FROM attendance a WHERE a.student_id = s.id) AS records
                FROM students s WHERE {' AND '.join(conditions)}
                ORDER BY s.standard, s.batch, {roll_order()}, s.name""",
            params,
        )
    return jsonify(rows)


@app.route("/api/students", methods=["POST"])
def add_student():
    with db() as cur:
        standards = options(cur, "standard")
    fields, error = student_fields(request.get_json(silent=True) or {}, standards)
    if error:
        return jsonify({"error": error}), 400
    try:
        with db() as cur:
            run(cur, "INSERT INTO students (roll_no, name, standard, batch, parent_phone) VALUES (?, ?, ?, ?, ?)",
                tuple(fields.values()))
    except Exception as exc:
        if is_duplicate(exc):
            return jsonify({"error": DUPLICATE_ROLL}), 409
        raise
    return jsonify({"message": "Student added."}), 201


@app.route("/api/students/<int:student_id>", methods=["PUT"])
def update_student(student_id):
    with db() as cur:
        standards = options(cur, "standard")
        # A student may keep a standard that has since been removed.
        standards += [r["standard"] for r in fetch(cur, "SELECT standard FROM students WHERE id = ?", (student_id,))]
    fields, error = student_fields(request.get_json(silent=True) or {}, standards)
    if error:
        return jsonify({"error": error}), 400
    try:
        with db() as cur:
            run(cur, "UPDATE students SET roll_no = ?, name = ?, standard = ?, batch = ?, parent_phone = ? WHERE id = ?",
                (*fields.values(), student_id))
            found = cur.rowcount
    except Exception as exc:
        if is_duplicate(exc):
            return jsonify({"error": DUPLICATE_ROLL}), 409
        raise
    if not found:
        return jsonify({"error": "Student not found."}), 404
    return jsonify({"message": "Student updated."})


@app.route("/api/students/<int:student_id>/leave", methods=["POST"])
def mark_left(student_id):
    data = request.get_json(silent=True) or {}
    left_on = str(data.get("left_on", "")).strip()
    try:
        date.fromisoformat(left_on)
    except ValueError:
        return jsonify({"error": "Choose the date the student left."}), 400
    with db() as cur:
        run(cur, "UPDATE students SET left_on = ?, left_reason = ? WHERE id = ?",
            (left_on, str(data.get("reason", "")).strip()[:200], student_id))
        if not cur.rowcount:
            return jsonify({"error": "Student not found."}), 404
    return jsonify({"message": "Marked as left. All records are kept."})


@app.route("/api/students/<int:student_id>/rejoin", methods=["POST"])
def rejoin(student_id):
    try:
        with db() as cur:
            rows = fetch(cur, "SELECT standard FROM students WHERE id = ?", (student_id,))
            if rows and rows[0]["standard"] not in options(cur, "standard"):
                return jsonify({"error": f"Add '{rows[0]['standard']}' again or edit the student's standard first."}), 409
            run(cur, "UPDATE students SET left_on = '', left_reason = '' WHERE id = ?", (student_id,))
    except Exception as exc:
        if is_duplicate(exc):
            return jsonify({"error": DUPLICATE_ROLL + " Change that roll number first."}), 409
        raise
    return jsonify({"message": "Student is current again."})


@app.route("/api/students/<int:student_id>", methods=["DELETE"])
def delete_student(student_id):
    """Only for entries made by mistake: anyone with attendance is kept."""
    with db() as cur:
        if fetch(cur, "SELECT id FROM attendance WHERE student_id = ? LIMIT 1", (student_id,)):
            return jsonify({"error": "This student has attendance records. Use 'Mark as left' instead."}), 409
        run(cur, "DELETE FROM students WHERE id = ?", (student_id,))
    return jsonify({"message": "Entry deleted."})


# ---------- attendance ----------
@app.route("/api/attendance", methods=["GET"])
def get_attendance():
    standard = request.args.get("standard", "").strip()
    batch = request.args.get("batch", "All").strip()
    att_date = request.args.get("date", "").strip() or today_ist().isoformat()
    lecture = request.args.get("lecture", "").strip() or "General"
    # Students who left still appear on dates before they left, and wherever they have a saved mark.
    conditions = ["s.standard = ?", "(s.left_on = '' OR s.left_on > ? OR a.id IS NOT NULL)"]
    params = [att_date, lecture, standard, att_date]
    if batch != "All":
        conditions.append("s.batch = ?")
        params.append(batch)
    with db() as cur:
        rows = fetch(
            cur,
            f"""SELECT s.id AS student_id, s.roll_no, s.name, s.standard, s.batch,
                       COALESCE(a.status, 'Present') AS status,
                       CASE WHEN a.id IS NOT NULL THEN 1 ELSE 0 END AS is_saved
                FROM students s
                LEFT JOIN attendance a ON a.student_id = s.id AND a.att_date = ? AND a.lecture = ?
                WHERE {' AND '.join(conditions)}
                ORDER BY {roll_order()}, s.name""",
            params,
        )
    return jsonify(rows)


@app.route("/api/attendance", methods=["POST"])
def save_attendance():
    data = request.get_json(silent=True) or {}
    att_date = str(data.get("date", "")).strip()
    lecture = str(data.get("lecture", "")).strip() or "General"
    records = data.get("records") or []
    try:
        if date.fromisoformat(att_date) > today_ist():
            return jsonify({"error": "You cannot take attendance for a future date."}), 400
    except ValueError:
        return jsonify({"error": "Date must be in YYYY-MM-DD format."}), 400
    if not records:
        return jsonify({"error": "There are no student records to save."}), 400

    counts = {"Present": 0, "Absent": 0, "Leave": 0}
    stamp = now_ist()
    with db() as cur:
        for rec in records:
            status = rec.get("status") if rec.get("status") in counts else "Present"
            counts[status] += 1
            run(cur,
                """INSERT INTO attendance (student_id, att_date, lecture, status, marked_by, marked_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(student_id, att_date, lecture)
                   DO UPDATE SET status = excluded.status, marked_by = excluded.marked_by,
                                 marked_at = excluded.marked_at""",
                (int(rec["student_id"]), att_date, lecture, status, session["role"], stamp))
    return jsonify({"message": "Attendance saved.", "counts": counts})


def saved_sessions(cur, where="", params=(), limit=15):
    return fetch(
        cur,
        f"""SELECT a.att_date AS date, a.lecture, s.standard, s.batch,
                   SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present,
                   SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent,
                   SUM(CASE WHEN a.status = 'Leave' THEN 1 ELSE 0 END) AS on_leave,
                   MAX(a.marked_by) AS marked_by, MAX(a.marked_at) AS marked_at
            FROM attendance a JOIN students s ON s.id = a.student_id
            {where}
            GROUP BY a.att_date, a.lecture, s.standard, s.batch
            ORDER BY MAX(a.marked_at) DESC, a.att_date DESC
            LIMIT {int(limit)}""",
        params,
    )


@app.route("/api/sessions", methods=["GET"])
def list_sessions():
    with db() as cur:
        return jsonify(saved_sessions(cur))


@app.route("/api/sessions", methods=["DELETE"])
def delete_session():
    """Removes a sheet saved for the wrong date, lecture or class."""
    data = request.get_json(silent=True) or {}
    keys = [str(data.get(k, "")) for k in ("date", "lecture", "standard", "batch")]
    with db() as cur:
        run(cur,
            "DELETE FROM attendance WHERE att_date = ? AND lecture = ? AND student_id IN "
            "(SELECT id FROM students WHERE standard = ? AND batch = ?)",
            keys)
        removed = cur.rowcount
    if not removed:
        return jsonify({"error": "That saved attendance was not found."}), 404
    return jsonify({"message": "Saved attendance removed."})


@app.route("/api/overview")
def overview():
    day = request.args.get("date", "").strip() or today_ist().isoformat()
    with db() as cur:
        classes = fetch(cur, "SELECT standard, COUNT(*) AS students FROM students WHERE left_on = '' GROUP BY standard")
        left = fetch(cur, "SELECT COUNT(*) AS n FROM students WHERE left_on <> ''")[0]["n"]
        lectures = saved_sessions(cur, "WHERE a.att_date = ?", (day,), 100)
        absentees = fetch(
            cur,
            """SELECT s.roll_no, s.name, s.standard, s.batch, s.parent_phone, a.lecture
               FROM attendance a JOIN students s ON s.id = a.student_id
               WHERE a.att_date = ? AND a.status = 'Absent'
               ORDER BY s.standard, s.batch, s.name""",
            (day,),
        )
    classes.sort(key=lambda r: natural_key(r["standard"]))
    return jsonify({"date": day, "classes": classes, "left": left, "lectures": lectures, "absentees": absentees})


# ---------- reports ----------
PERIOD_LENGTH = {"day": 10, "month": 7, "year": 4}


def build_report(args):
    """Returns (report, error). A period must be chosen; nothing is listed by default."""
    period = args.get("period", "")
    value = args.get("value", "").strip()
    if period not in PERIOD_LENGTH or len(value) != PERIOD_LENGTH[period] or not value.replace("-", "").isdigit():
        return None, "Choose a day, month or year first."
    conditions = ["a.att_date LIKE ?"]
    params = [value + "%"]
    for key, column in (("standard", "s.standard"), ("batch", "s.batch"), ("lecture", "a.lecture")):
        chosen = args.get(key, "All")
        if chosen != "All":
            conditions.append(f"{column} = ?")
            params.append(chosen)
    status = args.get("students", "All")
    if status == "current":
        conditions.append("s.left_on = ''")
    elif status == "left":
        conditions.append("s.left_on <> ''")
    name = args.get("q", "").strip().lower()
    if name:
        conditions.append("LOWER(s.name) LIKE ?")
        params.append(f"%{name}%")
    where = " AND ".join(conditions)
    base = f"FROM attendance a JOIN students s ON s.id = a.student_id WHERE {where}"
    order = f"s.standard, s.batch, {roll_order()}, s.name"

    with db() as cur:
        if period == "day":
            rows = fetch(cur, f"""SELECT s.roll_no, s.name, s.standard, s.batch, s.left_on, a.lecture, a.status
                                  {base} ORDER BY {order}, a.lecture""", params)
        else:
            rows = fetch(cur, f"""SELECT s.roll_no, s.name, s.standard, s.batch, s.left_on, COUNT(*) AS total,
                                         SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present,
                                         SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent,
                                         SUM(CASE WHEN a.status = 'Leave' THEN 1 ELSE 0 END) AS on_leave
                                  {base} GROUP BY s.id, s.roll_no, s.name, s.standard, s.batch, s.left_on
                                  ORDER BY {order}""", params)
            for r in rows:
                r["percentage"] = round(100 * r["present"] / r["total"], 1)
    return {"period": period, "value": value, "rows": rows}, None


@app.route("/api/reports")
def get_reports():
    report, error = build_report(request.args)
    return (jsonify({"error": error}), 400) if error else jsonify(report)


@app.route("/api/reports/export")
def export_reports_csv():
    report, error = build_report(request.args)
    if error:
        return jsonify({"error": error}), 400
    day = report["period"] == "day"
    columns = [("Roll No", "roll_no"), ("Name", "name"), ("Standard", "standard"), ("Batch", "batch")]
    columns += [("Lecture", "lecture"), ("Status", "status")] if day else [
        ("Total", "total"), ("Present", "present"), ("Absent", "absent"), ("Leave", "on_leave"),
        ("Attendance %", "percentage")]
    columns.append(("Left on", "left_on"))
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([title for title, _ in columns])
    for r in report["rows"]:
        writer.writerow([csv_safe(r[key]) for _, key in columns])
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename=attendance_{report['value']}.csv"},
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host="0.0.0.0", port=5000)
