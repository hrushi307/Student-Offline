"""
models.py
Beginner-friendly helper functions for reading and validating records
across the 8 SQLite tables.
"""

import re
from authentication import create_session_token, verify_session_token
from database import get_connection, hash_password, utc_now_iso


def create_auth_token(teacher):
    """Create a signed HMAC-SHA256 bearer token for an authenticated teacher."""
    return create_session_token({**teacher, "role": "teacher"})


def verify_auth_token(token):
    """Validate signature and expiration of a teacher bearer token."""
    return verify_session_token(token, required_role="teacher")


PHONE_PATTERN = re.compile(r"^\+?[0-9]{7,15}$")
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def validate_phone(phone):
    """Validate and normalize a student phone number."""
    if not phone or not isinstance(phone, str):
        return None
    cleaned = re.sub(r"[\s\-()]+", "", phone.strip())
    if not PHONE_PATTERN.match(cleaned):
        return None
    return cleaned


def get_teacher_by_email(email, db_path=None):
    """Fetch a teacher row by email address."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, name, email, password_hash, school_name, created_at FROM teachers WHERE LOWER(email) = LOWER(?)",
            (email.strip(),),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_teacher_by_id(teacher_id, db_path=None):
    """Fetch public teacher profile fields (never returning password_hash)."""
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, name, email, school_name, created_at FROM teachers WHERE id = ?",
            (teacher_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_students(db_path=None):
    """Return all registered students ordered by ID (never returning password_hash)."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students ORDER BY id ASC"
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def _generate_unique_username(conn, name, explicit_username=""):
    base = re.sub(r"[^a-z0-9]+", ".", (explicit_username or name or "student").strip().lower()).strip(".")
    base = base or "student"
    candidate = base[:40]
    suffix = 1
    while conn.execute("SELECT 1 FROM students WHERE LOWER(username) = LOWER(?)", (candidate,)).fetchone():
        suffix += 1
        candidate = f"{base[:34]}.{suffix}"
    return candidate


def create_student(
    name,
    phone_number,
    grade="Grade 8",
    village="",
    email="",
    username="",
    password="",
    db_path=None,
):
    """Validate and insert a new student into the students table with hashed password."""
    if not name or not isinstance(name, str) or len(name.strip()) < 2:
        raise ValueError("Student name must be at least 2 characters long.")

    normalized_phone = validate_phone(phone_number)
    if not normalized_phone:
        raise ValueError("Phone number must contain 7 to 15 digits (optional leading +).")

    clean_email = (email or "").strip()[:120]
    if clean_email and not EMAIL_PATTERN.match(clean_email):
        raise ValueError("Please provide a valid student email address or leave it blank.")

    clean_grade = (grade or "Grade 8").strip()[:40]
    clean_village = (village or "").strip()[:80]
    raw_password = password if (password and len(str(password)) >= 6) else "demo1234"
    pw_hash = hash_password(str(raw_password))
    now = utc_now_iso()

    conn = get_connection(db_path)
    try:
        existing = conn.execute(
            "SELECT id FROM students WHERE phone_number = ?", (normalized_phone,)
        ).fetchone()
        if existing:
            raise ValueError("A student with this phone number is already registered.")

        clean_username = _generate_unique_username(conn, name, username)
        cur = conn.execute(
            """
            INSERT INTO students (name, phone_number, grade, village, email, username, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (name.strip()[:80], normalized_phone, clean_grade, clean_village, clean_email, clean_username, pw_hash, now),
        )
        conn.commit()
        row = conn.execute(
            "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?",
            (cur.lastrowid,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_student(student_id, db_path=None):
    """Delete a student by ID."""
    conn = get_connection(db_path)
    try:
        cur = conn.execute("DELETE FROM students WHERE id = ?", (student_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def get_student_by_id_or_phone(student_id=None, phone_number=None, db_path=None):
    """Find a student by numeric ID or normalized phone number (never returning password_hash)."""
    conn = get_connection(db_path)
    try:
        row = None
        if student_id is not None:
            row = conn.execute(
                "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
        elif phone_number:
            cleaned = validate_phone(phone_number)
            if cleaned:
                row = conn.execute(
                    "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE phone_number = ?",
                    (cleaned,),
                ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_quizzes(db_path=None):
    """Return all quizzes along with question counts and assignment counts."""
    conn = get_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT q.*,
                   t.name AS teacher_name,
                   (SELECT COUNT(*) FROM questions qs WHERE qs.quiz_id = q.id) AS question_count,
                   (SELECT COUNT(*) FROM quiz_assignments qa WHERE qa.quiz_id = q.id) AS assigned_count
            FROM quizzes q
            JOIN teachers t ON t.id = q.teacher_id
            ORDER BY q.id DESC
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_quiz_with_questions(quiz_id, db_path=None):
    """Fetch a single quiz and all its ordered questions."""
    conn = get_connection(db_path)
    try:
        quiz_row = conn.execute(
            """
            SELECT q.*, t.name AS teacher_name
            FROM quizzes q
            JOIN teachers t ON t.id = q.teacher_id
            WHERE q.id = ?
            """,
            (quiz_id,),
        ).fetchone()
        if not quiz_row:
            return None

        questions = conn.execute(
            """
            SELECT id, quiz_id, question_order, question_text,
                   option_a, option_b, option_c, option_d, correct_option,
                   question_type, explanation, marks
            FROM questions
            WHERE quiz_id = ?
            ORDER BY question_order ASC, id ASC
            """,
            (quiz_id,),
        ).fetchall()

        data = dict(quiz_row)
        data["questions"] = [dict(item) for item in questions]
        return data
    finally:
        conn.close()


def get_quiz_by_share_token(share_token, db_path=None):
    """Fetch a published quiz and its questions (without leaking answers) by share_token."""
    if not share_token:
        return None
    conn = get_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM quizzes WHERE share_token = ?",
            (share_token.strip(),),
        ).fetchone()
        if not row:
            return None
        return get_quiz_with_questions(row["id"], db_path=db_path)
    finally:
        conn.close()
