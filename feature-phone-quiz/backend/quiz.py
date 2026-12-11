"""
quiz.py
Quiz management and the Student SMS Quiz State Machine.
Handles creating quizzes, adding 4-option MCQs, assigning students,
sending quiz invitations via SimulatedSMSGateway, and processing
inbound student replies (START, A/B/C/D, invalid, empty, duplicate, late).
"""

from datetime import datetime, timedelta, timezone
import secrets
from database import get_connection, utc_now_iso
from models import get_quiz_by_share_token, get_quiz_with_questions, get_student_by_id_or_phone
from scoring import recalculate_assignment_result
from sms_gateway import SimulatedSMSGateway, format_question_sms


def parse_iso_datetime(value):
    """Parse an ISO-8601 datetime string into a timezone-aware UTC datetime."""
    if not value or not isinstance(value, str):
        raise ValueError("Deadline must be a valid ISO date/time string.")
    cleaned = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def create_quiz(
    teacher_id,
    title,
    subject,
    deadline,
    description="",
    topic="",
    difficulty="Medium",
    duration_minutes=15,
    status="Active",
    generation_source="manual",
    source_filename="",
    db_path=None,
):
    """Validate and insert a new quiz."""
    if not title or len(title.strip()) < 3:
        raise ValueError("Quiz title must be at least 3 characters long.")
    if not subject or len(subject.strip()) < 2:
        raise ValueError("Subject must be at least 2 characters long.")

    parsed_deadline = parse_iso_datetime(deadline)
    diff = difficulty if difficulty in ("Easy", "Medium", "Hard") else "Medium"
    try:
        dur = max(5, min(180, int(duration_minutes or 15)))
    except (TypeError, ValueError):
        dur = 15

    quiz_status = status if status in ("Draft", "Active", "Published") else "Active"
    now = utc_now_iso()
    share_token = secrets.token_urlsafe(12)

    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            """
            INSERT INTO quizzes (
                teacher_id, title, subject, topic, difficulty, duration_minutes,
                description, deadline, total_marks, status, generation_source,
                source_filename, share_token, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
            """,
            (
                teacher_id,
                title.strip()[:120],
                subject.strip()[:80],
                (topic or subject).strip()[:120],
                diff,
                dur,
                (description or "").strip()[:300],
                parsed_deadline.replace(microsecond=0).isoformat(),
                quiz_status,
                generation_source,
                (source_filename or "")[:160],
                share_token,
                now,
            ),
        )
        conn.commit()
        return get_quiz_with_questions(cur.lastrowid, db_path=db_path)
    finally:
        conn.close()


def create_quiz_with_questions(
    teacher_id,
    title,
    subject,
    deadline,
    questions_list,
    description="",
    topic="",
    difficulty="Medium",
    duration_minutes=15,
    generation_source="local_fallback",
    source_filename="",
    status="Draft",
    db_path=None,
):
    """Create a Draft (or Published) quiz and insert generated questions in one flow."""
    if not questions_list:
        raise ValueError("At least one generated question is required.")

    quiz = create_quiz(
        teacher_id=teacher_id,
        title=title,
        subject=subject,
        deadline=deadline,
        description=description,
        topic=topic,
        difficulty=difficulty,
        duration_minutes=duration_minutes,
        status=status,
        generation_source=generation_source,
        source_filename=source_filename,
        db_path=db_path,
    )
    for item in questions_list:
        add_question_to_quiz(
            quiz_id=quiz["id"],
            question_text=item.get("question_text", ""),
            option_a=item.get("option_a", ""),
            option_b=item.get("option_b", ""),
            option_c=item.get("option_c", ""),
            option_d=item.get("option_d", ""),
            correct_option=item.get("correct_option", "A"),
            marks=item.get("marks", 1),
            question_type=item.get("question_type", "MCQ"),
            explanation=item.get("explanation", ""),
            db_path=db_path,
        )
    return get_quiz_with_questions(quiz["id"], db_path=db_path)


def add_question_to_quiz(
    quiz_id,
    question_text,
    option_a,
    option_b,
    option_c="",
    option_d="",
    correct_option="A",
    marks=1,
    question_type="MCQ",
    explanation="",
    db_path=None,
):
    """Validate and add an MCQ or True/False question to a quiz."""
    q_type = question_type if question_type in ("MCQ", "TF") else "MCQ"
    if not question_text or not str(question_text).strip():
        raise ValueError("Question text cannot be empty.")

    if q_type == "TF":
        opt_a = (option_a or "True").strip()
        opt_b = (option_b or "False").strip()
        opt_c = ""
        opt_d = ""
        opt = str(correct_option or "").strip().upper()
        if opt not in ("A", "B"):
            raise ValueError("For True/False questions, correct option must be A (True) or B (False).")
    else:
        for label, val in [
            ("Option A", option_a),
            ("Option B", option_b),
            ("Option C", option_c),
            ("Option D", option_d),
        ]:
            if not val or not str(val).strip():
                raise ValueError(f"{label} cannot be empty.")
        opt_a = option_a.strip()
        opt_b = option_b.strip()
        opt_c = option_c.strip()
        opt_d = option_d.strip()
        opt = str(correct_option or "").strip().upper()
        if opt not in ("A", "B", "C", "D"):
            raise ValueError("Correct option must be A, B, C, or D.")

    try:
        marks_int = int(marks)
    except (TypeError, ValueError):
        raise ValueError("Marks must be a positive integer.")
    if marks_int <= 0 or marks_int > 100:
        raise ValueError("Marks must be between 1 and 100.")

    conn = get_connection(db_path)
    try:
        quiz = conn.execute("SELECT id FROM quizzes WHERE id = ?", (quiz_id,)).fetchone()
        if not quiz:
            raise ValueError("Quiz not found.")

        order_row = conn.execute(
            "SELECT COALESCE(MAX(question_order), 0) + 1 AS next_order FROM questions WHERE quiz_id = ?",
            (quiz_id,),
        ).fetchone()
        next_order = order_row["next_order"]

        cur = conn.execute(
            """
            INSERT INTO questions (
                quiz_id, question_order, question_text,
                option_a, option_b, option_c, option_d,
                correct_option, question_type, explanation, marks
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quiz_id,
                next_order,
                question_text.strip(),
                opt_a,
                opt_b,
                opt_c,
                opt_d,
                opt,
                q_type,
                (explanation or "").strip()[:400],
                marks_int,
            ),
        )
        _recompute_quiz_total_marks(conn, quiz_id)
        conn.commit()
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def update_question(
    quiz_id,
    question_id,
    question_text,
    option_a,
    option_b,
    option_c="",
    option_d="",
    correct_option="A",
    marks=1,
    question_type="MCQ",
    explanation="",
    db_path=None,
):
    """Edit an existing question during teacher review."""
    q_type = question_type if question_type in ("MCQ", "TF") else "MCQ"
    if not question_text or not str(question_text).strip():
        raise ValueError("Question text cannot be empty.")

    if q_type == "TF":
        opt_a = (option_a or "True").strip()
        opt_b = (option_b or "False").strip()
        opt_c = ""
        opt_d = ""
        opt = str(correct_option or "").strip().upper()
        if opt not in ("A", "B"):
            raise ValueError("Correct option for True/False must be A or B.")
    else:
        for label, val in [
            ("Option A", option_a),
            ("Option B", option_b),
            ("Option C", option_c),
            ("Option D", option_d),
        ]:
            if not val or not str(val).strip():
                raise ValueError(f"{label} cannot be empty.")
        opt_a = option_a.strip()
        opt_b = option_b.strip()
        opt_c = option_c.strip()
        opt_d = option_d.strip()
        opt = str(correct_option or "").strip().upper()
        if opt not in ("A", "B", "C", "D"):
            raise ValueError("Correct option must be A, B, C, or D.")

    try:
        marks_int = int(marks)
    except (TypeError, ValueError):
        raise ValueError("Marks must be a positive integer.")
    if marks_int <= 0 or marks_int > 100:
        raise ValueError("Marks must be between 1 and 100.")

    conn = get_connection(db_path)
    try:
        existing = conn.execute(
            "SELECT id FROM questions WHERE id = ? AND quiz_id = ?", (question_id, quiz_id)
        ).fetchone()
        if not existing:
            raise ValueError("Question not found in this quiz.")

        conn.execute(
            """
            UPDATE questions
            SET question_text = ?, option_a = ?, option_b = ?, option_c = ?, option_d = ?,
                correct_option = ?, question_type = ?, explanation = ?, marks = ?
            WHERE id = ? AND quiz_id = ?
            """,
            (
                question_text.strip(),
                opt_a,
                opt_b,
                opt_c,
                opt_d,
                opt,
                q_type,
                (explanation or "").strip()[:400],
                marks_int,
                question_id,
                quiz_id,
            ),
        )
        _recompute_quiz_total_marks(conn, quiz_id)
        conn.commit()
        row = conn.execute("SELECT * FROM questions WHERE id = ?", (question_id,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def delete_question(quiz_id, question_id, db_path=None):
    """Remove a question from a quiz and renumber remaining question_order values."""
    conn = get_connection(db_path)
    try:
        cur = conn.execute(
            "DELETE FROM questions WHERE id = ? AND quiz_id = ?", (question_id, quiz_id)
        )
        if cur.rowcount == 0:
            raise ValueError("Question not found in this quiz.")

        remaining = conn.execute(
            "SELECT id FROM questions WHERE quiz_id = ? ORDER BY question_order ASC, id ASC",
            (quiz_id,),
        ).fetchall()
        for idx, r in enumerate(remaining, start=1):
            conn.execute("UPDATE questions SET question_order = ? WHERE id = ?", (idx, r["id"]))

        _recompute_quiz_total_marks(conn, quiz_id)
        conn.commit()
        return get_quiz_with_questions(quiz_id, db_path=db_path)
    finally:
        conn.close()


def publish_quiz(quiz_id, status="Published", db_path=None):
    """Publish a reviewed Draft quiz (or save back as Draft) and ensure share_token exists."""
    target_status = status if status in ("Draft", "Published", "Active") else "Published"
    conn = get_connection(db_path)
    try:
        quiz = get_quiz_with_questions(quiz_id, db_path=db_path)
        if not quiz:
            raise ValueError("Quiz not found.")
        if target_status in ("Published", "Active") and not quiz["questions"]:
            raise ValueError("Cannot publish a quiz with zero questions.")

        share_token = quiz.get("share_token") or secrets.token_urlsafe(12)
        conn.execute(
            "UPDATE quizzes SET status = ?, share_token = ? WHERE id = ?",
            (target_status, share_token, quiz_id),
        )
        conn.commit()
        return get_quiz_with_questions(quiz_id, db_path=db_path)
    finally:
        conn.close()


def _recompute_quiz_total_marks(conn, quiz_id):
    conn.execute(
        """
        UPDATE quizzes
        SET total_marks = (SELECT COALESCE(SUM(marks), 0) FROM questions WHERE quiz_id = ?)
        WHERE id = ?
        """,
        (quiz_id, quiz_id),
    )


def ensure_quiz_assignments(quiz_id, student_ids, db_path=None):
    """Ensure rows exist in quiz_assignments and results for selected students."""
    if not student_ids or not isinstance(student_ids, list):
        raise ValueError("Please select at least one student.")

    quiz = get_quiz_with_questions(quiz_id, db_path=db_path)
    if not quiz:
        raise ValueError("Quiz not found.")
    if not quiz["questions"]:
        raise ValueError("Cannot distribute an empty quiz. Please add at least one question first.")
    if quiz.get("status") == "Draft":
        raise ValueError("Please review and publish this Draft quiz before distributing to students.")

    now = utc_now_iso()
    assigned_students = []
    conn = get_connection(db_path)
    try:
        for sid in student_ids:
            student = conn.execute(
                "SELECT id, name, phone_number, email FROM students WHERE id = ?", (sid,)
            ).fetchone()
            if not student:
                continue

            existing = conn.execute(
                "SELECT id, status FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?",
                (quiz_id, sid),
            ).fetchone()
            if existing:
                assignment_id = existing["id"]
            else:
                cur = conn.execute(
                    """
                    INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, assigned_at)
                    VALUES (?, ?, 'Assigned', 0, ?)
                    """,
                    (quiz_id, sid, now),
                )
                assignment_id = cur.lastrowid

            conn.commit()
            recalculate_assignment_result(assignment_id, db_path=db_path)
            assigned_students.append({**dict(student), "assignment_id": assignment_id})
    finally:
        conn.close()

    return quiz, assigned_students


def send_quiz_to_students(quiz_id, student_ids, simulation_mode=None, db_path=None):
    """
    Assign a published quiz to selected students and dispatch the initial SMS invitation
    through the SimulatedSMSGateway.
    """
    quiz, assigned_students = ensure_quiz_assignments(quiz_id, student_ids, db_path=db_path)
    gateway = SimulatedSMSGateway(mode=simulation_mode, db_path=db_path)
    dispatch_reports = []

    invite_msg = "You have received a new quiz. Reply START to begin."

    for stu in assigned_students:
        sms_result = gateway.send_sms(
            phone_number=stu["phone_number"],
            message_text=invite_msg,
            quiz_id=quiz_id,
            student_id=stu["id"],
            student_name=stu["name"],
        )
        dispatch_reports.append(
            {
                "student_id": stu["id"],
                "student_name": stu["name"],
                "assignment_id": stu["assignment_id"],
                **sms_result,
            }
        )

    return {
        "quiz_id": quiz_id,
        "quiz_title": quiz["title"],
        "gateway_label": "SIMULATED SMS GATEWAY",
        "sent_count": len(dispatch_reports),
        "dispatches": dispatch_reports,
    }


def get_student_inbox(student_id=None, phone_number=None, db_path=None):
    """
    Fetch SMS inbox messages, active quiz assignment, and live score
    for the Feature-Phone Simulator UI.
    """
    student = get_student_by_id_or_phone(student_id=student_id, phone_number=phone_number, db_path=db_path)
    if not student:
        return None

    conn = get_connection(db_path)
    try:
        messages = conn.execute(
            """
            SELECT id, quiz_id, direction, message_text, char_count,
                   delivery_status, delay_ms, retry_count, attempt_number,
                   gateway_label, error_type, error_reason, is_test_log, created_at
            FROM sms_logs
            WHERE student_id = ?
            ORDER BY id ASC
            """,
            (student["id"],),
        ).fetchall()

        assignment = conn.execute(
            """
            SELECT qa.*, q.title AS quiz_title, q.subject, q.deadline, q.total_marks,
                   (SELECT COUNT(*) FROM questions qs WHERE qs.quiz_id = q.id) AS total_questions
            FROM quiz_assignments qa
            JOIN quizzes q ON q.id = qa.quiz_id
            WHERE qa.student_id = ?
            ORDER BY qa.id DESC
            LIMIT 1
            """,
            (student["id"],),
        ).fetchone()

        result_row = None
        current_question = None
        if assignment:
            result_row = conn.execute(
                "SELECT * FROM results WHERE assignment_id = ?",
                (assignment["id"],),
            ).fetchone()

            if assignment["status"] == "In Progress" and assignment["current_question_order"] > 0:
                q_row = conn.execute(
                    """
                    SELECT id, question_order, question_text, option_a, option_b, option_c, option_d, question_type, marks
                    FROM questions
                    WHERE quiz_id = ? AND question_order = ?
                    """,
                    (assignment["quiz_id"], assignment["current_question_order"]),
                ).fetchone()
                if q_row:
                    current_question = dict(q_row)

        return {
            "student": student,
            "assignment": dict(assignment) if assignment else None,
            "current_question": current_question,
            "result": dict(result_row) if result_row else None,
            "messages": [dict(m) for m in messages],
        }
    finally:
        conn.close()


def process_student_sms(
    student_id=None,
    phone_number=None,
    reply_text="",
    quiz_id=None,
    simulation_mode=None,
    current_time=None,
    db_path=None,
):
    """
    Core Quiz State Machine:
    Processes an incoming SMS from a feature-phone student:
    - Empty input -> polite prompt
    - START -> checks deadline, begins Q1, sends Q1 via SimulatedSMSGateway
    - A/B/C/D (case-insensitive) -> checks deadline, prevents duplicates, evaluates answer,
      saves to student_answers, updates results, sends feedback + next question or final score.
    - Invalid input -> sends clear guidance without advancing question.
    """
    student = get_student_by_id_or_phone(student_id=student_id, phone_number=phone_number, db_path=db_path)
    if not student:
        raise ValueError("Student not found. Please select or register a valid student phone number.")

    gateway = SimulatedSMSGateway(mode=simulation_mode, db_path=db_path)
    raw_reply = (reply_text or "").strip()

    if not raw_reply:
        outbound = gateway.send_sms(
            phone_number=student["phone_number"],
            message_text="Empty reply. Send START to begin a quiz or reply A, B, C, or D.",
            quiz_id=quiz_id,
            student_id=student["id"],
            student_name=student["name"],
            force_initial_fail=False,
        )
        return {"status": "empty", "outbound_messages": [outbound]}

    conn = get_connection(db_path)
    try:
        if quiz_id:
            assignment = conn.execute(
                """
                SELECT qa.*, q.title AS quiz_title, q.deadline
                FROM quiz_assignments qa
                JOIN quizzes q ON q.id = qa.quiz_id
                WHERE qa.student_id = ? AND qa.quiz_id = ?
                """,
                (student["id"], quiz_id),
            ).fetchone()
        else:
            assignment = conn.execute(
                """
                SELECT qa.*, q.title AS quiz_title, q.deadline
                FROM quiz_assignments qa
                JOIN quizzes q ON q.id = qa.quiz_id
                WHERE qa.student_id = ?
                ORDER BY qa.id DESC
                LIMIT 1
                """,
                (student["id"],),
            ).fetchone()

        gateway.log_inbound_sms(
            phone_number=student["phone_number"],
            message_text=raw_reply,
            quiz_id=assignment["quiz_id"] if assignment else quiz_id,
            student_id=student["id"],
            student_name=student["name"],
        )

        if not assignment:
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text="No quiz is currently assigned to your number. Ask your teacher to send a quiz.",
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "no_assignment", "outbound_messages": [outbound]}

        target_quiz_id = assignment["quiz_id"]
        questions = conn.execute(
            """
            SELECT * FROM questions
            WHERE quiz_id = ?
            ORDER BY question_order ASC, id ASC
            """,
            (target_quiz_id,),
        ).fetchall()

        if not questions:
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text="This quiz has no questions yet. Please contact your teacher.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "no_questions", "outbound_messages": [outbound]}

        now_dt = current_time or datetime.now(timezone.utc)
        deadline_dt = parse_iso_datetime(assignment["deadline"])
        is_late = now_dt > deadline_dt
        normalized = raw_reply.upper()

        if is_late and assignment["status"] != "Completed":
            conn.execute(
                "UPDATE quiz_assignments SET status = 'Late' WHERE id = ?",
                (assignment["id"],),
            )
            conn.commit()
            recalculate_assignment_result(assignment["id"], db_path=db_path)
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=f"Late response rejected. Deadline for {assignment['quiz_title']} has passed.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "late", "outbound_messages": [outbound]}

        if normalized == "START":
            if assignment["status"] == "Completed":
                res = recalculate_assignment_result(assignment["id"], db_path=db_path)
                outbound = gateway.send_sms(
                    phone_number=student["phone_number"],
                    message_text=(
                        f"Quiz completed. Your score is available. "
                        f"Score: {res['total_score']}/{res['max_score']} ({res['percentage']:.0f}%)"
                    ),
                    quiz_id=target_quiz_id,
                    student_id=student["id"],
                    student_name=student["name"],
                    force_initial_fail=False,
                )
                return {"status": "already_completed", "outbound_messages": [outbound], "result": res}

            next_order = assignment["current_question_order"] if assignment["current_question_order"] >= 1 else 1
            if assignment["status"] in ("Assigned", "No Response"):
                conn.execute(
                    """
                    UPDATE quiz_assignments
                    SET status = 'In Progress', current_question_order = ?, started_at = COALESCE(started_at, ?)
                    WHERE id = ?
                    """,
                    (next_order, utc_now_iso(), assignment["id"]),
                )
                conn.commit()
                recalculate_assignment_result(assignment["id"], db_path=db_path)

            q_row = next((q for q in questions if q["question_order"] == next_order), questions[0])
            q_sms = format_question_sms(q_row["question_order"], len(questions), q_row)
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=q_sms,
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
            )
            return {"status": "started", "outbound_messages": [outbound]}

        if assignment["status"] == "Completed":
            res = recalculate_assignment_result(assignment["id"], db_path=db_path)
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=(
                    f"Duplicate reply ignored. Quiz completed. Your score is available. "
                    f"Score: {res['total_score']}/{res['max_score']} ({res['percentage']:.0f}%)"
                ),
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "duplicate_ignored", "outbound_messages": [outbound], "result": res}

        if assignment["current_question_order"] < 1:
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=f"Please reply START first to begin {assignment['quiz_title']}.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "awaiting_start", "outbound_messages": [outbound]}

        current_order = assignment["current_question_order"]
        current_q = next((q for q in questions if q["question_order"] == current_order), None)
        if not current_q:
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text="Question sequence error. Please reply START to resume.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "error", "outbound_messages": [outbound]}

        q_type = current_q["question_type"] if "question_type" in current_q.keys() else "MCQ"
        if q_type == "TF":
            if normalized in ("T", "TRUE"):
                normalized = "A"
            elif normalized in ("F", "FALSE"):
                normalized = "B"
            if normalized not in ("A", "B"):
                outbound = gateway.send_sms(
                    phone_number=student["phone_number"],
                    message_text="True/False question: reply A (True) or B (False).",
                    quiz_id=target_quiz_id,
                    student_id=student["id"],
                    student_name=student["name"],
                    force_initial_fail=False,
                )
                return {"status": "invalid_answer", "outbound_messages": [outbound]}
        elif normalized not in ("A", "B", "C", "D"):
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=f"Invalid answer '{raw_reply[:16]}'. Please reply A, B, C, or D.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "invalid_answer", "outbound_messages": [outbound]}

        dup = conn.execute(
            "SELECT id FROM student_answers WHERE assignment_id = ? AND question_id = ?",
            (assignment["id"], current_q["id"]),
        ).fetchone()
        if dup:
            outbound = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text="Duplicate answer ignored for this question.",
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            return {"status": "duplicate_ignored", "outbound_messages": [outbound]}

        is_correct = 1 if normalized == current_q["correct_option"] else 0
        marks_awarded = current_q["marks"] if is_correct else 0

        conn.execute(
            """
            INSERT INTO student_answers (
                assignment_id, quiz_id, student_id, question_id,
                selected_option, is_correct, marks_awarded, is_late, answered_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (
                assignment["id"],
                target_quiz_id,
                student["id"],
                current_q["id"],
                normalized,
                is_correct,
                marks_awarded,
                utc_now_iso(),
            ),
        )
        conn.commit()

        feedback_msg = (
            "Correct! Your answer has been recorded successfully."
            if is_correct
            else f"Incorrect. Correct answer: {current_q['correct_option']}. Your answer has been recorded successfully."
        )

        outbound_messages = []
        fb_sms = gateway.send_sms(
            phone_number=student["phone_number"],
            message_text=feedback_msg,
            quiz_id=target_quiz_id,
            student_id=student["id"],
            student_name=student["name"],
            force_initial_fail=False,
        )
        outbound_messages.append(fb_sms)

        next_q = next((q for q in questions if q["question_order"] > current_order), None)
        if next_q:
            conn.execute(
                "UPDATE quiz_assignments SET current_question_order = ?, status = 'In Progress' WHERE id = ?",
                (next_q["question_order"], assignment["id"]),
            )
            conn.commit()
            res = recalculate_assignment_result(assignment["id"], db_path=db_path)

            q_sms = format_question_sms(next_q["question_order"], len(questions), next_q)
            next_sms = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=q_sms,
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
            )
            outbound_messages.append(next_sms)
            return {
                "status": "answered",
                "is_correct": bool(is_correct),
                "correct_option": current_q["correct_option"],
                "outbound_messages": outbound_messages,
                "result": res,
            }
        else:
            conn.execute(
                """
                UPDATE quiz_assignments
                SET status = 'Completed', current_question_order = ?, completed_at = ?
                WHERE id = ?
                """,
                (len(questions), utc_now_iso(), assignment["id"]),
            )
            conn.commit()
            res = recalculate_assignment_result(assignment["id"], db_path=db_path)

            final_msg = (
                f"Quiz completed. Your score is available. "
                f"Score: {res['total_score']}/{res['max_score']} ({res['percentage']:.0f}%)"
            )
            final_sms = gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=final_msg,
                quiz_id=target_quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
            outbound_messages.append(final_sms)
            return {
                "status": "completed",
                "is_correct": bool(is_correct),
                "correct_option": current_q["correct_option"],
                "outbound_messages": outbound_messages,
                "result": res,
            }
    finally:
        conn.close()


def get_student_dashboard_quizzes(student_id, db_path=None):
    """
    Return the logged-in student's profile, all published/active quizzes,
    their current progress, answered questions, and final scores.
    Never reveals answers to unattempted questions on incomplete quizzes.
    """
    student = get_student_by_id_or_phone(student_id=student_id, db_path=db_path)
    if not student:
        raise ValueError("Student account not found.")

    conn = get_connection(db_path)
    try:
        quiz_rows = conn.execute(
            """
            SELECT q.*, t.name AS teacher_name
            FROM quizzes q
            JOIN teachers t ON t.id = q.teacher_id
            WHERE q.status != 'Draft'
            ORDER BY q.id DESC
            """
        ).fetchall()

        now_dt = datetime.now(timezone.utc)
        quizzes_out = []

        for q_row in quiz_rows:
            quiz_id = q_row["id"]
            questions = conn.execute(
                """
                SELECT id, quiz_id, question_order, question_text,
                       option_a, option_b, option_c, option_d,
                       correct_option, question_type, explanation, marks
                FROM questions
                WHERE quiz_id = ?
                ORDER BY question_order ASC, id ASC
                """,
                (quiz_id,),
            ).fetchall()
            if not questions:
                continue

            assignment = conn.execute(
                "SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?",
                (quiz_id, student_id),
            ).fetchone()

            answers_rows = conn.execute(
                """
                SELECT question_id, selected_option, is_correct, marks_awarded, answered_at
                FROM student_answers
                WHERE quiz_id = ? AND student_id = ?
                """,
                (quiz_id, student_id),
            ).fetchall()
            answers_by_qid = {row["question_id"]: dict(row) for row in answers_rows}

            result_row = None
            if assignment:
                result_row = conn.execute(
                    "SELECT * FROM results WHERE assignment_id = ?", (assignment["id"],)
                ).fetchone()

            deadline_dt = parse_iso_datetime(q_row["deadline"])
            is_deadline_passed = now_dt > deadline_dt
            status = assignment["status"] if assignment else ("Late" if is_deadline_passed else "Available")
            is_completed = status == "Completed"

            safe_questions = []
            for item in questions:
                ans = answers_by_qid.get(item["id"])
                q_payload = {
                    "id": item["id"],
                    "question_order": item["question_order"],
                    "question_text": item["question_text"],
                    "option_a": item["option_a"],
                    "option_b": item["option_b"],
                    "option_c": item["option_c"],
                    "option_d": item["option_d"],
                    "question_type": item["question_type"] or "MCQ",
                    "marks": item["marks"],
                    "answered": ans is not None,
                    "selected_option": ans["selected_option"] if ans else None,
                    "is_correct": bool(ans["is_correct"]) if ans else None,
                }
                if ans is not None or is_completed:
                    q_payload["correct_option"] = item["correct_option"]
                    q_payload["explanation"] = item["explanation"] or ""
                safe_questions.append(q_payload)

            answered_count = len(answers_by_qid)
            total_questions = len(safe_questions)
            next_unanswered = next((sq for sq in safe_questions if not sq["answered"]), None)

            correct_count = sum(1 for a in answers_by_qid.values() if a["is_correct"] == 1)
            incorrect_count = sum(1 for a in answers_by_qid.values() if a["is_correct"] == 0)
            total_score = sum(a["marks_awarded"] for a in answers_by_qid.values())
            max_score = sum(sq["marks"] for sq in safe_questions)
            percentage = round((total_score / max_score) * 100.0, 2) if max_score > 0 else 0.0

            if result_row:
                correct_count = result_row["correct_answers"]
                incorrect_count = result_row["incorrect_answers"]
                total_score = result_row["total_score"]
                max_score = result_row["max_score"]
                percentage = result_row["percentage"]

            quizzes_out.append(
                {
                    "id": quiz_id,
                    "title": q_row["title"],
                    "subject": q_row["subject"],
                    "topic": q_row["topic"] or q_row["subject"],
                    "difficulty": q_row["difficulty"] or "Medium",
                    "duration_minutes": q_row["duration_minutes"] or 15,
                    "deadline": q_row["deadline"],
                    "is_deadline_passed": is_deadline_passed,
                    "total_marks": max_score,
                    "total_questions": total_questions,
                    "answered_count": answered_count,
                    "submission_status": status,
                    "current_question_order": (
                        next_unanswered["question_order"]
                        if next_unanswered
                        else total_questions
                    ),
                    "score_summary": {
                        "correct_answers": correct_count,
                        "incorrect_answers": incorrect_count,
                        "total_score": total_score,
                        "max_score": max_score,
                        "percentage": percentage,
                    },
                    "questions": safe_questions,
                }
            )

        return {"student": student, "quizzes": quizzes_out}
    finally:
        conn.close()


def start_student_dashboard_quiz(student_id, quiz_id, db_path=None):
    """Initialize or resume a quiz from the Student Dashboard and log Q1 SMS if newly started."""
    student = get_student_by_id_or_phone(student_id=student_id, db_path=db_path)
    if not student:
        raise ValueError("Student account not found.")

    quiz = get_quiz_with_questions(quiz_id, db_path=db_path)
    if not quiz or quiz.get("status") == "Draft":
        raise ValueError("Quiz not found or not published yet.")
    if not quiz["questions"]:
        raise ValueError("This quiz has no questions yet.")

    now_dt = datetime.now(timezone.utc)
    deadline_dt = parse_iso_datetime(quiz["deadline"])
    now_iso = utc_now_iso()
    first_q = quiz["questions"][0]
    should_log_start_sms = False
    assignment_id = None

    conn = get_connection(db_path)
    try:
        assignment = conn.execute(
            "SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?",
            (quiz_id, student_id),
        ).fetchone()

        if now_dt > deadline_dt and (not assignment or assignment["status"] != "Completed"):
            if assignment:
                conn.execute("UPDATE quiz_assignments SET status = 'Late' WHERE id = ?", (assignment["id"],))
                conn.commit()
            raise ValueError(f"Deadline for '{quiz['title']}' has passed.")

        if not assignment:
            cur = conn.execute(
                """
                INSERT INTO quiz_assignments (
                    quiz_id, student_id, status, current_question_order, started_at, assigned_at
                )
                VALUES (?, ?, 'In Progress', 1, ?, ?)
                """,
                (quiz_id, student_id, now_iso, now_iso),
            )
            assignment_id = cur.lastrowid
            should_log_start_sms = True
        else:
            assignment_id = assignment["id"]
            if assignment["status"] in ("Assigned", "No Response"):
                conn.execute(
                    """
                    UPDATE quiz_assignments
                    SET status = 'In Progress', current_question_order = 1,
                        started_at = COALESCE(started_at, ?)
                    WHERE id = ?
                    """,
                    (now_iso, assignment_id),
                )
                should_log_start_sms = True
        conn.commit()
    finally:
        conn.close()

    recalculate_assignment_result(assignment_id, db_path=db_path)

    if should_log_start_sms:
        gateway = SimulatedSMSGateway(mode="fast", db_path=db_path)
        gateway.send_sms(
            phone_number=student["phone_number"],
            message_text=format_question_sms(1, len(quiz["questions"]), first_q),
            quiz_id=quiz_id,
            student_id=student["id"],
            student_name=student["name"],
            force_initial_fail=False,
        )

    dashboard = get_student_dashboard_quizzes(student_id, db_path=db_path)
    target = next((q for q in dashboard["quizzes"] if q["id"] == quiz_id), None)
    return {"student": dashboard["student"], "quiz": target}


def answer_student_dashboard_question(student_id, quiz_id, question_id, selected_option, db_path=None):
    """Submit and grade a single question from the Student Dashboard interactive quiz runner."""
    student = get_student_by_id_or_phone(student_id=student_id, db_path=db_path)
    if not student:
        raise ValueError("Student account not found.")

    quiz = get_quiz_with_questions(quiz_id, db_path=db_path)
    if not quiz or quiz.get("status") == "Draft":
        raise ValueError("Quiz not found or not published.")

    question = next((q for q in quiz["questions"] if q["id"] == question_id), None)
    if not question:
        raise ValueError("Question not found in this quiz.")

    q_type = question.get("question_type", "MCQ")
    choice = str(selected_option or "").strip().upper()
    allowed = ("A", "B") if q_type == "TF" else ("A", "B", "C", "D")
    if choice not in allowed:
        raise ValueError(f"Please select a valid answer ({', '.join(allowed)}).")

    now_dt = datetime.now(timezone.utc)
    deadline_dt = parse_iso_datetime(quiz["deadline"])
    now_iso = utc_now_iso()
    assignment_id = None
    quiz_completed_now = False
    next_q = None

    conn = get_connection(db_path)
    try:
        assignment = conn.execute(
            "SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?",
            (quiz_id, student_id),
        ).fetchone()

        if now_dt > deadline_dt and (not assignment or assignment["status"] != "Completed"):
            if assignment:
                conn.execute("UPDATE quiz_assignments SET status = 'Late' WHERE id = ?", (assignment["id"],))
                conn.commit()
            raise ValueError(f"Deadline for '{quiz['title']}' has passed.")

        if assignment and assignment["status"] == "Completed":
            raise ValueError("This quiz has already been completed.")

        if not assignment:
            cur = conn.execute(
                """
                INSERT INTO quiz_assignments (
                    quiz_id, student_id, status, current_question_order, started_at, assigned_at
                )
                VALUES (?, ?, 'In Progress', ?, ?, ?)
                """,
                (quiz_id, student_id, question["question_order"], now_iso, now_iso),
            )
            assignment_id = cur.lastrowid
        else:
            assignment_id = assignment["id"]

        dup = conn.execute(
            "SELECT id FROM student_answers WHERE assignment_id = ? AND question_id = ?",
            (assignment_id, question["id"]),
        ).fetchone()
        if dup:
            raise ValueError("You have already submitted an answer for this question.")

        is_correct = 1 if choice == question["correct_option"] else 0
        marks_awarded = question["marks"] if is_correct else 0

        conn.execute(
            """
            INSERT INTO student_answers (
                assignment_id, quiz_id, student_id, question_id,
                selected_option, is_correct, marks_awarded, is_late, answered_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
            """,
            (assignment_id, quiz_id, student_id, question["id"], choice, is_correct, marks_awarded, now_iso),
        )

        answered_ids = {
            r["question_id"]
            for r in conn.execute(
                "SELECT question_id FROM student_answers WHERE assignment_id = ?", (assignment_id,)
            ).fetchall()
        }
        next_q = next((q for q in quiz["questions"] if q["id"] not in answered_ids), None)

        if next_q:
            conn.execute(
                "UPDATE quiz_assignments SET status = 'In Progress', current_question_order = ?, started_at = COALESCE(started_at, ?) WHERE id = ?",
                (next_q["question_order"], now_iso, assignment_id),
            )
        else:
            quiz_completed_now = True
            conn.execute(
                "UPDATE quiz_assignments SET status = 'Completed', current_question_order = ?, started_at = COALESCE(started_at, ?), completed_at = ? WHERE id = ?",
                (len(quiz["questions"]), now_iso, now_iso, assignment_id),
            )

        conn.commit()
    finally:
        conn.close()

    res = recalculate_assignment_result(assignment_id, db_path=db_path)

    gateway = SimulatedSMSGateway(mode="fast", db_path=db_path)
    sms_notifications = []
    confirm_msg = (
        "Correct! Your answer has been recorded successfully."
        if is_correct
        else f"Incorrect. Correct answer: {question['correct_option']}. Your answer has been recorded successfully."
    )
    sms_notifications.append(
        gateway.send_sms(
            phone_number=student["phone_number"],
            message_text=confirm_msg,
            quiz_id=quiz_id,
            student_id=student["id"],
            student_name=student["name"],
            force_initial_fail=False,
        )
    )
    if quiz_completed_now:
        sms_notifications.append(
            gateway.send_sms(
                phone_number=student["phone_number"],
                message_text=(
                    f"Quiz completed. Your score is available. "
                    f"Score: {res['total_score']}/{res['max_score']} ({res['percentage']:.0f}%)"
                ),
                quiz_id=quiz_id,
                student_id=student["id"],
                student_name=student["name"],
                force_initial_fail=False,
            )
        )

    dashboard = get_student_dashboard_quizzes(student_id, db_path=db_path)
    updated_quiz = next((q for q in dashboard["quizzes"] if q["id"] == quiz_id), None)

    return {
        "question_id": question["id"],
        "selected_option": choice,
        "correct_option": question["correct_option"],
        "is_correct": bool(is_correct),
        "explanation": question.get("explanation") or "",
        "completed": quiz_completed_now,
        "result": res,
        "quiz": updated_quiz,
        "sms_notifications": sms_notifications,
    }


def submit_web_quiz(share_token, student_id=None, phone_number=None, answers_map=None, db_path=None):
    """
    Evaluate and persist a student's submission made via the responsive Web Quiz Link.
    Prevents duplicate submissions, enforces quiz deadline, and updates `results`.
    """
    quiz = get_quiz_by_share_token(share_token, db_path=db_path)
    if not quiz:
        raise ValueError("Invalid or unknown quiz link.")
    if quiz.get("status") == "Draft":
        raise ValueError("This quiz has not been published by the teacher yet.")

    student = get_student_by_id_or_phone(student_id=student_id, phone_number=phone_number, db_path=db_path)
    if not student:
        raise ValueError("Student not found. Please select your registered student profile or phone number.")

    now_dt = datetime.now(timezone.utc)
    deadline_dt = parse_iso_datetime(quiz["deadline"])
    if now_dt > deadline_dt:
        raise ValueError(f"Deadline for '{quiz['title']}' has passed. Late submissions are closed.")

    if not isinstance(answers_map, dict) or not answers_map:
        raise ValueError("Please select an answer for each question before submitting.")

    conn = get_connection(db_path)
    try:
        assignment = conn.execute(
            "SELECT * FROM quiz_assignments WHERE quiz_id = ? AND student_id = ?",
            (quiz["id"], student["id"]),
        ).fetchone()

        if assignment and assignment["status"] == "Completed":
            raise ValueError("Duplicate submission blocked: you have already completed this quiz.")

        now_iso = utc_now_iso()
        if not assignment:
            cur = conn.execute(
                """
                INSERT INTO quiz_assignments (quiz_id, student_id, status, current_question_order, started_at, assigned_at)
                VALUES (?, ?, 'In Progress', 1, ?, ?)
                """,
                (quiz["id"], student["id"], now_iso, now_iso),
            )
            assignment_id = cur.lastrowid
        else:
            assignment_id = assignment["id"]

        feedback = []
        for q in quiz["questions"]:
            qid_str = str(q["id"])
            raw_choice = str(answers_map.get(qid_str) or answers_map.get(q["id"]) or "").strip().upper()
            q_type = q.get("question_type", "MCQ")
            allowed = ("A", "B") if q_type == "TF" else ("A", "B", "C", "D")
            if raw_choice not in allowed:
                raise ValueError(f"Please select a valid answer for Question {q['question_order']}.")

            dup = conn.execute(
                "SELECT id FROM student_answers WHERE assignment_id = ? AND question_id = ?",
                (assignment_id, q["id"]),
            ).fetchone()
            if dup:
                raise ValueError("Duplicate answer detected for this assignment.")

            is_correct = 1 if raw_choice == q["correct_option"] else 0
            marks_awarded = q["marks"] if is_correct else 0
            conn.execute(
                """
                INSERT INTO student_answers (
                    assignment_id, quiz_id, student_id, question_id,
                    selected_option, is_correct, marks_awarded, is_late, answered_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (assignment_id, quiz["id"], student["id"], q["id"], raw_choice, is_correct, marks_awarded, now_iso),
            )
            feedback.append(
                {
                    "question_id": q["id"],
                    "question_order": q["question_order"],
                    "question_text": q["question_text"],
                    "selected_option": raw_choice,
                    "correct_option": q["correct_option"],
                    "is_correct": bool(is_correct),
                    "explanation": q.get("explanation") or "",
                }
            )

        conn.execute(
            """
            UPDATE quiz_assignments
            SET status = 'Completed', current_question_order = ?, started_at = COALESCE(started_at, ?), completed_at = ?
            WHERE id = ?
            """,
            (len(quiz["questions"]), now_iso, now_iso, assignment_id),
        )
        conn.commit()
    finally:
        conn.close()

    res = recalculate_assignment_result(assignment_id, db_path=db_path)
    return {
        "quiz_title": quiz["title"],
        "student_name": student["name"],
        "result": res,
        "feedback": feedback,
    }

