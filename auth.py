"""Accounts, roles, quizzes and attempts backed by a small SQLite database.

Roles:
  - admin      : app owner. Creates instructor accounts.
  - instructor : teacher. Creates student accounts and quizzes.
  - student    : takes quizzes and sees their results.
"""

import hashlib
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime

# Path to the SQLite file. Override with the QUIZ_DB_PATH env var if needed.
DB_PATH = os.getenv("QUIZ_DB_PATH", "quiz_app.db")

VALID_ROLES = ("admin", "instructor", "student")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


@contextmanager
def _connect():
    """Yield a SQLite connection and always close it afterwards."""
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
    finally:
        conn.close()


def init_db() -> None:
    """Create the tables if they do not exist yet."""
    with _connect() as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                display_name TEXT,
                created_by TEXT,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS quizzes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT,
                owner TEXT,
                level TEXT,
                data TEXT,
                time_limit_minutes INTEGER,
                deadline TEXT,
                tab_switch_disable INTEGER,
                enabled INTEGER DEFAULT 1,
                created_at TEXT
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER,
                student TEXT,
                answers TEXT,
                score INTEGER,
                total INTEGER,
                created_at TEXT
            )
            """
        )
        # Migrate older databases that don't have the timer/deadline columns.
        existing = [row["name"] for row in conn.execute("PRAGMA table_info(quizzes)").fetchall()]
        if "time_limit_minutes" not in existing:
            conn.execute("ALTER TABLE quizzes ADD COLUMN time_limit_minutes INTEGER")
        if "deadline" not in existing:
            conn.execute("ALTER TABLE quizzes ADD COLUMN deadline TEXT")
        if "tab_switch_disable" not in existing:
            conn.execute("ALTER TABLE quizzes ADD COLUMN tab_switch_disable INTEGER")
        if "enabled" not in existing:
            conn.execute("ALTER TABLE quizzes ADD COLUMN enabled INTEGER DEFAULT 1")
        conn.commit()


# --- passwords ---------------------------------------------------------------

def _hash_password(password: str, salt: str = None) -> str:
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return f"{salt}${digest.hex()}"


def _verify_password(password: str, stored: str) -> bool:
    try:
        salt, expected = stored.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100_000)
    return secrets.compare_digest(digest.hex(), expected)


# --- users -------------------------------------------------------------------

def get_user(username: str):
    username = (username or "").strip().lower()
    with _connect() as conn:
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return dict(row) if row else None


def create_user(username, password, role, display_name=None, created_by=None):
    username = (username or "").strip().lower()
    if not username or not password:
        raise ValueError("Username and password are required.")
    if role not in VALID_ROLES:
        raise ValueError(f"Unknown role: {role}")
    with _connect() as conn:
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash, role, display_name, created_by, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    username,
                    _hash_password(password),
                    role,
                    (display_name or username).strip(),
                    created_by,
                    _now(),
                ),
            )
            conn.commit()
        except sqlite3.IntegrityError:
            raise ValueError(f"Username '{username}' already exists.")
    return get_user(username)


def authenticate(username: str, password: str):
    row = get_user(username)
    if not row:
        return None
    if not _verify_password(password, row["password_hash"]):
        return None
    return row


def list_users(role: str = None, created_by: str = None):
    query = "SELECT id, username, role, display_name, created_by, created_at FROM users"
    params = []
    clauses = []
    if role:
        clauses.append("role = ?")
        params.append(role)
    if created_by:
        clauses.append("created_by = ?")
        params.append(created_by)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY role, display_name"
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]


def delete_user(username: str) -> None:
    """Delete a user.

    Deleting an instructor/admin also deletes the quizzes they own (and all
    attempts on those quizzes). Deleting a student also deletes their attempts.
    """
    username = (username or "").strip().lower()
    with _connect() as conn:
        quiz_ids = [
            row["id"]
            for row in conn.execute(
                "SELECT id FROM quizzes WHERE owner = ?", (username,)
            ).fetchall()
        ]
        for quiz_id in quiz_ids:
            conn.execute("DELETE FROM attempts WHERE quiz_id = ?", (quiz_id,))
        conn.execute("DELETE FROM quizzes WHERE owner = ?", (username,))
        conn.execute("DELETE FROM attempts WHERE student = ?", (username,))
        conn.execute("DELETE FROM users WHERE username = ?", (username,))
        conn.commit()


def count_quizzes_owned_by(username: str) -> int:
    username = (username or "").strip().lower()
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS n FROM quizzes WHERE owner = ?", (username,)
        ).fetchone()
    return row["n"]


def set_password(username: str, new_password: str) -> None:
    username = (username or "").strip().lower()
    with _connect() as conn:
        conn.execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (_hash_password(new_password), username),
        )
        conn.commit()


def count_admins() -> int:
    with _connect() as conn:
        row = conn.execute("SELECT COUNT(*) AS n FROM users WHERE role = 'admin'").fetchone()
    return row["n"]


def ensure_admin() -> bool:
    """Create an admin from env/secrets if none exists and credentials are set."""
    if count_admins() > 0:
        return False
    username = (os.getenv("ADMIN_USERNAME") or "").strip()
    password = (os.getenv("ADMIN_PASSWORD") or "").strip()
    if username and password:
        create_user(username, password, "admin", display_name="Administrator")
        return True
    return False


# --- student account creation from a sheet of names --------------------------

def _slug_username(name: str) -> str:
    slug = "".join(ch.lower() if ch.isalnum() else "." for ch in name).strip(".")
    while ".." in slug:
        slug = slug.replace("..", ".")
    return slug or "student"


def _generate_password() -> str:
    return secrets.token_urlsafe(4)  # ~6 easy-to-share characters


def create_students_from_names(names, created_by=None, default_password=None):
    """Create one student account per name.

    `names` is an iterable of display names (one per line / CSV row).
    Returns a list of dicts: {name, username, password}.
    """
    created = []
    taken = set()
    for raw in names:
        name = str(raw).strip()
        if not name:
            continue
        base = _slug_username(name)
        username = base
        counter = 1
        while username in taken or get_user(username):
            counter += 1
            username = f"{base}{counter}"
        password = default_password or _generate_password()
        try:
            create_user(username, password, "student", display_name=name, created_by=created_by)
        except ValueError:
            continue
        taken.add(username)
        created.append({"name": name, "username": username, "password": password})
    return created


# --- quizzes -----------------------------------------------------------------

def save_quiz(
    title: str,
    owner: str,
    level: str,
    data: dict,
    time_limit_minutes=None,
    deadline=None,
    tab_switch_disable=False,
    enabled=True,
) -> int:
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO quizzes (title, owner, level, data, time_limit_minutes, deadline, tab_switch_disable, enabled, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                title.strip() or "Untitled quiz",
                owner,
                level,
                json.dumps(data),
                int(time_limit_minutes) if time_limit_minutes else None,
                deadline or None,
                1 if tab_switch_disable else 0,
                1 if enabled else 0,
                _now(),
            ),
        )
        conn.commit()
        return cur.lastrowid


def list_quizzes():
    with _connect() as conn:
        rows = conn.execute(
            "SELECT id, title, owner, level, time_limit_minutes, deadline, tab_switch_disable, enabled, created_at "
            "FROM quizzes ORDER BY id DESC"
        ).fetchall()
    return [dict(r) for r in rows]


def get_quiz(quiz_id: int):
    with _connect() as conn:
        row = conn.execute("SELECT * FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
    if not row:
        return None
    return {
        "id": row["id"],
        "title": row["title"],
        "owner": row["owner"],
        "level": row["level"],
        "data": json.loads(row["data"]),
        "time_limit_minutes": row["time_limit_minutes"],
        "deadline": row["deadline"],
        "tab_switch_disable": bool(row["tab_switch_disable"]),
        "enabled": True if row["enabled"] is None else bool(row["enabled"]),
        "created_at": row["created_at"],
    }


def delete_quiz(quiz_id: int) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM attempts WHERE quiz_id = ?", (quiz_id,))
        conn.execute("DELETE FROM quizzes WHERE id = ?", (quiz_id,))
        conn.commit()


_UNSET = object()


def update_quiz(
    quiz_id: int,
    title=None,
    level=None,
    data=None,
    time_limit_minutes=_UNSET,
    deadline=_UNSET,
    tab_switch_disable=_UNSET,
    enabled=_UNSET,
) -> None:
    """Update any of a quiz's title, level, content, timer, deadline or guard."""
    fields = []
    params = []
    if title is not None:
        fields.append("title = ?")
        params.append(title.strip() or "Untitled quiz")
    if level is not None:
        fields.append("level = ?")
        params.append(level)
    if data is not None:
        fields.append("data = ?")
        params.append(json.dumps(data))
    if time_limit_minutes is not _UNSET:
        fields.append("time_limit_minutes = ?")
        params.append(int(time_limit_minutes) if time_limit_minutes else None)
    if deadline is not _UNSET:
        fields.append("deadline = ?")
        params.append(deadline or None)
    if tab_switch_disable is not _UNSET:
        fields.append("tab_switch_disable = ?")
        params.append(1 if tab_switch_disable else 0)
    if enabled is not _UNSET:
        fields.append("enabled = ?")
        params.append(1 if enabled else 0)
    if not fields:
        return
    params.append(quiz_id)
    with _connect() as conn:
        conn.execute(f"UPDATE quizzes SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()


# --- quiz attempts -----------------------------------------------------------

def save_attempt(quiz_id: int, student: str, answers: dict, score: int, total: int) -> None:
    with _connect() as conn:
        conn.execute(
            "INSERT INTO attempts (quiz_id, student, answers, score, total, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (quiz_id, student, json.dumps(answers), score, total, _now()),
        )
        conn.commit()


def list_attempts(quiz_id: int = None, student: str = None):
    query = (
        "SELECT a.id, a.quiz_id, q.title AS quiz_title, a.student, a.score, a.total, a.created_at "
        "FROM attempts a LEFT JOIN quizzes q ON q.id = a.quiz_id"
    )
    params = []
    clauses = []
    if quiz_id is not None:
        clauses.append("a.quiz_id = ?")
        params.append(quiz_id)
    if student:
        clauses.append("a.student = ?")
        params.append(student)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY a.id DESC"
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(r) for r in rows]
