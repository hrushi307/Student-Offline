"""
email_service.py
Configurable email notification service for distributing quizzes.
- Reads SMTP settings strictly from environment variables (never hardcoded).
- If SMTP credentials are configured, sends real email via smtplib.
- If SMTP is NOT configured, builds a downloadable/previewable email message
  and clearly logs it as 'Preview Only (SMTP Not Configured)' without claiming
  that any real email was delivered.
"""

from email.message import EmailMessage
import os
import smtplib

from database import get_connection, utc_now_iso


def is_smtp_configured():
    """Return True only when host, username, and password are configured in env."""
    host = (os.environ.get("SMTP_HOST") or "").strip()
    user = (os.environ.get("SMTP_USER") or "").strip()
    password = (os.environ.get("SMTP_PASSWORD") or "").strip()
    return bool(host and user and password)


def build_quiz_email_content(student, quiz, share_url):
    """Build plain-text subject and body for a quiz invitation email."""
    subject = f"Quiz Assignment: {quiz['title']} ({quiz['subject']})"
    body = (
        f"Hello {student['name']},\n\n"
        f"Your teacher has published a new revision quiz for you.\n\n"
        f"Quiz Title: {quiz['title']}\n"
        f"Topic / Subject: {quiz.get('topic') or quiz['subject']}\n"
        f"Difficulty: {quiz.get('difficulty', 'Medium')}\n"
        f"Duration: {quiz.get('duration_minutes', 15)} minutes\n"
        f"Deadline: {quiz['deadline']}\n\n"
        f"Access Option 1 (Web Browser Link):\n{share_url}\n\n"
        f"Access Option 2 (Basic Feature Phone via SMS):\n"
        f"Reply START from your registered phone ({student['phone_number']}).\n\n"
        f"Best regards,\nGraminSMS Quiz Platform"
    )
    return subject, body


def send_quiz_emails(quiz, students, share_url, db_path=None):
    """
    Distribute quiz invitations via configured SMTP or create honest
    preview records in SQLite `email_logs`.
    """
    smtp_ready = is_smtp_configured()
    smtp_host = (os.environ.get("SMTP_HOST") or "").strip()
    smtp_port = int(os.environ.get("SMTP_PORT") or "587")
    smtp_user = (os.environ.get("SMTP_USER") or "").strip()
    smtp_pass = (os.environ.get("SMTP_PASSWORD") or "").strip()
    smtp_from = (os.environ.get("SMTP_FROM") or smtp_user or "noreply@graminsms.local").strip()

    reports = []
    conn = get_connection(db_path)
    try:
        for stu in students:
            recipient = (stu.get("email") or "").strip()
            if not recipient:
                status = "Failed"
                err = "Student has no email address recorded."
                subject = f"Quiz Assignment: {quiz['title']}"
                body = ""
                provider_label = "SMTP" if smtp_ready else "EMAIL PREVIEW MODE (No SMTP Configured)"
            else:
                subject, body = build_quiz_email_content(stu, quiz, share_url)
                if smtp_ready:
                    provider_label = f"SMTP ({smtp_host})"
                    try:
                        msg = EmailMessage()
                        msg["Subject"] = subject
                        msg["From"] = smtp_from
                        msg["To"] = recipient
                        msg.set_content(body)
                        with smtplib.SMTP(smtp_host, smtp_port, timeout=10) as server:
                            server.starttls()
                            server.login(smtp_user, smtp_pass)
                            server.send_message(msg)
                        status = "Sent"
                        err = ""
                    except Exception as exc:
                        status = "Failed"
                        err = f"SMTP error: {exc}"
                else:
                    provider_label = "EMAIL PREVIEW MODE (SMTP Not Configured)"
                    status = "Preview Only (SMTP Not Configured)"
                    err = "SMTP environment variables not configured; generated downloadable email preview instead of sending."

            now = utc_now_iso()
            cur = conn.execute(
                """
                INSERT INTO email_logs (
                    quiz_id, student_id, recipient_email, subject,
                    body_preview, delivery_status, provider_label, error_reason, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    quiz["id"],
                    stu["id"],
                    recipient or "missing-email",
                    subject,
                    body[:1500],
                    status,
                    provider_label,
                    err,
                    now,
                ),
            )
            reports.append(
                {
                    "id": cur.lastrowid,
                    "student_id": stu["id"],
                    "student_name": stu["name"],
                    "recipient_email": recipient or "missing-email",
                    "subject": subject,
                    "body_preview": body,
                    "delivery_status": status,
                    "provider_label": provider_label,
                    "error_reason": err,
                    "created_at": now,
                }
            )
        conn.commit()
    finally:
        conn.close()

    return {
        "smtp_configured": smtp_ready,
        "provider_label": f"SMTP ({smtp_host})" if smtp_ready else "EMAIL PREVIEW MODE (SMTP Not Configured)",
        "count": len(reports),
        "dispatches": reports,
    }


def get_email_reports(quiz_id=None, db_path=None):
    """Fetch stored email delivery and preview logs from SQLite."""
    conn = get_connection(db_path)
    try:
        where_clause = "WHERE e.quiz_id = ?" if quiz_id else ""
        params = (quiz_id,) if quiz_id else ()
        rows = conn.execute(
            f"""
            SELECT e.*, s.name AS student_name, q.title AS quiz_title
            FROM email_logs e
            LEFT JOIN students s ON s.id = e.student_id
            LEFT JOIN quizzes q ON q.id = e.quiz_id
            {where_clause}
            ORDER BY e.id DESC
            """,
            params,
        ).fetchall()
        return {
            "smtp_configured": is_smtp_configured(),
            "logs": [dict(r) for r in rows],
        }
    finally:
        conn.close()
