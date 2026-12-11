"""
sms_gateway.py
SIMULATED SMS GATEWAY
---------------------
Simulates SMS dispatch for low-connectivity rural feature phones without
requiring any paid SMS provider or external network API.

Key rules implemented:
1. Strict 160-character SMS length limit on every outgoing message.
2. Configurable simulation modes ('fast', 'realistic', 'deterministic_demo').
3. Random delivery delays (measured in milliseconds).
4. Occasional delivery failures.
5. Exactly ONE automatic retry when a message fails.
6. Clear tracking of statuses: Pending, Delivered, Failed, Retried, Retry Failed.
7. Persistent logging inside the SQLite sms_logs table.
"""

import os
import random
import time
from database import get_connection, utc_now_iso

MAX_SMS_LENGTH = 160
GATEWAY_LABEL = "SIMULATED SMS GATEWAY"


def validate_sms_message(message_text):
    """
    Validate that an SMS message is non-empty and fits within the 160-character GSM limit.
    Returns (is_valid, reason).
    """
    text = " ".join((message_text or "").strip().split())
    if not text:
        return False, "SMS message content cannot be empty."
    if len(text) > MAX_SMS_LENGTH:
        return (
            False,
            f"SMS exceeds the {MAX_SMS_LENGTH}-character limit ({len(text)} chars). Please shorten the message.",
        )
    return True, ""


def enforce_sms_limit(message_text):
    """
    Ensure every outgoing SMS fits inside the 160-character GSM standard limit.
    If a message exceeds 160 characters, it is cleanly compacted with '...'
    so length is strictly <= 160.
    """
    text = " ".join((message_text or "").strip().split())
    if len(text) <= MAX_SMS_LENGTH:
        return text
    return text[: MAX_SMS_LENGTH - 3].rstrip() + "..."


def format_question_sms(question_order, total_questions, question_row):
    """
    Format an MCQ or True/False question to fit comfortably within 160 characters.
    Progressively compacts optional suffix or long text while preserving answer choices.
    """
    q_text = question_row["question_text"].strip()
    a = (question_row["option_a"] or "").strip()
    b = (question_row["option_b"] or "").strip()
    c = (question_row["option_c"] or "").strip()
    d = (question_row["option_d"] or "").strip()
    q_type = question_row["question_type"] if "question_type" in question_row.keys() else "MCQ"

    if q_type == "TF" or (not c and not d):
        options_part = f" A){a or 'True'} B){b or 'False'}"
        full = f"Q{question_order}/{total_questions}: {q_text}{options_part} Reply A or B."
        if len(full) <= MAX_SMS_LENGTH:
            return full
        without_hint = f"Q{question_order}/{total_questions}: {q_text}{options_part}"
        if len(without_hint) <= MAX_SMS_LENGTH:
            return without_hint
        prefix = f"Q{question_order}/{total_questions}: "
        allowed_q = MAX_SMS_LENGTH - len(prefix) - len(options_part)
        if allowed_q >= 12:
            return f"{prefix}{q_text[: allowed_q - 2].rstrip()}..{options_part}"
        return enforce_sms_limit(without_hint)

    full = f"Q{question_order}/{total_questions}: {q_text} A){a} B){b} C){c} D){d} Reply A, B, C or D."
    if len(full) <= MAX_SMS_LENGTH:
        return full

    short_hint = f"Q{question_order}/{total_questions}: {q_text} A){a} B){b} C){c} D){d} Reply A-D"
    if len(short_hint) <= MAX_SMS_LENGTH:
        return short_hint

    without_hint = f"Q{question_order}/{total_questions}: {q_text} A){a} B){b} C){c} D){d}"
    if len(without_hint) <= MAX_SMS_LENGTH:
        return without_hint

    options_part = f" A){a} B){b} C){c} D){d}"
    prefix = f"Q{question_order}/{total_questions}: "
    allowed_q = MAX_SMS_LENGTH - len(prefix) - len(options_part)
    if allowed_q >= 12:
        short_q = q_text[: allowed_q - 2].rstrip() + ".."
        return f"{prefix}{short_q}{options_part}"

    return enforce_sms_limit(without_hint)


class SimulatedSMSGateway:
    """
    Simulated SMS Gateway handling delays, failures, single-retry logic,
    160-character enforcement, and SQLite logging.
    """

    def __init__(self, mode=None, rng=None, db_path=None):
        self.mode = mode or os.environ.get("SMS_SIMULATION_MODE", "fast")
        self.rng = rng or random.Random()
        self.db_path = db_path

    def send_sms(
        self,
        phone_number,
        message_text,
        quiz_id=None,
        student_id=None,
        student_name="",
        force_initial_fail=None,
        force_retry_fail=None,
        failure_rate=0.18,
        error_type="",
        is_test_log=0,
    ):
        """
        Simulate sending an SMS message with optional delay, failure, and 1 retry.
        """
        formatted_msg = enforce_sms_limit(message_text)
        valid_len, len_reason = validate_sms_message(formatted_msg)
        if not valid_len:
            raise ValueError(len_reason)
        char_count = len(formatted_msg)

        initial_delay = self._simulate_delay()

        if force_initial_fail is not None:
            initial_failed = bool(force_initial_fail)
        elif self.mode == "deterministic_demo":
            initial_failed = phone_number.endswith("4") or phone_number.endswith("3")
        else:
            initial_failed = self.rng.random() < failure_rate

        retry_count = 0
        error_reason = ""
        resolved_error_type = error_type
        total_delay = initial_delay

        if not initial_failed:
            delivery_status = "Delivered"
        else:
            # Failed on first try -> Retry EXACTLY ONCE
            retry_count = 1
            retry_delay = self._simulate_delay(is_retry=True)
            total_delay += retry_delay

            if force_retry_fail is not None:
                retry_failed = bool(force_retry_fail)
            elif self.mode == "deterministic_demo":
                retry_failed = phone_number.endswith("4")
            else:
                retry_failed = self.rng.random() < 0.35

            if retry_failed:
                delivery_status = "Retry Failed"
                resolved_error_type = resolved_error_type or "Network Unavailable"
                error_reason = "Simulated rural tower signal loss (failed after 1 retry)"
            else:
                delivery_status = "Retried"
                resolved_error_type = resolved_error_type or "Transient Signal Delay"
                error_reason = "Initial delivery failed; succeeded on 1 automatic retry"

        attempt_number = retry_count + 1
        log_id = self._save_log(
            quiz_id=quiz_id,
            student_id=student_id,
            student_name=student_name,
            phone_number=phone_number,
            direction="OUTBOUND",
            message_text=formatted_msg,
            char_count=char_count,
            delivery_status=delivery_status,
            delay_ms=total_delay,
            retry_count=retry_count,
            attempt_number=attempt_number,
            error_type=resolved_error_type,
            error_reason=error_reason,
            is_test_log=is_test_log,
        )

        return {
            "id": log_id,
            "gateway_label": GATEWAY_LABEL,
            "phone_number": phone_number,
            "student_name": student_name,
            "direction": "OUTBOUND",
            "message_text": formatted_msg,
            "char_count": char_count,
            "delivery_status": delivery_status,
            "delay_ms": total_delay,
            "retry_count": retry_count,
            "attempt_number": attempt_number,
            "error_type": resolved_error_type,
            "error_reason": error_reason,
            "is_test_log": int(is_test_log),
        }

    def log_inbound_sms(self, phone_number, message_text, quiz_id=None, student_id=None, student_name=""):
        """Record an incoming SMS reply sent by a student from their feature phone."""
        clean_msg = enforce_sms_limit(message_text)
        log_id = self._save_log(
            quiz_id=quiz_id,
            student_id=student_id,
            student_name=student_name,
            phone_number=phone_number,
            direction="INBOUND",
            message_text=clean_msg,
            char_count=len(clean_msg),
            delivery_status="Received",
            delay_ms=0,
            retry_count=0,
            attempt_number=1,
            error_type="",
            error_reason="",
            is_test_log=0,
        )
        return {
            "id": log_id,
            "gateway_label": GATEWAY_LABEL,
            "phone_number": phone_number,
            "direction": "INBOUND",
            "message_text": clean_msg,
            "char_count": len(clean_msg),
            "delivery_status": "Received",
        }

    def _simulate_delay(self, is_retry=False):
        if is_retry:
            delay_ms = self.rng.randint(350, 1200)
        else:
            delay_ms = self.rng.randint(40, 1100)

        if self.mode == "realistic":
            time.sleep(min(delay_ms / 1000.0, 0.5))

        return delay_ms

    def _save_log(
        self,
        quiz_id,
        student_id,
        student_name,
        phone_number,
        direction,
        message_text,
        char_count,
        delivery_status,
        delay_ms,
        retry_count,
        attempt_number,
        error_type,
        error_reason,
        is_test_log=0,
    ):
        """Persist the simulated SMS event into SQLite sms_logs."""
        conn = get_connection(self.db_path)
        try:
            resolved_name = (student_name or "").strip()
            if not resolved_name and student_id is not None:
                row = conn.execute("SELECT name FROM students WHERE id = ?", (student_id,)).fetchone()
                if row:
                    resolved_name = row["name"]

            cur = conn.execute(
                """
                INSERT INTO sms_logs (
                    quiz_id, student_id, student_name, phone_number, direction, message_text, char_count,
                    delivery_status, delay_ms, retry_count, attempt_number, gateway_label,
                    error_type, error_reason, is_test_log, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    quiz_id,
                    student_id,
                    resolved_name,
                    phone_number,
                    direction,
                    message_text,
                    char_count,
                    delivery_status,
                    delay_ms,
                    retry_count,
                    attempt_number,
                    GATEWAY_LABEL,
                    error_type or "",
                    error_reason or "",
                    int(is_test_log),
                    utc_now_iso(),
                ),
            )
            conn.commit()
            return cur.lastrowid
        finally:
            conn.close()
