"""
error_simulator.py
Simulated SMS Gateway error testing & single-retry verification engine.
Never sends real SMS messages or touches student quiz scores.

Implements:
1. Invalid Phone Number -> Failed (Attempt 1, Retry 0)
2. Network Unavailable -> Failed (Attempt 2, Retry 1)
3. Message Delivery Timeout -> Delayed / Failed (Attempt 2, Retry 1)
4. Message Too Long (> 160 chars) -> Validated & Rejected Before Delivery (Attempt 1, Retry 0)
5. Successful & Delayed test messages + Reset Test Logs
"""

from database import get_connection, utc_now_iso
from sms_gateway import GATEWAY_LABEL, MAX_SMS_LENGTH, validate_sms_message

OVERLONG_TEST_MESSAGE = (
    "SIMULATED TEST QUIZ QUESTION: Which renewable energy source converts sunlight directly "
    "into electricity using photovoltaic silicon panels across rural village microgrids and community schools? "
    "Reply A, B, C, or D before the evening deadline."
)

ERROR_ALERT_MESSAGES = {
    "invalid_phone": "SMS Failed: Invalid phone number. Please check the student contact details.",
    "network_unavailable": "SMS Failed: Network unavailable. The system is attempting one retry.",
    "delivery_timeout": "SMS Delayed: Delivery confirmation timed out. Please check the gateway status.",
    "message_too_long": "SMS Failed: Message exceeds 160 characters. Please shorten the message.",
}


def _resolve_target_student(student_id=None, db_path=None):
    """Fetch the selected student or fall back to the demo student (Kavita Verma or first student)."""
    conn = get_connection(db_path)
    try:
        row = None
        if student_id is not None:
            row = conn.execute(
                "SELECT id, name, phone_number, grade, village, email, username FROM students WHERE id = ?",
                (student_id,),
            ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT id, name, phone_number, grade, village, email, username FROM students WHERE phone_number LIKE '%00005' LIMIT 1"
            ).fetchone()
        if not row:
            row = conn.execute(
                "SELECT id, name, phone_number, grade, village, email, username FROM students ORDER BY id ASC LIMIT 1"
            ).fetchone()
        if not row:
            raise ValueError("No student found in database for SMS testing.")
        return dict(row)
    finally:
        conn.close()


def _insert_test_sms_log(
    student,
    phone_number,
    message_text,
    char_count,
    delivery_status,
    delay_ms,
    retry_count,
    attempt_number,
    error_type,
    error_reason,
    quiz_id=None,
    db_path=None,
):
    conn = get_connection(db_path)
    try:
        created_at = utc_now_iso()
        cur = conn.execute(
            """
            INSERT INTO sms_logs (
                quiz_id, student_id, student_name, phone_number, direction,
                message_text, char_count, delivery_status, delay_ms,
                retry_count, attempt_number, gateway_label, error_type,
                error_reason, is_test_log, created_at
            )
            VALUES (?, ?, ?, ?, 'OUTBOUND', ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                quiz_id,
                student["id"],
                student["name"],
                phone_number,
                message_text,
                char_count,
                delivery_status,
                delay_ms,
                retry_count,
                attempt_number,
                GATEWAY_LABEL,
                error_type,
                error_reason,
                created_at,
            ),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM sms_logs WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def _run_error_case(case_key, student, db_path=None):
    """Execute one of the 4 required SMS error simulation cases and store it in sms_logs."""
    if case_key == "invalid_phone":
        msg = "You have received a new quiz. Reply START to begin."
        record = _insert_test_sms_log(
            student=student,
            phone_number="99-INVALID-NUM",
            message_text=msg,
            char_count=len(msg),
            delivery_status="Failed",
            delay_ms=15,
            retry_count=0,
            attempt_number=1,
            error_type="Invalid Phone Number",
            error_reason="Invalid or missing phone number. Action: Ask the teacher to verify the student's phone number.",
            db_path=db_path,
        )
        return {
            **record,
            "case_key": "invalid_phone",
            "retried": False,
            "alert_message": ERROR_ALERT_MESSAGES["invalid_phone"],
            "status_color": "red",
        }

    if case_key == "network_unavailable":
        msg = "Q1/5: Which gas do plants absorb during photosynthesis? A)Oxygen B)CO2 C)Nitrogen D)Hydrogen"
        record = _insert_test_sms_log(
            student=student,
            phone_number=student["phone_number"],
            message_text=msg,
            char_count=len(msg),
            delivery_status="Failed",
            delay_ms=1450,
            retry_count=1,
            attempt_number=2,
            error_type="Network Unavailable",
            error_reason="SMS gateway could not connect because the network is unavailable. Action: Automatically retry once.",
            db_path=db_path,
        )
        return {
            **record,
            "case_key": "network_unavailable",
            "retried": True,
            "alert_message": ERROR_ALERT_MESSAGES["network_unavailable"],
            "status_color": "red",
        }

    if case_key == "delivery_timeout":
        msg = "Q2/5: Which device works without internet for SMS quizzes? A)Watch B)Feature Phone C)Tablet D)VR"
        record = _insert_test_sms_log(
            student=student,
            phone_number=student["phone_number"],
            message_text=msg,
            char_count=len(msg),
            delivery_status="Delayed / Failed",
            delay_ms=2650,
            retry_count=1,
            attempt_number=2,
            error_type="Message Delivery Timeout",
            error_reason="SMS delivery confirmation was not received within the expected time. Action: Retry once and update the delivery status.",
            db_path=db_path,
        )
        return {
            **record,
            "case_key": "delivery_timeout",
            "retried": True,
            "alert_message": ERROR_ALERT_MESSAGES["delivery_timeout"],
            "status_color": "yellow",
        }

    if case_key == "message_too_long":
        valid_len, validation_reason = validate_sms_message(OVERLONG_TEST_MESSAGE)
        assert not valid_len
        preview = f"[BLOCKED {len(OVERLONG_TEST_MESSAGE)}/{MAX_SMS_LENGTH} chars] {OVERLONG_TEST_MESSAGE[:115]}..."
        record = _insert_test_sms_log(
            student=student,
            phone_number=student["phone_number"],
            message_text=preview,
            char_count=len(OVERLONG_TEST_MESSAGE),
            delivery_status="Failed",
            delay_ms=0,
            retry_count=0,
            attempt_number=1,
            error_type="Message Too Long",
            error_reason="SMS exceeds the 160-character limit. Action: Shorten the message before sending again. (" + validation_reason + ")",
            db_path=db_path,
        )
        return {
            **record,
            "case_key": "message_too_long",
            "retried": False,
            "alert_message": ERROR_ALERT_MESSAGES["message_too_long"],
            "status_color": "red",
        }

    raise ValueError(f"Unknown error simulation case: {case_key}")


def simulate_single_sms_case(case_name, student_id=None, db_path=None):
    """
    Execute a Teacher or Student SMS Gateway test scenario:
    - 'success': Green Delivered test SMS
    - 'failure': Red Failed test SMS (Network Unavailable with 1 retry)
    - 'delayed': Yellow Delayed test SMS (Delivery confirmation timed out with 1 retry)
    - 'all_errors': Creates all 4 required error test messages in SQLite sms_logs
    """
    clean_case = (case_name or "").strip().lower()
    student = _resolve_target_student(student_id=student_id, db_path=db_path)

    if clean_case == "success":
        msg = "You have received a new quiz. Reply START to begin."
        record = _insert_test_sms_log(
            student=student,
            phone_number=student["phone_number"],
            message_text=msg,
            char_count=len(msg),
            delivery_status="Delivered",
            delay_ms=85,
            retry_count=0,
            attempt_number=1,
            error_type="",
            error_reason="Simulated test SMS delivered successfully.",
            db_path=db_path,
        )
        rec_out = {
            **record,
            "case_key": "success",
            "retried": False,
            "alert_message": "SMS Delivered: Test message delivered cleanly within 160 characters.",
            "status_color": "green",
        }
        return {
            "gateway_label": GATEWAY_LABEL,
            "case": "success",
            "student": student,
            "alerts": [rec_out["alert_message"]],
            "records": [rec_out],
        }

    if clean_case == "failure":
        rec = _run_error_case("network_unavailable", student, db_path=db_path)
        return {
            "gateway_label": GATEWAY_LABEL,
            "case": "failure",
            "student": student,
            "alerts": [rec["alert_message"]],
            "records": [rec],
        }

    if clean_case == "delayed":
        msg = "Q1/5: Which renewable energy uses solar panels? A)Coal B)Solar C)Diesel D)Gas Reply A, B, C or D."
        record = _insert_test_sms_log(
            student=student,
            phone_number=student["phone_number"],
            message_text=msg,
            char_count=len(msg),
            delivery_status="Delayed",
            delay_ms=2150,
            retry_count=1,
            attempt_number=2,
            error_type="Message Delivery Timeout",
            error_reason="SMS delivery confirmation was delayed; retried once cleanly.",
            db_path=db_path,
        )
        rec_out = {
            **record,
            "case_key": "delayed",
            "retried": True,
            "alert_message": ERROR_ALERT_MESSAGES["delivery_timeout"],
            "status_color": "yellow",
        }
        return {
            "gateway_label": GATEWAY_LABEL,
            "case": "delayed",
            "student": student,
            "alerts": [rec_out["alert_message"]],
            "records": [rec_out],
        }

    if clean_case == "all_errors":
        records = [
            _run_error_case("invalid_phone", student, db_path=db_path),
            _run_error_case("network_unavailable", student, db_path=db_path),
            _run_error_case("delivery_timeout", student, db_path=db_path),
            _run_error_case("message_too_long", student, db_path=db_path),
        ]
        return {
            "gateway_label": GATEWAY_LABEL,
            "case": "all_errors",
            "student": student,
            "alerts": [r["alert_message"] for r in records],
            "records": records,
        }

    raise ValueError("Invalid test case. Choose success, failure, delayed, or all_errors.")


def list_test_logs(student_id=None, db_path=None):
    """Fetch persisted SMS Gateway test logs from SQLite so results remain after refresh."""
    conn = get_connection(db_path)
    try:
        if student_id is not None:
            rows = conn.execute(
                """
                SELECT l.*, COALESCE(NULLIF(l.student_name, ''), s.name, 'Demo Student') AS student_name
                FROM sms_logs l
                LEFT JOIN students s ON s.id = l.student_id
                WHERE l.is_test_log = 1 AND l.student_id = ?
                ORDER BY l.id DESC
                """,
                (student_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT l.*, COALESCE(NULLIF(l.student_name, ''), s.name, 'Demo Student') AS student_name
                FROM sms_logs l
                LEFT JOIN students s ON s.id = l.student_id
                WHERE l.is_test_log = 1
                ORDER BY l.id DESC
                """
            ).fetchall()
        records = []
        for row in rows:
            item = dict(row)
            status = item.get("delivery_status", "")
            if status in ("Delivered", "Received"):
                item["status_color"] = "green"
            elif status in ("Delayed", "Delayed / Failed", "Pending", "Retried"):
                item["status_color"] = "yellow"
            else:
                item["status_color"] = "red"
            item["retried"] = bool(item.get("retry_count", 0) > 0)
            records.append(item)
        return records
    finally:
        conn.close()


def reset_test_logs(student_id=None, db_path=None):
    """Clear simulated SMS test logs (`is_test_log = 1`) without affecting real quiz scores."""
    conn = get_connection(db_path)
    try:
        if student_id is not None:
            cur = conn.execute("DELETE FROM sms_logs WHERE is_test_log = 1 AND student_id = ?", (student_id,))
        else:
            cur = conn.execute("DELETE FROM sms_logs WHERE is_test_log = 1")
        conn.commit()
        return {"cleared": cur.rowcount}
    finally:
        conn.close()
