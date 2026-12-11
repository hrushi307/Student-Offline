"""
dev_bridge.py
Lightweight Python standard-library HTTP server bridge.
Mirrors every Flask REST API endpoint in routes.py for environments
without Flask installed, enforcing identical HttpOnly cookie/Bearer auth,
CSRF checks, role isolation, Student Dashboard APIs, and SMS Gateway Testing.
"""

from datetime import datetime, timedelta, timezone
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import sys
from urllib.parse import parse_qs, urlparse

CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

from authentication import (
    authenticate_user,
    create_session_token,
    demo_login,
    get_user_for_token_payload,
    reset_forgotten_password,
    revoke_session_token,
    verify_session_token,
)
from database import get_connection, init_db, reset_demo_data
from email_service import get_email_reports, send_quiz_emails
from error_simulator import list_test_logs, reset_test_logs, simulate_single_sms_case
from file_processor import extract_text_from_file, record_uploaded_material, validate_and_save_upload
from models import (
    create_student,
    delete_student,
    get_quiz_by_share_token,
    get_quiz_with_questions,
    list_quizzes,
    list_students,
)
from question_generator import (
    generate_questions_from_material,
    generate_questions_from_topic,
    regenerate_question_item,
)
from quiz import (
    add_question_to_quiz,
    answer_student_dashboard_question,
    create_quiz,
    create_quiz_with_questions,
    delete_question,
    ensure_quiz_assignments,
    get_student_dashboard_quizzes,
    get_student_inbox,
    process_student_sms,
    publish_quiz,
    send_quiz_to_students,
    start_student_dashboard_quiz,
    submit_web_quiz,
    update_question,
)
from report_generator import generate_csv_report, generate_pdf_report, generate_xlsx_report
from scoring import get_delivery_report, get_results_report

SESSION_COOKIE_NAME = "graminsms_session"


def _default_deadline_iso(days=7):
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _parse_multipart(content_type, body_bytes):
    """Parse multipart/form-data cleanly using pure Python (compatible with Python 3.11+)."""
    m = re.search(r"boundary=([^;\s]+)", content_type or "")
    if not m:
        raise ValueError("Missing multipart boundary.")
    boundary = m.group(1).strip('"').encode("latin-1")
    delimiter = b"--" + boundary
    parts = body_bytes.split(delimiter)

    fields = {}
    files = {}
    for part in parts[1:]:
        if part.startswith(b"--"):
            break
        if part.startswith(b"\r\n"):
            part = part[2:]
        if part.endswith(b"\r\n"):
            part = part[:-2]
        sep = part.find(b"\r\n\r\n")
        if sep == -1:
            continue
        header_raw = part[:sep].decode("utf-8", errors="replace")
        content = part[sep + 4 :]

        disp_match = re.search(r'name="([^"]+)"', header_raw)
        if not disp_match:
            continue
        field_name = disp_match.group(1)
        fn_match = re.search(r'filename="([^"]*)"', header_raw)
        if fn_match:
            files[field_name] = {"filename": fn_match.group(1), "data": content}
        else:
            fields[field_name] = content.decode("utf-8", errors="replace")
    return fields, files


class BackendBridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        pass

    def _is_https(self):
        return (self.headers.get("X-Forwarded-Proto") or "").lower() == "https"

    def _cookie_header_for_token(self, token):
        if self._is_https():
            return (
                f"{SESSION_COOKIE_NAME}={token}; Path=/; Max-Age=86400; "
                "HttpOnly; SameSite=None; Secure; Partitioned"
            )
        return f"{SESSION_COOKIE_NAME}={token}; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax"

    def _clear_cookie_header(self):
        if self._is_https():
            return (
                f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
                "HttpOnly; SameSite=None; Secure; Partitioned"
            )
        return (
            f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
            "HttpOnly; SameSite=Lax"
        )

    def _send_json(self, payload, status=200, extra_headers=None):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if extra_headers:
            for k, v in extra_headers:
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _send_binary(self, payload_bytes, content_type, filename):
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload_bytes)))
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload_bytes)

    def _read_body_bytes(self):
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

    def _read_json(self):
        raw = self._read_body_bytes().decode("utf-8", errors="replace")
        if not raw:
            return {}
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return {}

    def _base_origin(self):
        proto = self.headers.get("X-Forwarded-Proto", "http")
        host = self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "127.0.0.1:3000"
        return f"{proto}://{host}".rstrip("/")

    def _extract_auth_token(self):
        auth = self.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            tok = auth.split(" ", 1)[1].strip()
            if tok:
                return tok, "bearer"
        raw_cookie = self.headers.get("Cookie", "")
        if raw_cookie:
            cookie = SimpleCookie()
            cookie.load(raw_cookie)
            if SESSION_COOKIE_NAME in cookie:
                tok = cookie[SESSION_COOKIE_NAME].value.strip()
                if tok:
                    return tok, "cookie"
        return "", None

    def _passes_csrf_check(self):
        if self.command in ("GET", "HEAD", "OPTIONS"):
            return True
        if self.headers.get("X-Requested-With") == "XMLHttpRequest":
            return True
        origin = self.headers.get("Origin", "")
        if origin:
            origin_host = urlparse(origin).netloc.lower()
            req_host = (self.headers.get("X-Forwarded-Host") or self.headers.get("Host") or "").lower()
            if origin_host and req_host and origin_host == req_host:
                return True
        return False

    def _require_role(self, allowed_roles=None):
        token, source = self._extract_auth_token()
        if not token:
            self._send_json({"error": "Authentication required. Please sign in first."}, 401)
            return None
        if source == "cookie" and not self._passes_csrf_check():
            self._send_json({"error": "Cross-site request blocked."}, 403)
            return None

        payload = verify_session_token(token)
        if not payload:
            self._send_json({"error": "Invalid or expired session. Please sign in again."}, 401)
            return None

        if allowed_roles and payload.get("role") not in allowed_roles:
            self._send_json({"error": "Unauthorized: you do not have permission for this dashboard."}, 403)
            return None

        user = get_user_for_token_payload(payload)
        if not user:
            self._send_json({"error": "User account not found."}, 401)
            return None
        return user

    def _require_teacher(self):
        return self._require_role(("teacher",))

    def _require_student(self):
        return self._require_role(("student",))

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        if path == "/api/health":
            return self._send_json(
                {
                    "status": "ok",
                    "gateway_label": "SIMULATED SMS GATEWAY",
                    "message": "GraminSMS Quiz Python backend is running.",
                }
            )

        if path == "/api/auth/me":
            user = self._require_role(("teacher", "student"))
            if not user:
                return
            return self._send_json(
                {
                    "authenticated": True,
                    "user": user,
                    "role": user["role"],
                    "teacher": user if user["role"] == "teacher" else None,
                    "student": user if user["role"] == "student" else None,
                }
            )

        if path == "/api/dashboard/overview":
            conn = get_connection()
            try:
                total_students = conn.execute("SELECT COUNT(*) AS cnt FROM students").fetchone()["cnt"]
                total_quizzes = conn.execute("SELECT COUNT(*) AS cnt FROM quizzes").fetchone()["cnt"]
                draft_quizzes = conn.execute("SELECT COUNT(*) AS cnt FROM quizzes WHERE status = 'Draft'").fetchone()["cnt"]
                total_messages = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM sms_logs WHERE direction = 'OUTBOUND'"
                ).fetchone()["cnt"]
                total_responses = conn.execute("SELECT COUNT(*) AS cnt FROM student_answers").fetchone()["cnt"]
                completed_assignments = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM quiz_assignments WHERE status = 'Completed'"
                ).fetchone()["cnt"]
                total_emails = conn.execute("SELECT COUNT(*) AS cnt FROM email_logs").fetchone()["cnt"]
            finally:
                conn.close()
            return self._send_json(
                {
                    "total_students": total_students,
                    "total_quizzes": total_quizzes,
                    "draft_quizzes": draft_quizzes,
                    "total_messages_sent": total_messages,
                    "total_responses_received": total_responses,
                    "completed_assignments": completed_assignments,
                    "total_emails_logged": total_emails,
                    "gateway_label": "SIMULATED SMS GATEWAY",
                }
            )

        if path == "/api/students":
            if not self._require_teacher():
                return
            return self._send_json({"students": list_students()})

        if path == "/api/quizzes":
            if not self._require_teacher():
                return
            return self._send_json({"quizzes": list_quizzes()})

        if path == "/api/materials":
            if not self._require_teacher():
                return
            conn = get_connection()
            try:
                rows = conn.execute(
                    """
                    SELECT m.*, q.title AS quiz_title
                    FROM uploaded_materials m
                    LEFT JOIN quizzes q ON q.id = m.quiz_id
                    ORDER BY m.id DESC
                    """
                ).fetchall()
                return self._send_json({"materials": [dict(r) for r in rows]})
            finally:
                conn.close()

        m_quiz = re.match(r"^/api/quizzes/(\d+)$", path)
        if m_quiz:
            if not self._require_teacher():
                return
            quiz = get_quiz_with_questions(int(m_quiz.group(1)))
            if not quiz:
                return self._send_json({"error": "Quiz not found."}, 404)
            return self._send_json({"quiz": quiz})

        m_pub = re.match(r"^/api/public/quiz/([A-Za-z0-9_-]+)$", path)
        if m_pub:
            quiz = get_quiz_by_share_token(m_pub.group(1))
            if not quiz:
                return self._send_json({"error": "Quiz link is invalid or expired."}, 404)
            if quiz.get("status") == "Draft":
                return self._send_json({"error": "This quiz is still a draft and not published yet."}, 403)
            safe_questions = [
                {
                    "id": q["id"],
                    "question_order": q["question_order"],
                    "question_text": q["question_text"],
                    "option_a": q["option_a"],
                    "option_b": q["option_b"],
                    "option_c": q["option_c"],
                    "option_d": q["option_d"],
                    "question_type": q.get("question_type", "MCQ"),
                    "marks": q["marks"],
                }
                for q in quiz["questions"]
            ]
            return self._send_json(
                {
                    "quiz": {
                        "id": quiz["id"],
                        "title": quiz["title"],
                        "subject": quiz["subject"],
                        "topic": quiz.get("topic") or quiz["subject"],
                        "difficulty": quiz.get("difficulty", "Medium"),
                        "duration_minutes": quiz.get("duration_minutes", 15),
                        "deadline": quiz["deadline"],
                        "total_marks": quiz["total_marks"],
                        "questions": safe_questions,
                    }
                }
            )

        if path == "/api/student/quizzes":
            student = self._require_student()
            if not student:
                return
            try:
                return self._send_json(get_student_dashboard_quizzes(student["id"]))
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/student/test-logs":
            student = self._require_student()
            if not student:
                return
            return self._send_json({"logs": list_test_logs(student_id=student["id"])})

        if path == "/api/student/inbox":
            user = self._require_role(("teacher", "student"))
            if not user:
                return
            if user["role"] == "student":
                stu_id = user["id"]
                phone = None
            else:
                stu_id = int(qs["student_id"][0]) if "student_id" in qs else None
                phone = qs["phone"][0] if "phone" in qs else None
                if not stu_id and not phone:
                    return self._send_json({"error": "Provide student_id or phone parameter."}, 400)
            inbox = get_student_inbox(student_id=stu_id, phone_number=phone)
            if not inbox:
                return self._send_json({"error": "Student not found."}, 404)
            return self._send_json(inbox)

        if path == "/api/sms-test/logs":
            if not self._require_teacher():
                return
            return self._send_json({"logs": list_test_logs()})

        if path == "/api/results":
            if not self._require_teacher():
                return
            quiz_id = int(qs["quiz_id"][0]) if "quiz_id" in qs and qs["quiz_id"][0] else None
            return self._send_json(get_results_report(quiz_id=quiz_id))

        if path == "/api/delivery-reports":
            if not self._require_teacher():
                return
            quiz_id = int(qs["quiz_id"][0]) if "quiz_id" in qs and qs["quiz_id"][0] else None
            return self._send_json(get_delivery_report(quiz_id=quiz_id))

        if path == "/api/email-reports":
            if not self._require_teacher():
                return
            quiz_id = int(qs["quiz_id"][0]) if "quiz_id" in qs and qs["quiz_id"][0] else None
            return self._send_json(get_email_reports(quiz_id=quiz_id))

        if path == "/api/non-responders":
            if not self._require_teacher():
                return
            quiz_id = int(qs["quiz_id"][0]) if "quiz_id" in qs and qs["quiz_id"][0] else None
            return self._send_json({"non_responders": get_results_report(quiz_id=quiz_id)["non_responders"]})

        if path == "/api/reports/download":
            if not self._require_teacher():
                return
            fmt = (qs["format"][0] if "format" in qs else "csv").strip().lower()
            quiz_id = int(qs["quiz_id"][0]) if "quiz_id" in qs and qs["quiz_id"][0] else None
            if fmt == "csv":
                return self._send_binary(generate_csv_report(quiz_id=quiz_id), "text/csv; charset=utf-8", "graminsms_quiz_report.csv")
            if fmt == "xlsx":
                return self._send_binary(
                    generate_xlsx_report(quiz_id=quiz_id),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    "graminsms_quiz_report.xlsx",
                )
            if fmt == "pdf":
                return self._send_binary(generate_pdf_report(quiz_id=quiz_id), "application/pdf", "graminsms_quiz_report.pdf")
            return self._send_json({"error": "Unsupported format. Use csv, xlsx, or pdf."}, 400)

        return self._send_json({"error": "Endpoint not found."}, 404)

    def do_POST(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/quizzes/generate-material":
            teacher = self._require_teacher()
            if not teacher:
                return
            try:
                content_type = self.headers.get("Content-Type", "")
                raw_bytes = self._read_body_bytes()
                fields, files = _parse_multipart(content_type, raw_bytes)
                if "file" not in files:
                    return self._send_json({"error": "Please select a study material file to upload."}, 400)
                up = files["file"]
                saved = validate_and_save_upload(up["filename"], up["data"])
                extracted_text, extraction_method = extract_text_from_file(saved["file_path"], saved["ext"])
                num_questions = fields.get("num_questions", 5)
                difficulty = fields.get("difficulty", "Medium")
                question_type = fields.get("question_type", "MCQ")
                duration_minutes = fields.get("duration_minutes", 15)
                deadline = fields.get("deadline") or _default_deadline_iso()
                custom_title = (fields.get("title") or "").strip()

                gen = generate_questions_from_material(
                    extracted_text=extracted_text,
                    source_filename=saved["original_filename"],
                    num_questions=num_questions,
                    difficulty=difficulty,
                    question_type=question_type,
                )
                quiz_title = custom_title or f"Study Quiz: {saved['original_filename']}"
                quiz = create_quiz_with_questions(
                    teacher_id=teacher["id"],
                    title=quiz_title[:120],
                    subject="Study Material Quiz",
                    topic=saved["original_filename"],
                    difficulty=difficulty,
                    duration_minutes=duration_minutes,
                    deadline=deadline,
                    description=gen["generator_note"],
                    questions_list=gen["questions"],
                    generation_source=gen["generation_source"],
                    source_filename=saved["original_filename"],
                    status="Draft",
                )
                mat_id = record_uploaded_material(
                    teacher_id=teacher["id"],
                    quiz_id=quiz["id"],
                    original_filename=saved["original_filename"],
                    saved_filename=saved["saved_filename"],
                    file_type=saved["ext"],
                    file_size_bytes=saved["size_bytes"],
                    extracted_char_count=len(extracted_text),
                    extraction_method=extraction_method,
                )
                return self._send_json(
                    {
                        "quiz": quiz,
                        "material": {
                            "id": mat_id,
                            "original_filename": saved["original_filename"],
                            "file_type": saved["ext"],
                            "size_bytes": saved["size_bytes"],
                            "extracted_char_count": len(extracted_text),
                            "extraction_method": extraction_method,
                        },
                        "generation_source": gen["generation_source"],
                        "generator_note": gen["generator_note"],
                    },
                    201,
                )
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        data = self._read_json()

        if path == "/api/auth/login":
            identifier = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
            password = data.get("password") or ""
            role = (data.get("role") or "teacher").strip().lower()
            if role not in ("teacher", "student"):
                return self._send_json({"error": "Role must be Teacher or Student."}, 400)
            if not identifier or not password:
                return self._send_json({"error": "Email/Username and password are required."}, 400)

            user = authenticate_user(identifier, password, role)
            if not user:
                return self._send_json({"error": "Invalid email/username, password, or selected role."}, 401)

            token = create_session_token(user)
            redirect_to = "/teacher.html" if role == "teacher" else "/student.html"
            return self._send_json(
                {
                    "token": token,
                    "user": user,
                    "role": role,
                    "redirect_to": redirect_to,
                    "teacher": user if role == "teacher" else None,
                    "student": user if role == "student" else None,
                },
                200,
                extra_headers=[("Set-Cookie", self._cookie_header_for_token(token))],
            )

        if path == "/api/auth/demo-login":
            role = (data.get("role") or "teacher").strip().lower()
            try:
                res = demo_login(role)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
            user = res["user"]
            token = res["token"]
            redirect_to = "/teacher.html" if user["role"] == "teacher" else "/student.html"
            return self._send_json(
                {
                    "token": token,
                    "user": user,
                    "role": user["role"],
                    "redirect_to": redirect_to,
                    "teacher": user if user["role"] == "teacher" else None,
                    "student": user if user["role"] == "student" else None,
                },
                200,
                extra_headers=[("Set-Cookie", self._cookie_header_for_token(token))],
            )

        if path == "/api/auth/forgot-password":
            identifier = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
            role = (data.get("role") or "student").strip().lower()
            verification_value = (data.get("verification_value") or "").strip()
            new_password = data.get("new_password") or ""
            try:
                res = reset_forgotten_password(identifier, role, verification_value, new_password)
                return self._send_json(
                    {
                        **res,
                        "message": "Password updated securely. You can now sign in with your new password.",
                    },
                    200,
                )
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/auth/logout":
            token, source = self._extract_auth_token()
            if source == "cookie" and not self._passes_csrf_check():
                return self._send_json({"error": "Cross-site request blocked."}, 403)
            if token:
                revoke_session_token(token)
            return self._send_json(
                {"logged_out": True},
                200,
                extra_headers=[("Set-Cookie", self._clear_cookie_header())],
            )

        if path == "/api/students":
            teacher = self._require_teacher()
            if not teacher:
                return
            try:
                student = create_student(
                    name=data.get("name", ""),
                    phone_number=data.get("phone_number", ""),
                    grade=data.get("grade", "Grade 8"),
                    village=data.get("village", ""),
                    email=data.get("email", ""),
                    username=data.get("username", ""),
                    password=data.get("password", ""),
                )
                return self._send_json({"student": student}, 201)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/quizzes/generate-topic":
            teacher = self._require_teacher()
            if not teacher:
                return
            try:
                topic = (data.get("topic") or "").strip()
                num_questions = data.get("num_questions", 5)
                difficulty = data.get("difficulty", "Medium")
                question_type = data.get("question_type", "MCQ")
                duration_minutes = data.get("duration_minutes", 15)
                deadline = data.get("deadline") or _default_deadline_iso()
                title = (data.get("title") or "").strip() or f"{topic} ({difficulty} Quiz)"

                gen = generate_questions_from_topic(
                    topic=topic,
                    num_questions=num_questions,
                    difficulty=difficulty,
                    question_type=question_type,
                )
                quiz = create_quiz_with_questions(
                    teacher_id=teacher["id"],
                    title=title,
                    subject=topic,
                    topic=topic,
                    difficulty=difficulty,
                    duration_minutes=duration_minutes,
                    deadline=deadline,
                    description=gen["generator_note"],
                    questions_list=gen["questions"],
                    generation_source=gen["generation_source"],
                    status="Draft",
                )
                return self._send_json(
                    {
                        "quiz": quiz,
                        "generation_source": gen["generation_source"],
                        "generator_note": gen["generator_note"],
                    },
                    201,
                )
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/quizzes":
            teacher = self._require_teacher()
            if not teacher:
                return
            try:
                quiz = create_quiz(
                    teacher_id=teacher["id"],
                    title=data.get("title", ""),
                    subject=data.get("subject", ""),
                    deadline=data.get("deadline", "") or _default_deadline_iso(),
                    description=data.get("description", ""),
                    topic=data.get("topic", ""),
                    difficulty=data.get("difficulty", "Medium"),
                    duration_minutes=data.get("duration_minutes", 15),
                    status=data.get("status", "Active"),
                )
                return self._send_json({"quiz": quiz}, 201)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_pub = re.match(r"^/api/quizzes/(\d+)/publish$", path)
        if m_pub:
            if not self._require_teacher():
                return
            try:
                quiz = publish_quiz(int(m_pub.group(1)), status=data.get("status", "Published"))
                share_url = f"{self._base_origin()}/quiz-link.html?token={quiz['share_token']}"
                return self._send_json({"quiz": quiz, "share_url": share_url})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_regen = re.match(r"^/api/quizzes/(\d+)/questions/(\d+)/regenerate$", path)
        if m_regen:
            if not self._require_teacher():
                return
            qid_quiz, qid_q = int(m_regen.group(1)), int(m_regen.group(2))
            quiz = get_quiz_with_questions(qid_quiz)
            if not quiz:
                return self._send_json({"error": "Quiz not found."}, 404)
            existing_q = next((q for q in quiz["questions"] if q["id"] == qid_q), None)
            if not existing_q:
                return self._send_json({"error": "Question not found."}, 404)
            try:
                fresh = regenerate_question_item(
                    topic_or_title=quiz.get("topic") or quiz["subject"] or quiz["title"],
                    question_type=existing_q.get("question_type", "MCQ"),
                    difficulty=quiz.get("difficulty", "Medium"),
                )
                updated = update_question(
                    quiz_id=qid_quiz,
                    question_id=qid_q,
                    question_text=fresh["question_text"],
                    option_a=fresh["option_a"],
                    option_b=fresh["option_b"],
                    option_c=fresh["option_c"],
                    option_d=fresh["option_d"],
                    correct_option=fresh["correct_option"],
                    marks=existing_q.get("marks", 1),
                    question_type=fresh["question_type"],
                    explanation=fresh["explanation"],
                )
                return self._send_json({"question": updated})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_q = re.match(r"^/api/quizzes/(\d+)/questions$", path)
        if m_q:
            if not self._require_teacher():
                return
            try:
                question = add_question_to_quiz(
                    quiz_id=int(m_q.group(1)),
                    question_text=data.get("question_text", ""),
                    option_a=data.get("option_a", ""),
                    option_b=data.get("option_b", ""),
                    option_c=data.get("option_c", ""),
                    option_d=data.get("option_d", ""),
                    correct_option=data.get("correct_option", "A"),
                    marks=data.get("marks", 1),
                    question_type=data.get("question_type", "MCQ"),
                    explanation=data.get("explanation", ""),
                )
                return self._send_json({"question": question}, 201)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_send = re.match(r"^/api/quizzes/(\d+)/send$", path)
        if m_send:
            if not self._require_teacher():
                return
            try:
                report = send_quiz_to_students(
                    quiz_id=int(m_send.group(1)),
                    student_ids=data.get("student_ids", []),
                    simulation_mode=data.get("simulation_mode"),
                )
                return self._send_json(report, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_email = re.match(r"^/api/quizzes/(\d+)/distribute-email$", path)
        if m_email:
            if not self._require_teacher():
                return
            try:
                qid = int(m_email.group(1))
                quiz, assigned_students = ensure_quiz_assignments(qid, data.get("student_ids", []))
                share_url = f"{self._base_origin()}/quiz-link.html?token={quiz['share_token']}"
                res = send_quiz_emails(quiz, assigned_students, share_url)
                return self._send_json({"quiz_id": qid, "quiz_title": quiz["title"], "share_url": share_url, **res})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_link = re.match(r"^/api/quizzes/(\d+)/share-link$", path)
        if m_link:
            if not self._require_teacher():
                return
            try:
                qid = int(m_link.group(1))
                quiz = publish_quiz(qid, status="Published")
                sids = data.get("student_ids") or []
                if sids:
                    ensure_quiz_assignments(qid, sids)
                share_url = f"{self._base_origin()}/quiz-link.html?token={quiz['share_token']}"
                return self._send_json({"quiz_id": qid, "share_token": quiz["share_token"], "share_url": share_url})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_sub = re.match(r"^/api/public/quiz/([A-Za-z0-9_-]+)/submit$", path)
        if m_sub:
            try:
                res = submit_web_quiz(
                    share_token=m_sub.group(1),
                    student_id=data.get("student_id"),
                    phone_number=data.get("phone_number"),
                    answers_map=data.get("answers", {}),
                )
                return self._send_json(res, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_stu_start = re.match(r"^/api/student/quiz/(\d+)/start$", path)
        if m_stu_start:
            student = self._require_student()
            if not student:
                return
            try:
                res = start_student_dashboard_quiz(student["id"], int(m_stu_start.group(1)))
                return self._send_json(res, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_stu_ans = re.match(r"^/api/student/quiz/(\d+)/answer$", path)
        if m_stu_ans:
            student = self._require_student()
            if not student:
                return
            try:
                res = answer_student_dashboard_question(
                    student_id=student["id"],
                    quiz_id=int(m_stu_ans.group(1)),
                    question_id=data.get("question_id"),
                    selected_option=data.get("selected_option"),
                )
                return self._send_json(res, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/student/simulate-errors":
            student = self._require_student()
            if not student:
                return
            try:
                res = simulate_single_sms_case("all_errors", student_id=student["id"])
                return self._send_json(res, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/student/test-logs/reset":
            student = self._require_student()
            if not student:
                return
            return self._send_json(reset_test_logs(student_id=student["id"]), 200)

        if path == "/api/student/reply":
            user = self._require_role(("teacher", "student"))
            if not user:
                return
            target_sid = user["id"] if user["role"] == "student" else data.get("student_id")
            target_phone = None if user["role"] == "student" else data.get("phone_number")
            try:
                result = process_student_sms(
                    student_id=target_sid,
                    phone_number=target_phone,
                    reply_text=data.get("message", ""),
                    quiz_id=data.get("quiz_id"),
                    simulation_mode=data.get("simulation_mode"),
                )
                return self._send_json(result, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/sms-test/simulate":
            if not self._require_teacher():
                return
            try:
                res = simulate_single_sms_case(
                    data.get("case", "all_errors"),
                    student_id=data.get("student_id"),
                )
                return self._send_json(res, 200)
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        if path == "/api/sms-test/reset":
            if not self._require_teacher():
                return
            res = reset_test_logs()
            return self._send_json({"reset": True, **res, "message": "Simulated SMS test logs cleared."}, 200)

        if path == "/api/demo/reset":
            if not self._require_teacher():
                return
            reset_demo_data()
            return self._send_json({"reset": True, "message": "Demo scenario restored."})

        return self._send_json({"error": "Endpoint not found."}, 404)

    def do_PUT(self):
        parsed = urlparse(self.path)
        data = self._read_json()
        m_edit = re.match(r"^/api/quizzes/(\d+)/questions/(\d+)$", parsed.path)
        if m_edit:
            if not self._require_teacher():
                return
            try:
                question = update_question(
                    quiz_id=int(m_edit.group(1)),
                    question_id=int(m_edit.group(2)),
                    question_text=data.get("question_text", ""),
                    option_a=data.get("option_a", ""),
                    option_b=data.get("option_b", ""),
                    option_c=data.get("option_c", ""),
                    option_d=data.get("option_d", ""),
                    correct_option=data.get("correct_option", "A"),
                    marks=data.get("marks", 1),
                    question_type=data.get("question_type", "MCQ"),
                    explanation=data.get("explanation", ""),
                )
                return self._send_json({"question": question})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)
        return self._send_json({"error": "Endpoint not found."}, 404)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        m_del_q = re.match(r"^/api/quizzes/(\d+)/questions/(\d+)$", parsed.path)
        if m_del_q:
            if not self._require_teacher():
                return
            try:
                quiz = delete_question(int(m_del_q.group(1)), int(m_del_q.group(2)))
                return self._send_json({"deleted": True, "quiz": quiz})
            except ValueError as exc:
                return self._send_json({"error": str(exc)}, 400)

        m_del = re.match(r"^/api/students/(\d+)$", parsed.path)
        if m_del:
            if not self._require_teacher():
                return
            if delete_student(int(m_del.group(1))):
                return self._send_json({"deleted": True, "student_id": int(m_del.group(1))})
            return self._send_json({"error": "Student not found."}, 404)
        return self._send_json({"error": "Endpoint not found."}, 404)


def main():
    init_db(seed_demo=True)
    port = int(os.environ.get("BRIDGE_PORT", "0"))
    server = ThreadingHTTPServer(("127.0.0.1", port), BackendBridgeHandler)
    actual_port = server.server_address[1]
    print(f"READY:{actual_port}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
