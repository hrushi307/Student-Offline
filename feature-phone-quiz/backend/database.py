"""
database.py
Handles SQLite database connection, table creation (all 10 tables),
safe schema migrations, and seeding of realistic fictional demonstration data.
"""

import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

# Default database location inside feature-phone-quiz/instance/quiz.db
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DB_PATH = os.path.join(BASE_DIR, "instance", "quiz.db")


def get_db_path():
    """Return the configured SQLite database file path, falling back to /tmp if read-only."""
    configured = os.environ.get("DATABASE_PATH")
    if configured:
        return configured
    default_dir = os.path.dirname(DEFAULT_DB_PATH)
    try:
        os.makedirs(default_dir, exist_ok=True)
        if os.access(default_dir, os.W_OK):
            if not os.path.exists(DEFAULT_DB_PATH) or os.access(DEFAULT_DB_PATH, os.W_OK):
                return DEFAULT_DB_PATH
    except OSError:
        pass
    return os.path.join("/tmp", "graminsms_quiz.db")


def get_connection(db_path=None):
    """
    Open a SQLite connection with row_factory set to sqlite3.Row
    so columns can be accessed cleanly by name.
    """
    path = db_path or get_db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def hash_password(password, salt=None):
    """Hash a password using PBKDF2-HMAC-SHA256 with a random 16-byte salt."""
    if salt is None:
        salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"{salt}${dk.hex()}"


def verify_password(password, stored_hash):
    """Verify a plaintext password against a stored PBKDF2 salt$hash string."""
    if not stored_hash or "$" not in stored_hash:
        return False
    salt, expected_hex = stored_hash.split("$", 1)
    actual = hash_password(password, salt=salt)
    return secrets.compare_digest(actual, f"{salt}${expected_hex}")


def utc_now_iso(offset_seconds=0):
    """Return an ISO-8601 UTC timestamp string, optionally offset by seconds."""
    dt = datetime.now(timezone.utc) + timedelta(seconds=offset_seconds)
    return dt.replace(microsecond=0).isoformat()


def init_db(db_path=None, seed_demo=True):
    """
    Create all 10 relational SQLite tables if they do not exist.
    Safely migrate existing tables and optionally seed the fictional demo dataset.
    """
    conn = get_connection(db_path)
    try:
        cursor = conn.cursor()

        # 1. Teachers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS teachers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                school_name TEXT NOT NULL DEFAULT 'Gramin Vidyalaya',
                created_at TEXT NOT NULL
            );
        """)

        # 2. Students table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                phone_number TEXT UNIQUE NOT NULL,
                grade TEXT NOT NULL DEFAULT 'Grade 8',
                village TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                username TEXT NOT NULL DEFAULT '',
                password_hash TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
        """)

        # 3. Quizzes table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS quizzes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                subject TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT 'Medium',
                duration_minutes INTEGER NOT NULL DEFAULT 15,
                description TEXT DEFAULT '',
                deadline TEXT NOT NULL,
                total_marks INTEGER NOT NULL DEFAULT 0,
                status TEXT NOT NULL DEFAULT 'Active',
                generation_source TEXT NOT NULL DEFAULT 'manual',
                source_filename TEXT NOT NULL DEFAULT '',
                share_token TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (teacher_id) REFERENCES teachers(id) ON DELETE CASCADE
            );
        """)

        # 4. Questions table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER NOT NULL,
                question_order INTEGER NOT NULL,
                question_text TEXT NOT NULL,
                option_a TEXT NOT NULL,
                option_b TEXT NOT NULL,
                option_c TEXT NOT NULL,
                option_d TEXT NOT NULL,
                correct_option TEXT NOT NULL CHECK (correct_option IN ('A', 'B', 'C', 'D')),
                question_type TEXT NOT NULL DEFAULT 'MCQ',
                explanation TEXT NOT NULL DEFAULT '',
                marks INTEGER NOT NULL DEFAULT 1,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE
            );
        """)

        # 5. Quiz Assignments table (links quizzes to selected students)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS quiz_assignments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'Assigned',
                current_question_order INTEGER NOT NULL DEFAULT 0,
                started_at TEXT,
                completed_at TEXT,
                assigned_at TEXT NOT NULL,
                UNIQUE (quiz_id, student_id),
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );
        """)

        # 6. Student Answers table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS student_answers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id INTEGER NOT NULL,
                quiz_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                question_id INTEGER NOT NULL,
                selected_option TEXT NOT NULL,
                is_correct INTEGER NOT NULL DEFAULT 0,
                marks_awarded INTEGER NOT NULL DEFAULT 0,
                is_late INTEGER NOT NULL DEFAULT 0,
                answered_at TEXT NOT NULL,
                UNIQUE (assignment_id, question_id),
                FOREIGN KEY (assignment_id) REFERENCES quiz_assignments(id) ON DELETE CASCADE,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
                FOREIGN KEY (question_id) REFERENCES questions(id) ON DELETE CASCADE
            );
        """)

        # 7. Results table (computed summary per student assignment)
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                assignment_id INTEGER UNIQUE NOT NULL,
                quiz_id INTEGER NOT NULL,
                student_id INTEGER NOT NULL,
                total_questions INTEGER NOT NULL DEFAULT 0,
                correct_answers INTEGER NOT NULL DEFAULT 0,
                incorrect_answers INTEGER NOT NULL DEFAULT 0,
                total_score INTEGER NOT NULL DEFAULT 0,
                max_score INTEGER NOT NULL DEFAULT 0,
                percentage REAL NOT NULL DEFAULT 0.0,
                response_status TEXT NOT NULL DEFAULT 'Assigned',
                updated_at TEXT NOT NULL,
                FOREIGN KEY (assignment_id) REFERENCES quiz_assignments(id) ON DELETE CASCADE,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE CASCADE,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE
            );
        """)

        # 8. Simulated SMS Logs table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sms_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER,
                student_id INTEGER,
                student_name TEXT NOT NULL DEFAULT '',
                phone_number TEXT NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('OUTBOUND', 'INBOUND')),
                message_text TEXT NOT NULL,
                char_count INTEGER NOT NULL,
                delivery_status TEXT NOT NULL CHECK (
                    delivery_status IN ('Pending', 'Delivered', 'Delayed', 'Failed', 'Retried', 'Retry Failed', 'Delayed / Failed', 'Received')
                ),
                delay_ms INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                attempt_number INTEGER NOT NULL DEFAULT 1,
                gateway_label TEXT NOT NULL DEFAULT 'SIMULATED SMS GATEWAY',
                error_type TEXT NOT NULL DEFAULT '',
                error_reason TEXT DEFAULT '',
                is_test_log INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE SET NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE SET NULL
            );
        """)

        # 9. Uploaded Study Materials table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS uploaded_materials (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                teacher_id INTEGER NOT NULL,
                quiz_id INTEGER,
                original_filename TEXT NOT NULL,
                saved_filename TEXT NOT NULL,
                file_type TEXT NOT NULL,
                file_size_bytes INTEGER NOT NULL,
                extracted_char_count INTEGER NOT NULL DEFAULT 0,
                extraction_method TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (teacher_id) REFERENCES teachers(id) ON DELETE CASCADE,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE SET NULL
            );
        """)

        # 10. Email Delivery & Preview Logs table
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS email_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER,
                student_id INTEGER,
                recipient_email TEXT NOT NULL,
                subject TEXT NOT NULL,
                body_preview TEXT NOT NULL,
                delivery_status TEXT NOT NULL,
                provider_label TEXT NOT NULL,
                error_reason TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE SET NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE SET NULL
            );
        """)

        conn.commit()

        # Backward-compatible schema migrations for existing quiz.db instances
        _ensure_column(conn, "students", "email", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "students", "username", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "students", "password_hash", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "quizzes", "topic", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "quizzes", "difficulty", "TEXT NOT NULL DEFAULT 'Medium'")
        _ensure_column(conn, "quizzes", "duration_minutes", "INTEGER NOT NULL DEFAULT 15")
        _ensure_column(conn, "quizzes", "generation_source", "TEXT NOT NULL DEFAULT 'manual'")
        _ensure_column(conn, "quizzes", "source_filename", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "quizzes", "share_token", "TEXT NOT NULL DEFAULT ''")
        _ensure_column(conn, "questions", "question_type", "TEXT NOT NULL DEFAULT 'MCQ'")
        _ensure_column(conn, "questions", "explanation", "TEXT NOT NULL DEFAULT ''")

        _migrate_sms_logs_if_needed(conn)
        _backfill_existing_records(conn)

        if seed_demo:
            seed_demo_data(conn)
    finally:
        conn.close()


def _ensure_column(conn, table_name, column_name, column_def):
    """Safely add a column to an existing SQLite table if it is missing."""
    cols = [row["name"] for row in conn.execute(f"PRAGMA table_info({table_name});").fetchall()]
    if column_name not in cols:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {column_def};")
        conn.commit()


def _migrate_sms_logs_if_needed(conn):
    """
    Upgrade legacy sms_logs table in place if it lacks the expanded
    error-testing columns or 'Delayed / Failed' CHECK status.
    """
    row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='sms_logs';"
    ).fetchone()
    if not row or not row["sql"]:
        return
    ddl = row["sql"]
    if "Delayed / Failed" in ddl and "error_type" in ddl and "is_test_log" in ddl:
        return

    _ensure_column(conn, "sms_logs", "student_name", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "sms_logs", "attempt_number", "INTEGER NOT NULL DEFAULT 1")
    _ensure_column(conn, "sms_logs", "error_type", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(conn, "sms_logs", "is_test_log", "INTEGER NOT NULL DEFAULT 0")

    conn.execute("PRAGMA foreign_keys = OFF;")
    try:
        conn.execute("""
            CREATE TABLE sms_logs_new (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quiz_id INTEGER,
                student_id INTEGER,
                student_name TEXT NOT NULL DEFAULT '',
                phone_number TEXT NOT NULL,
                direction TEXT NOT NULL CHECK (direction IN ('OUTBOUND', 'INBOUND')),
                message_text TEXT NOT NULL,
                char_count INTEGER NOT NULL,
                delivery_status TEXT NOT NULL CHECK (
                    delivery_status IN ('Pending', 'Delivered', 'Delayed', 'Failed', 'Retried', 'Retry Failed', 'Delayed / Failed', 'Received')
                ),
                delay_ms INTEGER NOT NULL DEFAULT 0,
                retry_count INTEGER NOT NULL DEFAULT 0,
                attempt_number INTEGER NOT NULL DEFAULT 1,
                gateway_label TEXT NOT NULL DEFAULT 'SIMULATED SMS GATEWAY',
                error_type TEXT NOT NULL DEFAULT '',
                error_reason TEXT DEFAULT '',
                is_test_log INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                FOREIGN KEY (quiz_id) REFERENCES quizzes(id) ON DELETE SET NULL,
                FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE SET NULL
            );
        """)
        conn.execute("""
            INSERT INTO sms_logs_new (
                id, quiz_id, student_id, student_name, phone_number, direction,
                message_text, char_count, delivery_status, delay_ms, retry_count,
                attempt_number, gateway_label, error_type, error_reason, is_test_log, created_at
            )
            SELECT
                id, quiz_id, student_id, COALESCE(student_name, ''), phone_number, direction,
                message_text, char_count, delivery_status, delay_ms, retry_count,
                COALESCE(attempt_number, retry_count + 1), gateway_label,
                COALESCE(error_type, ''), COALESCE(error_reason, ''), COALESCE(is_test_log, 0), created_at
            FROM sms_logs;
        """)
        conn.execute("DROP TABLE sms_logs;")
        conn.execute("ALTER TABLE sms_logs_new RENAME TO sms_logs;")
        conn.commit()
    finally:
        conn.execute("PRAGMA foreign_keys = ON;")


def _default_username(name, stu_id):
    slug = re.sub(r"[^a-z0-9]+", ".", (name or "student").strip().lower()).strip(".")
    return f"{slug or 'student'}" if stu_id <= 5 else f"{slug or 'student'}.{stu_id}"


def _backfill_existing_records(conn):
    """Populate share_token, student usernames, and hashed student demo passwords if empty."""
    quizzes = conn.execute("SELECT id, share_token FROM quizzes WHERE share_token = '' OR share_token IS NULL").fetchall()
    for q in quizzes:
        conn.execute("UPDATE quizzes SET share_token = ? WHERE id = ?", (secrets.token_urlsafe(12), q["id"]))

    demo_emails = {
        "+919876500001": "asha.devi@demo.graminsms.edu",
        "+919876500002": "ravi.kumar@demo.graminsms.edu",
        "+919876500003": "meena.kumari@demo.graminsms.edu",
        "+919876500004": "suresh.patel@demo.graminsms.edu",
        "+919876500005": "kavita.verma@demo.graminsms.edu",
    }
    for phone, email in demo_emails.items():
        conn.execute(
            "UPDATE students SET email = ? WHERE phone_number = ? AND (email = '' OR email IS NULL)",
            (email, phone),
        )

    students = conn.execute("SELECT id, name, username, password_hash FROM students").fetchall()
    for stu in students:
        if not stu["username"]:
            uname = _default_username(stu["name"], stu["id"])
            conn.execute("UPDATE students SET username = ? WHERE id = ?", (uname, stu["id"]))
        if not stu["password_hash"]:
            conn.execute(
                "UPDATE students SET password_hash = ? WHERE id = ?",
                (hash_password("demo1234"), stu["id"]),
            )

    conn.execute("""
        UPDATE sms_logs
        SET student_name = COALESCE((SELECT s.name FROM students s WHERE s.id = sms_logs.student_id), '')
        WHERE student_name = '' AND student_id IS NOT NULL;
    """)
    conn.commit()


def seed_demo_data(conn):
    """
    Seed fictional demo data if the teachers table is empty.
    Includes 1 teacher, 5 fictional students (with hashed login passwords),
    1 5-question quiz, assignments, realistic SMS delivery logs, and sample responses.
    """
    existing = conn.execute("SELECT COUNT(*) AS cnt FROM teachers").fetchone()
    if existing["cnt"] > 0:
        return

    now = utc_now_iso()
    deadline = utc_now_iso(offset_seconds=7 * 24 * 3600)

    # Create demo teacher
    teacher_hash = hash_password("demo1234")
    cur = conn.execute(
        """
        INSERT INTO teachers (name, email, password_hash, school_name, created_at)
        VALUES (?, ?, ?, ?, ?)
        """,
        ("Prof. Ananya Sharma", "teacher@graminsms.edu", teacher_hash, "Rampur Public High School", now),
    )
    teacher_id = cur.lastrowid

    # Create 5 fictional students (all using hashed demo1234 password for testing)
    students_seed = [
        ("Asha Devi", "+919876500001", "Grade 8", "Rampur", "asha.devi@demo.graminsms.edu", "asha.devi"),
        ("Ravi Kumar", "+919876500002", "Grade 8", "Sundarpur", "ravi.kumar@demo.graminsms.edu", "ravi.kumar"),
        ("Meena Kumari", "+919876500003", "Grade 8", "Kisanpur", "meena.kumari@demo.graminsms.edu", "meena.kumari"),
        ("Suresh Patel", "+919876500004", "Grade 8", "Devgarh", "suresh.patel@demo.graminsms.edu", "suresh.patel"),
        ("Kavita Verma", "+919876500005", "Grade 8", "Anandpur", "kavita.verma@demo.graminsms.edu", "kavita.verma"),
    ]
    student_ids = []
    for name, phone, grade, village, stu_email, uname in students_seed:
        c = conn.execute(
            """
            INSERT INTO students (name, phone_number, grade, village, email, username, password_hash, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (name, phone, grade, village, stu_email, uname, hash_password("demo1234"), now),
        )
        student_ids.append(c.lastrowid)

    # Create 1 sample 5-question quiz
    cur = conn.execute(
        """
        INSERT INTO quizzes (
            teacher_id, title, subject, topic, difficulty, duration_minutes,
            description, deadline, total_marks, status, generation_source, share_token, created_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            teacher_id,
            "Rural Science & Digital Basics",
            "Science & General Knowledge",
            "Environmental Science",
            "Easy",
            15,
            "5-question revision quiz designed for 160-character SMS delivery on basic keypad phones.",
            deadline,
            5,
            "Active",
            "manual",
            secrets.token_urlsafe(12),
            now,
        ),
    )
    quiz_id = cur.lastrowid

    questions_seed = [
        (1, "Which gas do plants absorb during photosynthesis?", "Oxygen", "Carbon Dioxide", "Nitrogen", "Hydrogen", "B", 1),
        (2, "Which device works without mobile internet for SMS quizzes?", "Smartwatch", "Feature Phone", "Tablet", "VR Headset", "B", 1),
        (3, "What is the boiling point of pure water at sea level?", "50 C", "80 C", "100 C", "120 C", "C", 1),
        (4, "Which renewable energy source uses sunlight panels?", "Coal", "Solar", "Diesel", "Kerosene", "B", 1),
        (5, "What is the maximum length of one standard SMS message?", "80 chars", "120 chars", "160 chars", "500 chars", "C", 1),
    ]
    question_ids = []
    for order_num, q_text, a, b, c_opt, d, correct, marks in questions_seed:
        c = conn.execute(
            """
            INSERT INTO questions (quiz_id, question_order, question_text, option_a, option_b, option_c, option_d, correct_option, marks)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (quiz_id, order_num, q_text, a, b, c_opt, d, correct, marks),
        )
        question_ids.append(c.lastrowid)

    assignment_configs = [
        (student_ids[0], "Completed", 5, utc_now_iso(-3600), utc_now_iso(-3200)),
        (student_ids[1], "Completed", 5, utc_now_iso(-3400), utc_now_iso(-2900)),
        (student_ids[2], "Completed", 5, utc_now_iso(-3000), utc_now_iso(-2400)),
        (student_ids[3], "No Response", 0, None, None),
        (student_ids[4], "Assigned", 0, None, None),
    ]
    assignment_ids = []
    for stu_id, status, q_order, started_at, completed_at in assignment_configs:
        c = conn.execute(
            """
            INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, completed_at, assigned_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (quiz_id, stu_id, status, q_order, started_at, completed_at, utc_now_iso(-3800)),
        )
        assignment_ids.append(c.lastrowid)

    # Helper to add SMS logs (all strictly <= 160 chars)
    def add_sms(stu_id, stu_name, phone, direction, msg, status, delay_ms=0, retry_count=0, err="", offset=-3700):
        trimmed = msg[:160]
        conn.execute(
            """
            INSERT INTO sms_logs (
                quiz_id, student_id, student_name, phone_number, direction, message_text, char_count,
                delivery_status, delay_ms, retry_count, attempt_number, gateway_label, error_type, error_reason, is_test_log, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SIMULATED SMS GATEWAY', '', ?, 0, ?)
            """,
            (quiz_id, stu_id, stu_name, phone, direction, trimmed, len(trimmed), status, delay_ms, retry_count, retry_count + 1, err, utc_now_iso(offset)),
        )

    # Seed answers & SMS logs for Asha (4/5)
    asha_answers = ["B", "B", "C", "B", "A"]
    add_sms(student_ids[0], students_seed[0][0], students_seed[0][1], "OUTBOUND", "You have received a new quiz. Reply START to begin.", "Delivered", 45, 0, "", -3750)
    add_sms(student_ids[0], students_seed[0][0], students_seed[0][1], "INBOUND", "START", "Received", 0, 0, "", -3600)
    for idx, ans in enumerate(asha_answers):
        correct_opt = questions_seed[idx][6]
        is_ok = 1 if ans == correct_opt else 0
        conn.execute(
            """
            INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (assignment_ids[0], quiz_id, student_ids[0], question_ids[idx], ans, is_ok, is_ok, utc_now_iso(-3550 + idx * 60)),
        )
        q = questions_seed[idx]
        q_sms = f"Q{idx+1}/5: {q[2]} A){q[3]} B){q[4]} C){q[5]} D){q[6]}"[:160]
        add_sms(student_ids[0], students_seed[0][0], students_seed[0][1], "OUTBOUND", q_sms, "Delivered", 60, 0, "", -3580 + idx * 60)
        add_sms(student_ids[0], students_seed[0][0], students_seed[0][1], "INBOUND", ans, "Received", 0, 0, "", -3550 + idx * 60)
    add_sms(student_ids[0], students_seed[0][0], students_seed[0][1], "OUTBOUND", "Quiz completed. Your score is available. Score: 4/5 (80%)", "Delivered", 50, 0, "", -3200)

    # Seed answers & SMS logs for Ravi (5/5, experienced random delay)
    ravi_answers = ["B", "B", "C", "B", "C"]
    add_sms(student_ids[1], students_seed[1][0], students_seed[1][1], "OUTBOUND", "You have received a new quiz. Reply START to begin.", "Delivered", 1420, 0, "Simulated rural tower congestion delay", -3740)
    add_sms(student_ids[1], students_seed[1][0], students_seed[1][1], "INBOUND", "START", "Received", 0, 0, "", -3400)
    for idx, ans in enumerate(ravi_answers):
        conn.execute(
            """
            INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at)
            VALUES (?, ?, ?, ?, ?, 1, 1, 0, ?)
            """,
            (assignment_ids[1], quiz_id, student_ids[1], question_ids[idx], ans, utc_now_iso(-3350 + idx * 70)),
        )
        q = questions_seed[idx]
        q_sms = f"Q{idx+1}/5: {q[2]} A){q[3]} B){q[4]} C){q[5]} D){q[6]}"[:160]
        add_sms(student_ids[1], students_seed[1][0], students_seed[1][1], "OUTBOUND", q_sms, "Delivered", 890 if idx % 2 == 0 else 110, 0, "", -3380 + idx * 70)
        add_sms(student_ids[1], students_seed[1][0], students_seed[1][1], "INBOUND", ans, "Received", 0, 0, "", -3350 + idx * 70)
    add_sms(student_ids[1], students_seed[1][0], students_seed[1][1], "OUTBOUND", "Quiz completed. Your score is available. Score: 5/5 (100%)", "Delivered", 120, 0, "", -2900)

    # Seed answers & SMS logs for Meena (3/5, 1 failed delivery recovered after 1 retry)
    meena_answers = ["B", "A", "C", "A", "C"]
    add_sms(student_ids[2], students_seed[2][0], students_seed[2][1], "OUTBOUND", "You have received a new quiz. Reply START to begin.", "Retried", 1650, 1, "Initial timeout; delivered on 1 retry", -3730)
    add_sms(student_ids[2], students_seed[2][0], students_seed[2][1], "INBOUND", "START", "Received", 0, 0, "", -3000)
    for idx, ans in enumerate(meena_answers):
        correct_opt = questions_seed[idx][6]
        is_ok = 1 if ans == correct_opt else 0
        conn.execute(
            """
            INSERT INTO student_answers (assignment_id, quiz_id, student_id, question_id, selected_option, is_correct, marks_awarded, is_late, answered_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (assignment_ids[2], quiz_id, student_ids[2], question_ids[idx], ans, is_ok, is_ok, utc_now_iso(-2950 + idx * 80)),
        )
        q = questions_seed[idx]
        q_sms = f"Q{idx+1}/5: {q[2]} A){q[3]} B){q[4]} C){q[5]} D){q[6]}"[:160]
        st = "Retried" if idx == 2 else "Delivered"
        rc = 1 if idx == 2 else 0
        err = "Weak signal burst; recovered on 1 retry" if idx == 2 else ""
        add_sms(student_ids[2], students_seed[2][0], students_seed[2][1], "OUTBOUND", q_sms, st, 980 if idx == 2 else 95, rc, err, -2980 + idx * 80)
        add_sms(student_ids[2], students_seed[2][0], students_seed[2][1], "INBOUND", ans, "Received", 0, 0, "", -2950 + idx * 80)
    add_sms(student_ids[2], students_seed[2][0], students_seed[2][1], "OUTBOUND", "Quiz completed. Your score is available. Score: 3/5 (60%)", "Delivered", 140, 0, "", -2400)

    # Suresh Patel: Non-responder + Retry Failed delivery record
    add_sms(
        student_ids[3],
        students_seed[3][0],
        students_seed[3][1],
        "OUTBOUND",
        "You have received a new quiz. Reply START to begin.",
        "Retry Failed",
        2150,
        1,
        "Simulated rural tower offline; failed after 1 retry",
        -3720,
    )

    # Kavita Verma: Invite delivered cleanly, ready for live student simulator walkthrough
    add_sms(
        student_ids[4],
        students_seed[4][0],
        students_seed[4][1],
        "OUTBOUND",
        "You have received a new quiz. Reply START to begin.",
        "Delivered",
        75,
        0,
        "",
        -3710,
    )

    # Populate results table for all 5 assignments
    results_seed = [
        (assignment_ids[0], quiz_id, student_ids[0], 5, 4, 1, 4, 5, 80.0, "Completed"),
        (assignment_ids[1], quiz_id, student_ids[1], 5, 5, 0, 5, 5, 100.0, "Completed"),
        (assignment_ids[2], quiz_id, student_ids[2], 5, 3, 2, 3, 5, 60.0, "Completed"),
        (assignment_ids[3], quiz_id, student_ids[3], 5, 0, 0, 0, 5, 0.0, "No Response"),
        (assignment_ids[4], quiz_id, student_ids[4], 5, 0, 0, 0, 5, 0.0, "Assigned"),
    ]
    for r in results_seed:
        conn.execute(
            """
            INSERT INTO results (assignment_id, quiz_id, student_id, total_questions, correct_answers, incorrect_answers, total_score, max_score, percentage, response_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (*r, now),
        )

    conn.commit()


def reset_demo_data(db_path=None):
    """Wipe all data tables and re-seed the deterministic hackathon demo scenario."""
    conn = get_connection(db_path)
    try:
        for tbl in [
            "email_logs",
            "uploaded_materials",
            "sms_logs",
            "results",
            "student_answers",
            "quiz_assignments",
            "questions",
            "quizzes",
            "students",
            "teachers",
        ]:
            conn.execute(f"DELETE FROM {tbl};")
        conn.commit()
        seed_demo_data(conn)
    finally:
        conn.close()

