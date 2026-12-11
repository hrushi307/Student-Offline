"""
routes.py
Flask Blueprint defining all REST API endpoints for:
- Role-based Authentication (Teacher & Student), Demo Login, Forgot Password, Logout
- Dashboard overview metrics
- Topic-based & Study-Material AI/Fallback quiz generation
- Quiz preview, editing, regenerating, and publishing
- Student management
- Multi-channel distribution (Simulated SMS Gateway, Email/Preview, Shareable Link)
- Student Dashboard quiz progression, answers, and Student Error Testing
- Feature-phone student inbox & SMS reply handling
- Teacher SMS Gateway Testing (Success, Failure, Delayed, All Error Cases, Reset Test Logs)
- Results, leaderboards, non-responders, delivery reports, and CSV/XLSX/PDF downloads
"""

from datetime import datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse
from flask import Blueprint, Response, jsonify, make_response, request

from authentication import (
    authenticate_user,
    create_session_token,
    demo_login,
    get_user_for_token_payload,
    reset_forgotten_password,
    revoke_session_token,
    verify_session_token,
)
from database import get_connection, reset_demo_data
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

api_bp = Blueprint("api", __name__, url_prefix="/api")

SESSION_COOKIE_NAME = "graminsms_session"


def _default_deadline_iso(days=7):
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _is_https_request():
    proto = request.headers.get("X-Forwarded-Proto", "")
    return proto.lower() == "https" or request.is_secure


def _attach_session_cookie(response, token):
    is_https = _is_https_request()
    if is_https:
        cookie_val = (
            f"{SESSION_COOKIE_NAME}={token}; Path=/; Max-Age=86400; "
            "HttpOnly; SameSite=None; Secure; Partitioned"
        )
    else:
        cookie_val = f"{SESSION_COOKIE_NAME}={token}; Path=/; Max-Age=86400; HttpOnly; SameSite=Lax"
    response.headers.add("Set-Cookie", cookie_val)
    return response


def _clear_session_cookie(response):
    is_https = _is_https_request()
    if is_https:
        cookie_val = (
            f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
            "HttpOnly; SameSite=None; Secure; Partitioned"
        )
    else:
        cookie_val = (
            f"{SESSION_COOKIE_NAME}=; Path=/; Max-Age=0; Expires=Thu, 01 Jan 1970 00:00:00 GMT; "
            "HttpOnly; SameSite=Lax"
        )
    response.headers.add("Set-Cookie", cookie_val)
    return response


def _extract_auth_token():
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
        if token:
            return token, "bearer"
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME, "").strip()
    if cookie_token:
        return cookie_token, "cookie"
    return "", None


def _passes_csrf_check():
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    origin = request.headers.get("Origin", "")
    if origin:
        origin_host = urlparse(origin).netloc.lower()
        req_host = (request.headers.get("X-Forwarded-Host") or request.host or "").lower()
        if origin_host and req_host and origin_host == req_host:
            return True
    return False


def _authenticate_request(allowed_roles=None):
    token, source = _extract_auth_token()
    if not token:
        return None, (jsonify({"error": "Authentication required. Please sign in first."}), 401)
    if source == "cookie" and not _passes_csrf_check():
        return None, (jsonify({"error": "Cross-site request blocked."}), 403)

    payload = verify_session_token(token)
    if not payload:
        return None, (jsonify({"error": "Invalid or expired session. Please sign in again."}), 401)

    if allowed_roles and payload.get("role") not in allowed_roles:
        return None, (jsonify({"error": "Unauthorized: you do not have permission for this dashboard."}), 403)

    user = get_user_for_token_payload(payload)
    if not user:
        return None, (jsonify({"error": "User account not found."}), 401)

    return user, None


def require_teacher(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user, err_resp = _authenticate_request(allowed_roles=("teacher",))
        if err_resp:
            return err_resp
        request.current_user = user
        request.teacher = user
        return fn(*args, **kwargs)

    return wrapper


def require_student(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user, err_resp = _authenticate_request(allowed_roles=("student",))
        if err_resp:
            return err_resp
        request.current_user = user
        request.student = user
        return fn(*args, **kwargs)

    return wrapper


def require_any_user(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user, err_resp = _authenticate_request(allowed_roles=("teacher", "student"))
        if err_resp:
            return err_resp
        request.current_user = user
        return fn(*args, **kwargs)

    return wrapper


@api_bp.route("/health", methods=["GET"])
def health_check():
    return jsonify(
        {
            "status": "ok",
            "gateway_label": "SIMULATED SMS GATEWAY",
            "message": "GraminSMS Quiz backend is running.",
        }
    )


@api_bp.route("/auth/login", methods=["POST"])
def auth_login():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
    password = data.get("password") or ""
    role = (data.get("role") or "teacher").strip().lower()

    if role not in ("teacher", "student"):
        return jsonify({"error": "Role must be Teacher or Student."}), 400
    if not identifier or not password:
        return jsonify({"error": "Email/Username and password are required."}), 400

    user = authenticate_user(identifier, password, role)
    if not user:
        return jsonify({"error": "Invalid email/username, password, or selected role."}), 401

    token = create_session_token(user)
    redirect_to = "/teacher.html" if role == "teacher" else "/student.html"
    payload = {
        "token": token,
        "user": user,
        "role": role,
        "redirect_to": redirect_to,
        "teacher": user if role == "teacher" else None,
        "student": user if role == "student" else None,
    }
    resp = make_response(jsonify(payload), 200)
    return _attach_session_cookie(resp, token)


@api_bp.route("/auth/demo-login", methods=["POST"])
def auth_demo_login():
    data = request.get_json(silent=True) or {}
    role = (data.get("role") or "teacher").strip().lower()
    try:
        res = demo_login(role)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    user = res["user"]
    token = res["token"]
    redirect_to = "/teacher.html" if user["role"] == "teacher" else "/student.html"
    payload = {
        "token": token,
        "user": user,
        "role": user["role"],
        "redirect_to": redirect_to,
        "teacher": user if user["role"] == "teacher" else None,
        "student": user if user["role"] == "student" else None,
    }
    resp = make_response(jsonify(payload), 200)
    return _attach_session_cookie(resp, token)


@api_bp.route("/auth/forgot-password", methods=["POST"])
def auth_forgot_password():
    data = request.get_json(silent=True) or {}
    identifier = (data.get("identifier") or data.get("email") or data.get("username") or "").strip()
    role = (data.get("role") or "student").strip().lower()
    verification_value = (data.get("verification_value") or "").strip()
    new_password = data.get("new_password") or ""
    try:
        result = reset_forgotten_password(identifier, role, verification_value, new_password)
        return jsonify(
            {
                **result,
                "message": "Password updated securely. You can now sign in with your new password.",
            }
        ), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/auth/logout", methods=["POST"])
def auth_logout():
    token, source = _extract_auth_token()
    if source == "cookie" and not _passes_csrf_check():
        return jsonify({"error": "Cross-site request blocked."}), 403
    if token:
        revoke_session_token(token)
    resp = make_response(jsonify({"logged_out": True}), 200)
    return _clear_session_cookie(resp)


@api_bp.route("/auth/me", methods=["GET"])
def auth_me():
    user, err_resp = _authenticate_request()
    if err_resp:
        return err_resp
    return jsonify(
        {
            "authenticated": True,
            "user": user,
            "role": user["role"],
            "teacher": user if user["role"] == "teacher" else None,
            "student": user if user["role"] == "student" else None,
        }
    )


@api_bp.route("/dashboard/overview", methods=["GET"])
def dashboard_overview():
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

    return jsonify(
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


@api_bp.route("/students", methods=["GET"])
@require_teacher
def get_students():
    return jsonify({"students": list_students()})


@api_bp.route("/students", methods=["POST"])
@require_teacher
def add_student():
    data = request.get_json(silent=True) or {}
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
        return jsonify({"student": student}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/students/<int:student_id>", methods=["DELETE"])
@require_teacher
def remove_student(student_id):
    deleted = delete_student(student_id)
    if not deleted:
        return jsonify({"error": "Student not found."}), 404
    return jsonify({"deleted": True, "student_id": student_id})


@api_bp.route("/quizzes", methods=["GET"])
@require_teacher
def get_quizzes():
    return jsonify({"quizzes": list_quizzes()})


@api_bp.route("/quizzes", methods=["POST"])
@require_teacher
def create_new_quiz():
    data = request.get_json(silent=True) or {}
    try:
        quiz = create_quiz(
            teacher_id=request.teacher["id"],
            title=data.get("title", ""),
            subject=data.get("subject", ""),
            deadline=data.get("deadline", "") or _default_deadline_iso(),
            description=data.get("description", ""),
            topic=data.get("topic", ""),
            difficulty=data.get("difficulty", "Medium"),
            duration_minutes=data.get("duration_minutes", 15),
            status=data.get("status", "Active"),
        )
        return jsonify({"quiz": quiz}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/generate-topic", methods=["POST"])
@require_teacher
def generate_quiz_topic():
    data = request.get_json(silent=True) or {}
    topic = (data.get("topic") or "").strip()
    num_questions = data.get("num_questions", 5)
    difficulty = data.get("difficulty", "Medium")
    question_type = data.get("question_type", "MCQ")
    duration_minutes = data.get("duration_minutes", 15)
    deadline = data.get("deadline") or _default_deadline_iso()
    title = (data.get("title") or "").strip() or f"{topic} ({difficulty} Quiz)"

    try:
        gen = generate_questions_from_topic(
            topic=topic,
            num_questions=num_questions,
            difficulty=difficulty,
            question_type=question_type,
        )
        quiz = create_quiz_with_questions(
            teacher_id=request.teacher["id"],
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
        return jsonify(
            {
                "quiz": quiz,
                "generation_source": gen["generation_source"],
                "generator_note": gen["generator_note"],
            }
        ), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/generate-material", methods=["POST"])
@require_teacher
def generate_quiz_material():
    if "file" not in request.files:
        return jsonify({"error": "Please select a study material file to upload."}), 400

    uploaded = request.files["file"]
    file_bytes = uploaded.read()
    num_questions = request.form.get("num_questions", 5)
    difficulty = request.form.get("difficulty", "Medium")
    question_type = request.form.get("question_type", "MCQ")
    duration_minutes = request.form.get("duration_minutes", 15)
    deadline = request.form.get("deadline") or _default_deadline_iso()
    custom_title = (request.form.get("title") or "").strip()

    try:
        saved = validate_and_save_upload(uploaded.filename, file_bytes)
        extracted_text, extraction_method = extract_text_from_file(saved["file_path"], saved["ext"])
        gen = generate_questions_from_material(
            extracted_text=extracted_text,
            source_filename=saved["original_filename"],
            num_questions=num_questions,
            difficulty=difficulty,
            question_type=question_type,
        )
        quiz_title = custom_title or f"Study Quiz: {saved['original_filename']}"
        quiz = create_quiz_with_questions(
            teacher_id=request.teacher["id"],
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
            teacher_id=request.teacher["id"],
            quiz_id=quiz["id"],
            original_filename=saved["original_filename"],
            saved_filename=saved["saved_filename"],
            file_type=saved["ext"],
            file_size_bytes=saved["size_bytes"],
            extracted_char_count=len(extracted_text),
            extraction_method=extraction_method,
        )
        return jsonify(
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
            }
        ), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/materials", methods=["GET"])
@require_teacher
def list_uploaded_materials():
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
        return jsonify({"materials": [dict(r) for r in rows]})
    finally:
        conn.close()


@api_bp.route("/quizzes/<int:quiz_id>", methods=["GET"])
@require_teacher
def get_quiz_detail(quiz_id):
    quiz = get_quiz_with_questions(quiz_id)
    if not quiz:
        return jsonify({"error": "Quiz not found."}), 404
    return jsonify({"quiz": quiz})


@api_bp.route("/quizzes/<int:quiz_id>/publish", methods=["POST"])
@require_teacher
def publish_quiz_route(quiz_id):
    data = request.get_json(silent=True) or {}
    target_status = data.get("status", "Published")
    try:
        quiz = publish_quiz(quiz_id, status=target_status)
        share_url = f"{request.host_url.rstrip('/')}/quiz-link.html?token={quiz['share_token']}"
        return jsonify({"quiz": quiz, "share_url": share_url})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/questions", methods=["POST"])
@require_teacher
def create_quiz_question(quiz_id):
    data = request.get_json(silent=True) or {}
    try:
        question = add_question_to_quiz(
            quiz_id=quiz_id,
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
        return jsonify({"question": question}), 201
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/questions/<int:question_id>", methods=["PUT"])
@require_teacher
def edit_quiz_question(quiz_id, question_id):
    data = request.get_json(silent=True) or {}
    try:
        question = update_question(
            quiz_id=quiz_id,
            question_id=question_id,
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
        return jsonify({"question": question})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/questions/<int:question_id>", methods=["DELETE"])
@require_teacher
def remove_quiz_question(quiz_id, question_id):
    try:
        quiz = delete_question(quiz_id, question_id)
        return jsonify({"deleted": True, "quiz": quiz})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/questions/<int:question_id>/regenerate", methods=["POST"])
@require_teacher
def regenerate_quiz_question(quiz_id, question_id):
    quiz = get_quiz_with_questions(quiz_id)
    if not quiz:
        return jsonify({"error": "Quiz not found."}), 404
    existing_q = next((q for q in quiz["questions"] if q["id"] == question_id), None)
    if not existing_q:
        return jsonify({"error": "Question not found."}), 404

    try:
        fresh = regenerate_question_item(
            topic_or_title=quiz.get("topic") or quiz["subject"] or quiz["title"],
            question_type=existing_q.get("question_type", "MCQ"),
            difficulty=quiz.get("difficulty", "Medium"),
        )
        updated = update_question(
            quiz_id=quiz_id,
            question_id=question_id,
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
        return jsonify({"question": updated})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/send", methods=["POST"])
@require_teacher
def send_quiz(quiz_id):
    data = request.get_json(silent=True) or {}
    student_ids = data.get("student_ids", [])
    simulation_mode = data.get("simulation_mode")
    try:
        report = send_quiz_to_students(
            quiz_id=quiz_id,
            student_ids=student_ids,
            simulation_mode=simulation_mode,
        )
        return jsonify(report), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/distribute-email", methods=["POST"])
@require_teacher
def distribute_email(quiz_id):
    data = request.get_json(silent=True) or {}
    student_ids = data.get("student_ids", [])
    try:
        quiz, assigned_students = ensure_quiz_assignments(quiz_id, student_ids)
        share_url = f"{request.host_url.rstrip('/')}/quiz-link.html?token={quiz['share_token']}"
        result = send_quiz_emails(quiz, assigned_students, share_url)
        return jsonify({"quiz_id": quiz_id, "quiz_title": quiz["title"], "share_url": share_url, **result}), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/quizzes/<int:quiz_id>/share-link", methods=["POST"])
@require_teacher
def generate_share_link(quiz_id):
    data = request.get_json(silent=True) or {}
    student_ids = data.get("student_ids") or []
    try:
        quiz = publish_quiz(quiz_id, status="Published")
        if student_ids:
            ensure_quiz_assignments(quiz_id, student_ids)
        share_url = f"{request.host_url.rstrip('/')}/quiz-link.html?token={quiz['share_token']}"
        return jsonify({"quiz_id": quiz_id, "share_token": quiz["share_token"], "share_url": share_url})
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/email-reports", methods=["GET"])
@require_teacher
def email_reports():
    quiz_id = request.args.get("quiz_id", type=int)
    return jsonify(get_email_reports(quiz_id=quiz_id))


@api_bp.route("/public/quiz/<share_token>", methods=["GET"])
def public_quiz_by_token(share_token):
    quiz = get_quiz_by_share_token(share_token)
    if not quiz:
        return jsonify({"error": "Quiz link is invalid or expired."}), 404
    if quiz.get("status") == "Draft":
        return jsonify({"error": "This quiz is still a draft and not published yet."}), 403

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
    return jsonify(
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


@api_bp.route("/public/quiz/<share_token>/submit", methods=["POST"])
def public_quiz_submit(share_token):
    data = request.get_json(silent=True) or {}
    try:
        res = submit_web_quiz(
            share_token=share_token,
            student_id=data.get("student_id"),
            phone_number=data.get("phone_number"),
            answers_map=data.get("answers", {}),
        )
        return jsonify(res), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# =============================================================================
# Student Dashboard Endpoints (strictly scoped to logged-in student)
# =============================================================================
@api_bp.route("/student/quizzes", methods=["GET"])
@require_student
def student_dashboard_quizzes():
    try:
        return jsonify(get_student_dashboard_quizzes(request.student["id"])), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/student/quiz/<int:quiz_id>/start", methods=["POST"])
@require_student
def student_dashboard_start(quiz_id):
    try:
        return jsonify(start_student_dashboard_quiz(request.student["id"], quiz_id)), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/student/quiz/<int:quiz_id>/answer", methods=["POST"])
@require_student
def student_dashboard_answer(quiz_id):
    data = request.get_json(silent=True) or {}
    try:
        res = answer_student_dashboard_question(
            student_id=request.student["id"],
            quiz_id=quiz_id,
            question_id=data.get("question_id"),
            selected_option=data.get("selected_option"),
        )
        return jsonify(res), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/student/simulate-errors", methods=["POST"])
@require_student
def student_simulate_errors():
    try:
        res = simulate_single_sms_case("all_errors", student_id=request.student["id"])
        return jsonify(res), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/student/test-logs", methods=["GET"])
@require_student
def student_test_logs():
    return jsonify({"logs": list_test_logs(student_id=request.student["id"])}), 200


@api_bp.route("/student/test-logs/reset", methods=["POST"])
@require_student
def student_test_logs_reset():
    return jsonify(reset_test_logs(student_id=request.student["id"])), 200


@api_bp.route("/student/inbox", methods=["GET"])
@require_any_user
def student_inbox():
    if request.current_user["role"] == "student":
        student_id = request.current_user["id"]
        phone = None
    else:
        student_id = request.args.get("student_id", type=int)
        phone = request.args.get("phone")
        if not student_id and not phone:
            return jsonify({"error": "Provide student_id or phone parameter."}), 400
    inbox = get_student_inbox(student_id=student_id, phone_number=phone)
    if not inbox:
        return jsonify({"error": "Student not found."}), 404
    return jsonify(inbox)


@api_bp.route("/student/reply", methods=["POST"])
@require_any_user
def student_reply():
    data = request.get_json(silent=True) or {}
    target_student_id = (
        request.current_user["id"]
        if request.current_user["role"] == "student"
        else data.get("student_id")
    )
    target_phone = None if request.current_user["role"] == "student" else data.get("phone_number")
    try:
        result = process_student_sms(
            student_id=target_student_id,
            phone_number=target_phone,
            reply_text=data.get("message", ""),
            quiz_id=data.get("quiz_id"),
            simulation_mode=data.get("simulation_mode"),
        )
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


# =============================================================================
# Teacher SMS Gateway Testing Endpoints
# =============================================================================
@api_bp.route("/sms-test/simulate", methods=["POST"])
@require_teacher
def sms_test_simulate():
    data = request.get_json(silent=True) or {}
    case_name = data.get("case", "all_errors")
    student_id = data.get("student_id")
    try:
        result = simulate_single_sms_case(case_name, student_id=student_id)
        return jsonify(result), 200
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400


@api_bp.route("/sms-test/logs", methods=["GET"])
@require_teacher
def sms_test_logs():
    return jsonify({"logs": list_test_logs()}), 200


@api_bp.route("/sms-test/reset", methods=["POST"])
@require_teacher
def sms_test_reset():
    res = reset_test_logs()
    return jsonify({"reset": True, **res, "message": "Simulated SMS test logs cleared."}), 200


@api_bp.route("/results", methods=["GET"])
@require_teacher
def results_report():
    quiz_id = request.args.get("quiz_id", type=int)
    return jsonify(get_results_report(quiz_id=quiz_id))


@api_bp.route("/delivery-reports", methods=["GET"])
@require_teacher
def delivery_reports():
    quiz_id = request.args.get("quiz_id", type=int)
    return jsonify(get_delivery_report(quiz_id=quiz_id))


@api_bp.route("/non-responders", methods=["GET"])
@require_teacher
def non_responders():
    quiz_id = request.args.get("quiz_id", type=int)
    report = get_results_report(quiz_id=quiz_id)
    return jsonify({"non_responders": report["non_responders"]})


@api_bp.route("/reports/download", methods=["GET"])
@require_teacher
def download_report():
    fmt = (request.args.get("format") or "csv").strip().lower()
    quiz_id = request.args.get("quiz_id", type=int)

    if fmt == "csv":
        payload = generate_csv_report(quiz_id=quiz_id)
        return Response(
            payload,
            mimetype="text/csv; charset=utf-8",
            headers={"Content-Disposition": "attachment; filename=graminsms_quiz_report.csv"},
        )
    if fmt == "xlsx":
        payload = generate_xlsx_report(quiz_id=quiz_id)
        return Response(
            payload,
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=graminsms_quiz_report.xlsx"},
        )
    if fmt == "pdf":
        payload = generate_pdf_report(quiz_id=quiz_id)
        return Response(
            payload,
            mimetype="application/pdf",
            headers={"Content-Disposition": "attachment; filename=graminsms_quiz_report.pdf"},
        )
    return jsonify({"error": "Unsupported report format. Use csv, xlsx, or pdf."}), 400


@api_bp.route("/demo/reset", methods=["POST"])
@require_teacher
def demo_reset():
    reset_demo_data()
    return jsonify({"reset": True, "message": "Demo scenario restored with 5 students and 5-question quiz."})
