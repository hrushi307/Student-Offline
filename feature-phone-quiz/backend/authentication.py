"""
authentication.py
Role-based authentication, salted PBKDF2-HMAC-SHA256 password verification,
HMAC-SHA256 session tokens, token revocation on logout, demo login,
and verified Forgot Password reset for Teachers and Students.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import time

from database import get_connection, hash_password, verify_password

_RUNTIME_SECRET = secrets.token_hex(32)
_REVOKED_JTIS = set()


def _get_secret_key():
    """Return SECRET_KEY from environment or a process-local runtime key for dev."""
    return os.environ.get("SECRET_KEY") or _RUNTIME_SECRET


def create_session_token(user_dict, expires_in=86400):
    """Create a signed HMAC-SHA256 session token scoped to the authenticated role."""
    role = user_dict.get("role", "teacher")
    payload = {
        "user_id": user_dict["id"],
        "role": role,
        "email": user_dict.get("email", ""),
        "name": user_dict.get("name", ""),
        "jti": secrets.token_hex(12),
        "exp": int(time.time()) + expires_in,
    }
    if role == "teacher":
        payload["teacher_id"] = user_dict["id"]
    else:
        payload["student_id"] = user_dict["id"]

    encoded = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).decode("utf-8")
    sig = hmac.new(_get_secret_key().encode("utf-8"), encoded.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{encoded}.{sig}"


def verify_session_token(token, required_role=None):
    """Validate signature, revocation status, expiration, and optional role."""
    if not token or "." not in token:
        return None
    try:
        encoded, sig = token.split(".", 1)
        expected = hmac.new(_get_secret_key().encode("utf-8"), encoded.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        payload = json.loads(base64.urlsafe_b64decode(encoded.encode("utf-8")).decode("utf-8"))
        if payload.get("exp", 0) < int(time.time()):
            return None
        if payload.get("jti") in _REVOKED_JTIS:
            return None
        role = payload.get("role")
        if role not in ("teacher", "student"):
            return None
        if required_role and role != required_role:
            return None
        return payload
    except Exception:
        return None


def revoke_session_token(token):
    """Revoke a session token on logout so it cannot be reused."""
    payload = verify_session_token(token)
    if payload and payload.get("jti"):
        _REVOKED_JTIS.add(payload["jti"])
        return True
    return False


def _sanitize_teacher(row):
    return {
        "id": row["id"],
        "role": "teacher",
        "name": row["name"],
        "email": row["email"],
        "username": row["email"],
        "school_name": row["school_name"],
        "created_at": row["created_at"],
    }


def _sanitize_student(row):
    return {
        "id": row["id"],
        "role": "student",
        "name": row["name"],
        "email": row["email"],
        "username": row["username"] or row["email"] or row["phone_number"],
        "phone_number": row["phone_number"],
        "grade": row["grade"],
        "village": row["village"],
        "created_at": row["created_at"],
    }


def authenticate_user(identifier, password, role, db_path=None):
    """
    Authenticate a Teacher or Student by email/username/phone and hashed password.
    Returns sanitized user profile dict on success, or None on invalid credentials.
    """
    clean_id = (identifier or "").strip()
    clean_role = (role or "").strip().lower()
    if not clean_id or not password or clean_role not in ("teacher", "student"):
        return None

    conn = get_connection(db_path)
    try:
        if clean_role == "teacher":
            row = conn.execute(
                """
                SELECT id, name, email, password_hash, school_name, created_at
                FROM teachers
                WHERE LOWER(email) = LOWER(?) OR LOWER(name) = LOWER(?)
                LIMIT 1
                """,
                (clean_id, clean_id),
            ).fetchone()
            if not row or not verify_password(password, row["password_hash"]):
                return None
            return _sanitize_teacher(row)

        # Student login accepts email, username, or phone number
        cleaned_phone = "".join(ch for ch in clean_id if ch.isdigit() or ch == "+")
        row = conn.execute(
            """
            SELECT id, name, phone_number, grade, village, email, username, password_hash, created_at
            FROM students
            WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?) OR phone_number = ?
            LIMIT 1
            """,
            (clean_id, clean_id, cleaned_phone or clean_id),
        ).fetchone()
        if not row or not verify_password(password, row["password_hash"]):
            return None
        return _sanitize_student(row)
    finally:
        conn.close()


def get_user_for_token_payload(payload, db_path=None):
    """Fetch fresh sanitized user profile from SQLite for an already-verified token payload."""
    if not payload:
        return None
    role = payload.get("role")
    user_id = payload.get("user_id") or payload.get("teacher_id") or payload.get("student_id")
    if not user_id:
        return None

    conn = get_connection(db_path)
    try:
        if role == "teacher":
            row = conn.execute(
                "SELECT id, name, email, school_name, created_at FROM teachers WHERE id = ?",
                (user_id,),
            ).fetchone()
            return _sanitize_teacher(row) if row else None
        if role == "student":
            row = conn.execute(
                "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students WHERE id = ?",
                (user_id,),
            ).fetchone()
            return _sanitize_student(row) if row else None
        return None
    finally:
        conn.close()


def demo_login(role, db_path=None):
    """Authenticate as the seeded Demo Teacher or Demo Student (Kavita Verma)."""
    clean_role = (role or "").strip().lower()
    if clean_role not in ("teacher", "student"):
        raise ValueError("Role must be 'teacher' or 'student'.")

    conn = get_connection(db_path)
    try:
        if clean_role == "teacher":
            row = conn.execute(
                "SELECT id, name, email, school_name, created_at FROM teachers ORDER BY id ASC LIMIT 1"
            ).fetchone()
            if not row:
                raise ValueError("No demo teacher account found.")
            user = _sanitize_teacher(row)
        else:
            row = conn.execute(
                """
                SELECT id, name, phone_number, grade, village, email, username, created_at
                FROM students
                WHERE phone_number LIKE '%00005'
                LIMIT 1
                """
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT id, name, phone_number, grade, village, email, username, created_at FROM students ORDER BY id ASC LIMIT 1"
                ).fetchone()
            if not row:
                raise ValueError("No demo student account found.")
            user = _sanitize_student(row)
    finally:
        conn.close()

    token = create_session_token(user)
    return {"token": token, "user": user}


def reset_forgotten_password(identifier, role, verification_value, new_password, db_path=None):
    """
    Reset a forgotten password after verifying account identity:
    - Teacher: matches email + school_name
    - Student: matches email/username + phone_number (or last 4 phone digits)
    Stores the new password using PBKDF2-HMAC-SHA256 hashing.
    """
    clean_id = (identifier or "").strip()
    clean_role = (role or "").strip().lower()
    clean_verify = (verification_value or "").strip()
    if clean_role not in ("teacher", "student"):
        raise ValueError("Role must be Teacher or Student.")
    if not clean_id or not clean_verify:
        raise ValueError("Please provide your email/username and verification detail.")
    if not new_password or len(new_password) < 6:
        raise ValueError("New password must be at least 6 characters long.")

    conn = get_connection(db_path)
    try:
        if clean_role == "teacher":
            row = conn.execute(
                "SELECT id, email, school_name FROM teachers WHERE LOWER(email) = LOWER(?)",
                (clean_id,),
            ).fetchone()
            if not row or row["school_name"].strip().lower() != clean_verify.lower():
                raise ValueError("Could not verify teacher email and school name.")
            conn.execute(
                "UPDATE teachers SET password_hash = ? WHERE id = ?",
                (hash_password(new_password), row["id"]),
            )
            conn.commit()
            return {"reset": True, "role": "teacher", "email": row["email"]}

        row = conn.execute(
            """
            SELECT id, name, email, username, phone_number
            FROM students
            WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?) OR phone_number = ?
            LIMIT 1
            """,
            (clean_id, clean_id, clean_id),
        ).fetchone()
        if not row:
            raise ValueError("Student account not found.")

        digits_input = "".join(ch for ch in clean_verify if ch.isdigit())
        digits_stored = "".join(ch for ch in row["phone_number"] if ch.isdigit())
        matches_phone = (
            clean_verify == row["phone_number"]
            or (len(digits_input) >= 4 and digits_stored.endswith(digits_input))
        )
        if not matches_phone:
            raise ValueError("Phone verification did not match our student record.")

        conn.execute(
            "UPDATE students SET password_hash = ? WHERE id = ?",
            (hash_password(new_password), row["id"]),
        )
        conn.commit()
        return {"reset": True, "role": "student", "name": row["name"]}
    finally:
        conn.close()
