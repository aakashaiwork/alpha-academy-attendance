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
import sqlite3
import time
from datetime import date, datetime, timedelta, timezone
from flask import Flask, Response, jsonify, redirect, render_template, request, session, url_for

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

DEFAULT_STANDARDS = [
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

# Two logins. Admin has full access; Assistant can only take attendance.
# APP_PASSWORD is the older name for the admin password and still works.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD") or os.environ.get("APP_PASSWORD", "")
ASSISTANT_PASSWORD = os.environ.get("ASSISTANT_PASSWORD", "")
ROLE_PASSWORDS = {"admin": ADMIN_PASSWORD, "assistant": ASSISTANT_PASSWORD}
# Endpoints an assistant may call. Everything else is admin only.
ASSISTANT_ENDPOINTS = {"index", "logout", "get_config", "get_attendance", "save_attendance"}

# Cookie signing key. Changing a password also signs everyone out.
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


def csv_safe(value):
    """Stop spreadsheet apps from running a typed value as a formula."""
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@app.before_request
def require_login():
    if request.endpoint in ("login", "static", "health"):
        return None
    role = session.get("role")
    if role not in ROLE_PASSWORDS:
        if request.path.startswith("/api/"):
            return jsonify({"error": "Please log in again."}), 401
        return redirect(url_for("login"))
    if role != "admin" and request.endpoint not in ASSISTANT_ENDPOINTS:
        return jsonify({"error": "Yeh kaam sirf Admin kar sakta hai."}), 403
    return None


@app.route("/login", methods=["GET", "POST"])
def login():
    error = ""
    role = request.form.get("role", "assistant")
    if not ADMIN_PASSWORD:
        error = "ADMIN_PASSWORD is not set on the server, so login is disabled."
    elif request.method == "POST":
        expected = ROLE_PASSWORDS.get(role, "")
        entered = request.form.get("password", "")
        if expected and hmac.compare_digest(entered.encode(), expected.encode()):
            session.clear()
            session.permanent = True
            session["role"] = role
            return redirect(url_for("index"))
        time.sleep(1)  # slows down password guessing
        error = "Wrong password."
    return render_template("login.html", error=error, role=role), (401 if error else 200)


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


def get_conn():
    if USE_POSTGRES:
        url = DATABASE_URL
        if url.startswith("postgres://"):
            url = url.replace("postgres://", "postgresql://", 1)
        conn = psycopg2.connect(url, connect_timeout=10)
        return conn
    conn = sqlite3.connect(SQLITE_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    global _DB_INITIALIZED
    if _DB_INITIALIZED:
        return

    if USE_POSTGRES:
        _DB_INITIALIZED = True  # tables come from db/supabase.sql
        return

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                roll_no TEXT NOT NULL,
                name TEXT NOT NULL,
                standard TEXT NOT NULL,
                batch TEXT NOT NULL DEFAULT 'Morning',
                parent_phone TEXT DEFAULT '',
                UNIQUE(roll_no, standard, batch)
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_id INTEGER NOT NULL,
                att_date TEXT NOT NULL,
                lecture TEXT NOT NULL DEFAULT 'General',
                status TEXT NOT NULL CHECK(status IN ('Present', 'Absent', 'Leave')),
                marked_by TEXT NOT NULL DEFAULT '',
                marked_at TEXT NOT NULL DEFAULT '',
                FOREIGN KEY(student_id) REFERENCES students(id) ON DELETE CASCADE,
                UNIQUE(student_id, att_date, lecture)
            )
            """
        )
        conn.commit()
        _DB_INITIALIZED = True
    finally:
        conn.close()


def _fetchall_dicts(cur, query, params=()):
    q = query.replace("?", "%s") if USE_POSTGRES else query
    cur.execute(q, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]


def _exec(cur, query, params=()):
    q = query.replace("?", "%s") if USE_POSTGRES else query
    cur.execute(q, params)


@app.before_request
def ensure_db():
    init_db()


@app.route("/api/health")
def health():
    """Public: says only whether the database answers."""
    try:
        conn = get_conn()
        try:
            cur = conn.cursor()
            cur.execute("SELECT COUNT(*) FROM students")
            cur.fetchone()
        finally:
            conn.close()
    except Exception:
        app.logger.exception("Database check failed")
        return jsonify({"database": "error"}), 503
    return jsonify({"database": "ok", "storage": "postgres" if USE_POSTGRES else "sqlite"})


@app.route("/")
def index():
    return render_template("index.html", role=session["role"])


@app.route("/api/config")
def get_config():
    if USE_POSTGRES:
        storage = "postgres"
    elif IS_VERCEL:
        storage = "sqlite_temp"
    else:
        storage = "sqlite_local"
    return jsonify(
        {
            "standards": DEFAULT_STANDARDS,
            "batches": DEFAULT_BATCHES,
            "today": today_ist().isoformat(),
            "month": today_ist().strftime("%Y-%m"),
            "storage": storage,
        }
    )


@app.route("/api/students", methods=["GET"])
def list_students():
    standard = request.args.get("standard", "").strip()
    batch = request.args.get("batch", "").strip()

    conditions = []
    params = []
    if standard and standard != "All":
        conditions.append("standard = ?")
        params.append(standard)
    if batch and batch != "All":
        conditions.append("batch = ?")
        params.append(batch)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    order = (
        "ORDER BY standard, batch, CASE WHEN roll_no ~ '^[0-9]+$' THEN CAST(roll_no AS INTEGER) ELSE 999999 END, roll_no, name"
        if USE_POSTGRES
        else "ORDER BY standard, batch, CAST(roll_no AS INTEGER), roll_no, name"
    )
    query = f"SELECT id, roll_no, name, standard, batch, parent_phone FROM students {where} {order}"

    conn = get_conn()
    try:
        cur = conn.cursor()
        rows = _fetchall_dicts(cur, query, params)
        return jsonify(rows)
    finally:
        conn.close()


@app.route("/api/students", methods=["POST"])
def add_student():
    data = request.get_json(silent=True) or {}
    roll_no = str(data.get("roll_no", "")).strip()
    name = str(data.get("name", "")).strip()
    standard = str(data.get("standard", "")).strip() or DEFAULT_STANDARDS[0]
    batch = str(data.get("batch", "")).strip() or "Morning"
    parent_phone = str(data.get("parent_phone", "")).strip()

    if not roll_no or not name:
        return jsonify({"error": "Roll No aur Student Name zaroori hain."}), 400

    conn = get_conn()
    try:
        cur = conn.cursor()
        _exec(
            cur,
            "INSERT INTO students (roll_no, name, standard, batch, parent_phone) VALUES (?, ?, ?, ?, ?)",
            (roll_no, name, standard, batch, parent_phone),
        )
        conn.commit()
        return jsonify({"message": f"{name} added successfully."}), 201
    except Exception as exc:
        conn.rollback()
        err_msg = str(exc).lower()
        if "unique" in err_msg or "duplicate" in err_msg:
            return jsonify({"error": f"Roll No '{roll_no}' already exists in {standard} ({batch})."}), 409
        return jsonify({"error": f"Database error: {exc}"}), 500
    finally:
        conn.close()


@app.route("/api/students/<int:student_id>", methods=["DELETE"])
def delete_student(student_id):
    conn = get_conn()
    try:
        cur = conn.cursor()
        _exec(cur, "DELETE FROM students WHERE id = ?", (student_id,))
        conn.commit()
        return jsonify({"message": "Student deleted."})
    finally:
        conn.close()


@app.route("/api/students/<int:student_id>", methods=["PUT"])
def update_student(student_id):
    data = request.get_json(silent=True) or {}
    fields = {k: str(data.get(k, "")).strip() for k in ("roll_no", "name", "standard", "batch", "parent_phone")}
    if not fields["roll_no"] or not fields["name"]:
        return jsonify({"error": "Roll No aur Student Name zaroori hain."}), 400
    if fields["standard"] not in DEFAULT_STANDARDS or fields["batch"] not in DEFAULT_BATCHES:
        return jsonify({"error": "Standard ya Batch sahi nahi hai."}), 400

    conn = get_conn()
    try:
        cur = conn.cursor()
        _exec(
            cur,
            "UPDATE students SET roll_no = ?, name = ?, standard = ?, batch = ?, parent_phone = ? WHERE id = ?",
            (*fields.values(), student_id),
        )
        if cur.rowcount == 0:
            return jsonify({"error": "Student nahi mila."}), 404
        conn.commit()
        return jsonify({"message": "Student updated."})
    except Exception as exc:
        conn.rollback()
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            return jsonify({"error": "Is class aur batch me yeh Roll No pehle se hai."}), 409
        app.logger.exception("Update failed")
        return jsonify({"error": "Save nahi hua. Dobara try karein."}), 500
    finally:
        conn.close()


@app.route("/api/overview")
def overview():
    day = request.args.get("date", "").strip() or today_ist().isoformat()
    conn = get_conn()
    try:
        cur = conn.cursor()
        classes = _fetchall_dicts(
            cur, "SELECT standard, COUNT(*) AS students FROM students GROUP BY standard"
        )
        lectures = _fetchall_dicts(
            cur,
            """
            SELECT s.standard, s.batch, a.lecture,
                   SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present,
                   SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent,
                   SUM(CASE WHEN a.status = 'Leave' THEN 1 ELSE 0 END) AS on_leave,
                   MAX(a.marked_by) AS marked_by,
                   MAX(a.marked_at) AS marked_at
            FROM attendance a JOIN students s ON s.id = a.student_id
            WHERE a.att_date = ?
            GROUP BY s.standard, s.batch, a.lecture
            ORDER BY MAX(a.marked_at) DESC
            """,
            (day,),
        )
        absentees = _fetchall_dicts(
            cur,
            """
            SELECT s.roll_no, s.name, s.standard, s.batch, s.parent_phone, a.lecture
            FROM attendance a JOIN students s ON s.id = a.student_id
            WHERE a.att_date = ? AND a.status = 'Absent'
            ORDER BY s.standard, s.batch, s.name
            """,
            (day,),
        )
    finally:
        conn.close()
    order = {name: i for i, name in enumerate(DEFAULT_STANDARDS)}
    classes.sort(key=lambda r: order.get(r["standard"], 99))
    return jsonify({"date": day, "classes": classes, "lectures": lectures, "absentees": absentees})


@app.route("/api/attendance", methods=["GET"])
def get_attendance():
    standard = request.args.get("standard", DEFAULT_STANDARDS[0]).strip()
    batch = request.args.get("batch", "All").strip()
    att_date = request.args.get("date", today_ist().isoformat()).strip()
    lecture = request.args.get("lecture", "General").strip() or "General"

    conditions = ["s.standard = ?"]
    params = [att_date, lecture, standard]
    if batch and batch != "All":
        conditions.append("s.batch = ?")
        params.append(batch)

    order = (
        "ORDER BY CASE WHEN s.roll_no ~ '^[0-9]+$' THEN CAST(s.roll_no AS INTEGER) ELSE 999999 END, s.roll_no, s.name"
        if USE_POSTGRES
        else "ORDER BY CAST(s.roll_no AS INTEGER), s.roll_no, s.name"
    )
    query = f"""
        SELECT
            s.id AS student_id,
            s.roll_no,
            s.name,
            s.standard,
            s.batch,
            s.parent_phone,
            COALESCE(a.status, 'Present') AS status,
            CASE WHEN a.id IS NOT NULL THEN 1 ELSE 0 END AS is_saved
        FROM students s
        LEFT JOIN attendance a
            ON a.student_id = s.id AND a.att_date = ? AND a.lecture = ?
        WHERE {' AND '.join(conditions)}
        {order}
    """

    conn = get_conn()
    try:
        cur = conn.cursor()
        rows = _fetchall_dicts(cur, query, params)
        if session["role"] != "admin":
            for row in rows:
                row.pop("parent_phone", None)
        return jsonify(rows)
    finally:
        conn.close()


@app.route("/api/attendance", methods=["POST"])
def save_attendance():
    data = request.get_json(silent=True) or {}
    att_date = str(data.get("date", "")).strip()
    lecture = str(data.get("lecture", "General")).strip() or "General"
    records = data.get("records", [])

    try:
        date.fromisoformat(att_date)
    except ValueError:
        return jsonify({"error": "Date YYYY-MM-DD format me honi chahiye."}), 400

    if not records:
        return jsonify({"error": "Save karne ke liye koi student record nahi hai."}), 400

    counts = {"Present": 0, "Absent": 0, "Leave": 0}
    conn = get_conn()
    try:
        cur = conn.cursor()
        for rec in records:
            sid = int(rec["student_id"])
            status = rec.get("status", "Present")
            if status not in counts:
                status = "Present"
            counts[status] += 1
            _exec(
                cur,
                """
                INSERT INTO attendance (student_id, att_date, lecture, status, marked_by, marked_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(student_id, att_date, lecture)
                DO UPDATE SET status = excluded.status,
                              marked_by = excluded.marked_by,
                              marked_at = excluded.marked_at
                """,
                (sid, att_date, lecture, status, session["role"], datetime.now(IST).strftime("%Y-%m-%d %H:%M")),
            )
        conn.commit()
        return jsonify({"message": "Attendance saved!", "counts": counts})
    except Exception as exc:
        conn.rollback()
        return jsonify({"error": f"Failed to save: {exc}"}), 500
    finally:
        conn.close()


def _query_report_rows(standard, batch, month):
    conditions = []
    params = []

    join_cond = "a.student_id = s.id"
    if month:
        join_cond += " AND a.att_date LIKE ?"
        params.append(f"{month}%")

    if standard and standard != "All":
        conditions.append("s.standard = ?")
        params.append(standard)
    if batch and batch != "All":
        conditions.append("s.batch = ?")
        params.append(batch)

    where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    order = (
        "ORDER BY s.standard, s.batch, CASE WHEN s.roll_no ~ '^[0-9]+$' THEN CAST(s.roll_no AS INTEGER) ELSE 999999 END, s.roll_no"
        if USE_POSTGRES
        else "ORDER BY s.standard, s.batch, CAST(s.roll_no AS INTEGER), s.roll_no"
    )
    query = f"""
        SELECT
            s.roll_no,
            s.name,
            s.standard,
            s.batch,
            COUNT(a.id) AS total_lectures,
            SUM(CASE WHEN a.status = 'Present' THEN 1 ELSE 0 END) AS present,
            SUM(CASE WHEN a.status = 'Absent' THEN 1 ELSE 0 END) AS absent,
            SUM(CASE WHEN a.status = 'Leave' THEN 1 ELSE 0 END) AS leave_count
        FROM students s
        LEFT JOIN attendance a ON {join_cond}
        {where_clause}
        GROUP BY s.id, s.roll_no, s.name, s.standard, s.batch
        {order}
    """

    conn = get_conn()
    try:
        cur = conn.cursor()
        raw = _fetchall_dicts(cur, query, params)
    finally:
        conn.close()

    results = []
    for row in raw:
        total = int(row["total_lectures"] or 0)
        present = int(row["present"] or 0)
        absent = int(row["absent"] or 0)
        leave_cnt = int(row["leave_count"] or 0)
        pct = round((present / total) * 100, 1) if total > 0 else 0.0
        results.append(
            {
                "roll_no": row["roll_no"],
                "name": row["name"],
                "standard": row["standard"],
                "batch": row["batch"],
                "total_lectures": total,
                "present": present,
                "absent": absent,
                "leave": leave_cnt,
                "percentage": pct,
            }
        )
    return results


@app.route("/api/reports", methods=["GET"])
def get_reports():
    standard = request.args.get("standard", "All").strip()
    batch = request.args.get("batch", "All").strip()
    month = request.args.get("month", "").strip()
    return jsonify(_query_report_rows(standard, batch, month))


@app.route("/api/reports/export", methods=["GET"])
def export_reports_csv():
    standard = request.args.get("standard", "All").strip()
    batch = request.args.get("batch", "All").strip()
    month = request.args.get("month", "").strip()
    rows = _query_report_rows(standard, batch, month)

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["Roll No", "Name", "Standard", "Batch", "Total Lectures", "Present", "Absent", "Leave", "Attendance %"]
    )
    for r in rows:
        writer.writerow(
            [
                csv_safe(r["roll_no"]),
                csv_safe(r["name"]),
                csv_safe(r["standard"]),
                csv_safe(r["batch"]),
                r["total_lectures"],
                r["present"],
                r["absent"],
                r["leave"],
                f"{r['percentage']}%",
            ]
        )

    filename = f"attendance_report_{month or 'all'}.csv"
    return Response(
        output.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True, host="0.0.0.0", port=5000)
