"""
scoring.py
Calculates student quiz scores, percentages, leaderboards,
non-responder lists, and SMS delivery reports from SQLite.
"""

from database import get_connection, utc_now_iso


def recalculate_assignment_result(assignment_id, db_path=None):
    """
    Recalculate and persist the summary row in `results` for a given assignment.
    """
    conn = get_connection(db_path)
    try:
        assignment = conn.execute(
            """
            SELECT qa.id, qa.quiz_id, qa.student_id, qa.status
            FROM quiz_assignments qa
            WHERE qa.id = ?
            """,
            (assignment_id,),
        ).fetchone()
        if not assignment:
            return None

        quiz_id = assignment["quiz_id"]
        student_id = assignment["student_id"]

        totals = conn.execute(
            """
            SELECT COUNT(*) AS total_questions, COALESCE(SUM(marks), 0) AS max_score
            FROM questions
            WHERE quiz_id = ?
            """,
            (quiz_id,),
        ).fetchone()

        answers = conn.execute(
            """
            SELECT COUNT(*) AS answered_count,
                   COALESCE(SUM(CASE WHEN is_correct = 1 THEN 1 ELSE 0 END), 0) AS correct_count,
                   COALESCE(SUM(CASE WHEN is_correct = 0 THEN 1 ELSE 0 END), 0) AS incorrect_count,
                   COALESCE(SUM(marks_awarded), 0) AS total_score
            FROM student_answers
            WHERE assignment_id = ?
            """,
            (assignment_id,),
        ).fetchone()

        total_questions = totals["total_questions"]
        max_score = totals["max_score"]
        correct_answers = answers["correct_count"]
        incorrect_answers = answers["incorrect_count"]
        total_score = answers["total_score"]
        percentage = round((total_score / max_score) * 100.0, 2) if max_score > 0 else 0.0
        now = utc_now_iso()

        existing = conn.execute(
            "SELECT id FROM results WHERE assignment_id = ?", (assignment_id,)
        ).fetchone()

        if existing:
            conn.execute(
                """
                UPDATE results
                SET total_questions = ?, correct_answers = ?, incorrect_answers = ?,
                    total_score = ?, max_score = ?, percentage = ?, response_status = ?, updated_at = ?
                WHERE assignment_id = ?
                """,
                (
                    total_questions,
                    correct_answers,
                    incorrect_answers,
                    total_score,
                    max_score,
                    percentage,
                    assignment["status"],
                    now,
                    assignment_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO results (
                    assignment_id, quiz_id, student_id, total_questions,
                    correct_answers, incorrect_answers, total_score, max_score,
                    percentage, response_status, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    assignment_id,
                    quiz_id,
                    student_id,
                    total_questions,
                    correct_answers,
                    incorrect_answers,
                    total_score,
                    max_score,
                    percentage,
                    assignment["status"],
                    now,
                ),
            )

        conn.commit()
        return {
            "assignment_id": assignment_id,
            "quiz_id": quiz_id,
            "student_id": student_id,
            "total_questions": total_questions,
            "correct_answers": correct_answers,
            "incorrect_answers": incorrect_answers,
            "total_score": total_score,
            "max_score": max_score,
            "percentage": percentage,
            "response_status": assignment["status"],
        }
    finally:
        conn.close()


def get_results_report(quiz_id=None, db_path=None):
    """
    Retrieve student results, leaderboard, completion summary,
    non-responders, and latest delivery status per student.
    """
    conn = get_connection(db_path)
    try:
        where_clause = "WHERE r.quiz_id = ?" if quiz_id else ""
        params = (quiz_id,) if quiz_id else ()

        rows = conn.execute(
            f"""
            SELECT r.*,
                   s.name AS student_name,
                   s.phone_number,
                   s.grade,
                   s.village,
                   q.title AS quiz_title,
                   q.subject,
                   q.deadline,
                   (
                       SELECT l.delivery_status
                       FROM sms_logs l
                       WHERE l.student_id = r.student_id AND l.quiz_id = r.quiz_id AND l.direction = 'OUTBOUND'
                       ORDER BY l.id DESC LIMIT 1
                   ) AS latest_delivery_status
            FROM results r
            JOIN students s ON s.id = r.student_id
            JOIN quizzes q ON q.id = r.quiz_id
            {where_clause}
            ORDER BY r.percentage DESC, r.total_score DESC, s.name ASC
            """,
            params,
        ).fetchall()

        results = [dict(row) for row in rows]

        # Non-responders: students assigned to a quiz who never answered any question
        non_resp_where = "AND qa.quiz_id = ?" if quiz_id else ""
        non_resp_rows = conn.execute(
            f"""
            SELECT qa.id AS assignment_id, qa.quiz_id, qa.student_id, qa.status, qa.assigned_at,
                   s.name AS student_name, s.phone_number, s.village,
                   q.title AS quiz_title,
                   (
                       SELECT l.delivery_status
                       FROM sms_logs l
                       WHERE l.student_id = qa.student_id AND l.quiz_id = qa.quiz_id AND l.direction = 'OUTBOUND'
                       ORDER BY l.id DESC LIMIT 1
                   ) AS latest_delivery_status
            FROM quiz_assignments qa
            JOIN students s ON s.id = qa.student_id
            JOIN quizzes q ON q.id = qa.quiz_id
            WHERE qa.status IN ('Assigned', 'No Response', 'Late')
              AND NOT EXISTS (
                  SELECT 1 FROM student_answers sa WHERE sa.assignment_id = qa.id
              )
              {non_resp_where}
            ORDER BY qa.assigned_at DESC
            """,
            params,
        ).fetchall()
        non_responders = [dict(row) for row in non_resp_rows]

        # Summary metrics
        completed_count = sum(1 for r in results if r["response_status"] == "Completed")
        in_progress_count = sum(1 for r in results if r["response_status"] == "In Progress")
        non_responder_count = len(non_responders)
        avg_percentage = (
            round(
                sum(r["percentage"] for r in results if r["response_status"] in ("Completed", "In Progress"))
                / max(1, sum(1 for r in results if r["response_status"] in ("Completed", "In Progress"))),
                2,
            )
            if any(r["response_status"] in ("Completed", "In Progress") for r in results)
            else 0.0
        )

        return {
            "results": results,
            "leaderboard": results,
            "non_responders": non_responders,
            "summary": {
                "total_assigned": len(results),
                "completed": completed_count,
                "in_progress": in_progress_count,
                "non_responders": non_responder_count,
                "average_percentage": avg_percentage,
            },
        }
    finally:
        conn.close()


def get_delivery_report(quiz_id=None, db_path=None):
    """
    Return all simulated SMS logs, status breakdown counts, and failed/delayed/retried records.
    """
    conn = get_connection(db_path)
    try:
        where_clause = "WHERE l.quiz_id = ?" if quiz_id else ""
        params = (quiz_id,) if quiz_id else ()

        logs = conn.execute(
            f"""
            SELECT l.*,
                   COALESCE(NULLIF(l.student_name, ''), s.name, 'Unknown') AS student_name,
                   q.title AS quiz_title
            FROM sms_logs l
            LEFT JOIN students s ON s.id = l.student_id
            LEFT JOIN quizzes q ON q.id = l.quiz_id
            {where_clause}
            ORDER BY l.id DESC
            """,
            params,
        ).fetchall()
        log_list = [dict(r) for r in logs]

        outbound = [l for l in log_list if l["direction"] == "OUTBOUND"]
        inbound = [l for l in log_list if l["direction"] == "INBOUND"]

        status_counts = {
            "Delivered": sum(1 for l in outbound if l["delivery_status"] == "Delivered"),
            "Retried": sum(1 for l in outbound if l["delivery_status"] == "Retried"),
            "Delayed": sum(1 for l in outbound if l["delivery_status"] in ("Delayed", "Delayed / Failed")),
            "Retry Failed": sum(1 for l in outbound if l["delivery_status"] == "Retry Failed"),
            "Failed": sum(1 for l in outbound if l["delivery_status"] == "Failed"),
            "Pending": sum(1 for l in outbound if l["delivery_status"] == "Pending"),
        }

        failed_records = [
            l
            for l in outbound
            if l["delivery_status"] in ("Failed", "Retry Failed", "Retried", "Delayed", "Delayed / Failed")
        ]

        return {
            "gateway_label": "SIMULATED SMS GATEWAY",
            "logs": log_list,
            "failed_records": failed_records,
            "counts": {
                "total_outbound": len(outbound),
                "total_inbound": len(inbound),
                "test_logs_count": sum(1 for l in outbound if l.get("is_test_log")),
                "status_breakdown": status_counts,
            },
        }
    finally:
        conn.close()
