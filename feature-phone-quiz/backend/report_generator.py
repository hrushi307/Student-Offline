"""
report_generator.py
Generates downloadable CSV, Excel (.xlsx), and PDF (.pdf) reports from
live SQLite database records:
- Student-wise results
- Class performance summary
- Non-responders report
- Failed SMS/email delivery report
"""

import csv
import io
import xml.sax.saxutils as xml_escape
import zipfile

from database import get_connection
from scoring import get_delivery_report, get_results_report


def collect_report_rows(quiz_id=None, db_path=None):
    """Collect unified student-wise rows, summary, non-responders, and failed deliveries from SQLite."""
    results_data = get_results_report(quiz_id=quiz_id, db_path=db_path)
    delivery_data = get_delivery_report(quiz_id=quiz_id, db_path=db_path)

    conn = get_connection(db_path)
    try:
        where_clause = "WHERE r.quiz_id = ?" if quiz_id else ""
        params = (quiz_id,) if quiz_id else ()
        rows = conn.execute(
            f"""
            SELECT r.*,
                   s.name AS student_name,
                   s.id AS stu_id,
                   s.phone_number,
                   s.email AS student_email,
                   q.title AS quiz_title,
                   q.topic AS quiz_topic,
                   q.subject AS quiz_subject,
                   qa.completed_at,
                   (
                       SELECT l.delivery_status
                       FROM sms_logs l
                       WHERE l.student_id = r.student_id AND l.quiz_id = r.quiz_id AND l.direction = 'OUTBOUND'
                       ORDER BY l.id DESC LIMIT 1
                   ) AS sms_delivery_status,
                   (
                       SELECT e.delivery_status
                       FROM email_logs e
                       WHERE e.student_id = r.student_id AND e.quiz_id = r.quiz_id
                       ORDER BY e.id DESC LIMIT 1
                   ) AS email_delivery_status
            FROM results r
            JOIN students s ON s.id = r.student_id
            JOIN quizzes q ON q.id = r.quiz_id
            JOIN quiz_assignments qa ON qa.id = r.assignment_id
            {where_clause}
            ORDER BY r.percentage DESC, r.total_score DESC, s.name ASC
            """,
            params,
        ).fetchall()
        student_rows = [dict(r) for r in rows]
    finally:
        conn.close()

    return {
        "student_rows": student_rows,
        "summary": results_data["summary"],
        "non_responders": results_data["non_responders"],
        "failed_deliveries": delivery_data["failed_records"],
    }


def generate_csv_report(quiz_id=None, db_path=None):
    """Return UTF-8 CSV bytes containing student results, summary, non-responders, and failed deliveries."""
    bundle = collect_report_rows(quiz_id=quiz_id, db_path=db_path)
    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["SECTION 1: STUDENT-WISE QUIZ RESULTS"])
    writer.writerow(
        [
            "Student ID",
            "Student Name",
            "Phone",
            "Email",
            "Quiz Title",
            "Topic",
            "Total Questions",
            "Correct Answers",
            "Incorrect Answers",
            "Marks Obtained",
            "Max Marks",
            "Percentage (%)",
            "Completion Status",
            "Submission Time",
            "SMS Delivery Status",
            "Email Delivery Status",
        ]
    )
    for r in bundle["student_rows"]:
        writer.writerow(
            [
                r["stu_id"],
                r["student_name"],
                r["phone_number"],
                r.get("student_email") or "",
                r["quiz_title"],
                r.get("quiz_topic") or r.get("quiz_subject") or "",
                r["total_questions"],
                r["correct_answers"],
                r["incorrect_answers"],
                r["total_score"],
                r["max_score"],
                round(r["percentage"], 2),
                r["response_status"],
                r.get("completed_at") or "Not Submitted",
                r.get("sms_delivery_status") or "Not Sent",
                r.get("email_delivery_status") or "Not Sent",
            ]
        )

    writer.writerow([])
    writer.writerow(["SECTION 2: CLASS PERFORMANCE SUMMARY"])
    s = bundle["summary"]
    writer.writerow(["Total Assigned", s.get("total_assigned", 0)])
    writer.writerow(["Completed", s.get("completed", 0)])
    writer.writerow(["In Progress", s.get("in_progress", 0)])
    writer.writerow(["Non-Responders", s.get("non_responders", 0)])
    writer.writerow(["Class Average (%)", s.get("average_percentage", 0)])

    writer.writerow([])
    writer.writerow(["SECTION 3: NON-RESPONDERS"])
    writer.writerow(["Student ID", "Student Name", "Phone", "Village", "Quiz Title", "Status"])
    for nr in bundle["non_responders"]:
        writer.writerow(
            [
                nr["student_id"],
                nr["student_name"],
                nr["phone_number"],
                nr.get("village") or "",
                nr["quiz_title"],
                nr["status"],
            ]
        )

    writer.writerow([])
    writer.writerow(["SECTION 4: FAILED / RETRIED SMS DELIVERIES (SIMULATED SMS GATEWAY)"])
    writer.writerow(["Student Name", "Phone", "Status", "Retries", "Notes"])
    for fd in bundle["failed_deliveries"]:
        writer.writerow(
            [
                fd.get("student_name") or "Unknown",
                fd["phone_number"],
                fd["delivery_status"],
                fd["retry_count"],
                fd.get("error_reason") or "",
            ]
        )

    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def generate_xlsx_report(quiz_id=None, db_path=None):
    """
    Return Excel (.xlsx) bytes.
    Uses openpyxl when installed; otherwise builds a valid multi-sheet OpenXML .xlsx archive.
    """
    bundle = collect_report_rows(quiz_id=quiz_id, db_path=db_path)

    student_headers = [
        "Student ID", "Student Name", "Phone", "Email", "Quiz Title", "Topic",
        "Total Questions", "Correct", "Incorrect", "Marks Obtained", "Max Marks",
        "Percentage (%)", "Completion Status", "Submission Time", "SMS Status", "Email Status",
    ]
    student_data = [
        [
            r["stu_id"], r["student_name"], r["phone_number"], r.get("student_email") or "",
            r["quiz_title"], r.get("quiz_topic") or r.get("quiz_subject") or "",
            r["total_questions"], r["correct_answers"], r["incorrect_answers"],
            r["total_score"], r["max_score"], round(r["percentage"], 2),
            r["response_status"], r.get("completed_at") or "Not Submitted",
            r.get("sms_delivery_status") or "Not Sent", r.get("email_delivery_status") or "Not Sent",
        ]
        for r in bundle["student_rows"]
    ]

    s = bundle["summary"]
    summary_rows = [
        ["Metric", "Value"],
        ["Total Assigned", s.get("total_assigned", 0)],
        ["Completed", s.get("completed", 0)],
        ["In Progress", s.get("in_progress", 0)],
        ["Non-Responders", s.get("non_responders", 0)],
        ["Class Average (%)", s.get("average_percentage", 0)],
    ]

    nr_rows = [["Student ID", "Student Name", "Phone", "Village", "Quiz Title", "Status"]] + [
        [nr["student_id"], nr["student_name"], nr["phone_number"], nr.get("village") or "", nr["quiz_title"], nr["status"]]
        for nr in bundle["non_responders"]
    ]

    fd_rows = [["Student Name", "Phone", "Delivery Status", "Retries", "Notes"]] + [
        [fd.get("student_name") or "Unknown", fd["phone_number"], fd["delivery_status"], fd["retry_count"], fd.get("error_reason") or ""]
        for fd in bundle["failed_deliveries"]
    ]

    sheets = [
        ("Student Results", [student_headers] + student_data),
        ("Class Summary", summary_rows),
        ("Non-Responders", nr_rows),
        ("Failed Deliveries", fd_rows),
    ]

    try:
        import openpyxl  # type: ignore

        wb = openpyxl.Workbook()
        wb.remove(wb.active)
        for title, rows in sheets:
            ws = wb.create_sheet(title=title[:31])
            for row in rows:
                ws.append(row)
        out = io.BytesIO()
        wb.save(out)
        return out.getvalue()
    except ImportError:
        return _build_minimal_xlsx(sheets)


def _build_minimal_xlsx(sheets):
    """Build a standard OpenXML .xlsx workbook using Python's built-in zipfile module."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        content_types = [
            '<?xml version="1.0" encoding="UTF-8"?>',
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
            '<Default Extension="xml" ContentType="application/xml"/>',
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
        ]
        wb_sheets = []
        wb_rels = []
        for idx, (title, rows) in enumerate(sheets, start=1):
            content_types.append(
                f'<Override PartName="/xl/worksheets/sheet{idx}.xml" '
                'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            )
            safe_title = xml_escape.escape(title[:31])
            wb_sheets.append(f'<sheet name="{safe_title}" sheetId="{idx}" r:id="rId{idx}"/>')
            wb_rels.append(
                f'<Relationship Id="rId{idx}" '
                'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
                f'Target="worksheets/sheet{idx}.xml"/>'
            )
            zf.writestr(f"xl/worksheets/sheet{idx}.xml", _sheet_xml(rows))

        content_types.append("</Types>")
        zf.writestr("[Content_Types].xml", "".join(content_types))
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>",
        )
        zf.writestr(
            "xl/workbook.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            f"<sheets>{''.join(wb_sheets)}</sheets></workbook>",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{''.join(wb_rels)}</Relationships>",
        )
    return out.getvalue()


def _sheet_xml(rows):
    def col_letter(n):
        res = ""
        while n > 0:
            n, rem = divmod(n - 1, 26)
            res = chr(65 + rem) + res
        return res

    row_xml = []
    for r_idx, row in enumerate(rows, start=1):
        cells = []
        for c_idx, val in enumerate(row, start=1):
            ref = f"{col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                txt = xml_escape.escape(str(val))
                cells.append(f'<c r="{ref}" t="inlineStr"><is><t>{txt}</t></is></c>')
        row_xml.append(f'<row r="{r_idx}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"<sheetData>{''.join(row_xml)}</sheetData></worksheet>"
    )


def generate_pdf_report(quiz_id=None, db_path=None):
    """
    Return binary PDF 1.4 report bytes containing class summary,
    student-wise results, non-responders, and failed deliveries.
    Uses reportlab if installed; otherwise uses a pure-Python PDF 1.4 writer.
    """
    bundle = collect_report_rows(quiz_id=quiz_id, db_path=db_path)
    lines = _format_report_lines(bundle)

    try:
        from reportlab.lib.pagesizes import A4  # type: ignore
        from reportlab.pdfgen import canvas  # type: ignore

        buf = io.BytesIO()
        c = canvas.Canvas(buf, pagesize=A4)
        _, height = A4
        y = height - 48
        c.setFont("Helvetica-Bold", 13)
        c.drawString(42, y, "GraminSMS Quiz - Performance & Delivery Report")
        y -= 24
        c.setFont("Helvetica", 9.5)
        for line in lines:
            if y < 48:
                c.showPage()
                y = height - 48
                c.setFont("Helvetica", 9.5)
            c.drawString(42, y, line[:105])
            y -= 14
        c.save()
        return buf.getvalue()
    except ImportError:
        return _build_minimal_pdf(lines)


def _format_report_lines(bundle):
    s = bundle["summary"]
    lines = [
        "CLASS PERFORMANCE SUMMARY",
        f"Total Assigned: {s.get('total_assigned', 0)} | Completed: {s.get('completed', 0)} | "
        f"In Progress: {s.get('in_progress', 0)} | Non-Responders: {s.get('non_responders', 0)} | "
        f"Average: {s.get('average_percentage', 0)}%",
        "-" * 92,
        "STUDENT-WISE RESULTS",
    ]
    for r in bundle["student_rows"]:
        lines.append(
            f"#{r['stu_id']} {r['student_name']} | {r['quiz_title']} | "
            f"Score: {r['total_score']}/{r['max_score']} ({round(r['percentage'], 1)}%) | "
            f"Correct: {r['correct_answers']} Wrong: {r['incorrect_answers']} | "
            f"Status: {r['response_status']} | SMS: {r.get('sms_delivery_status') or 'N/A'}"
        )

    lines.append("-" * 92)
    lines.append("NON-RESPONDERS REPORT")
    if not bundle["non_responders"]:
        lines.append("All assigned students have submitted at least one response.")
    else:
        for nr in bundle["non_responders"]:
            lines.append(
                f"{nr['student_name']} ({nr['phone_number']}) | Village: {nr.get('village') or '-'} | "
                f"Quiz: {nr['quiz_title']} | Status: {nr['status']}"
            )

    lines.append("-" * 92)
    lines.append("FAILED / RETRIED DELIVERY REPORT (SIMULATED SMS GATEWAY)")
    if not bundle["failed_deliveries"]:
        lines.append("No failed or retried deliveries recorded.")
    else:
        for fd in bundle["failed_deliveries"]:
            lines.append(
                f"{fd.get('student_name') or 'Unknown'} ({fd['phone_number']}) | "
                f"{fd['delivery_status']} (Retries: {fd['retry_count']}) | {fd.get('error_reason') or ''}"
            )
    return lines


def _build_minimal_pdf(lines):
    """Build a valid multi-page PDF 1.4 document using only Python standard library."""
    lines_per_page = 46
    pages_lines = [lines[i : i + lines_per_page] for i in range(0, max(1, len(lines)), lines_per_page)]

    def pdf_escape(text):
        ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
        return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    objects = []
    # 1: Catalog, 2: Pages, 3: Font
    objects.append("1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    page_ids = []
    next_id = 4
    page_objs = []

    for page_idx, chunk in enumerate(pages_lines):
        page_id = next_id
        content_id = next_id + 1
        next_id += 2
        page_ids.append(f"{page_id} 0 R")

        stream_cmds = ["BT", "/F1 12 Tf", "42 795 Td"]
        if page_idx == 0:
            stream_cmds.append(f"({pdf_escape('GraminSMS Quiz - Official Performance & Delivery Report')}) Tj")
            stream_cmds.append("0 -22 Td")
        else:
            stream_cmds.append(f"({pdf_escape(f'GraminSMS Quiz Report (Page {page_idx + 1})')}) Tj")
            stream_cmds.append("0 -20 Td")

        stream_cmds.append("/F1 9 Tf")
        for line in chunk:
            stream_cmds.append(f"({pdf_escape(line[:102])}) Tj")
            stream_cmds.append("0 -15 Td")
        stream_cmds.append("ET")
        stream_bytes = "\n".join(stream_cmds).encode("latin-1", errors="replace")

        page_objs.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n"
        )
        page_objs.append(
            f"{content_id} 0 obj\n<< /Length {len(stream_bytes)} >>\nstream\n"
            + stream_bytes.decode("latin-1")
            + "\nendstream\nendobj\n"
        )

    objects.append(f"2 0 obj\n<< /Type /Pages /Kids [{' '.join(page_ids)}] /Count {len(page_ids)} >>\nendobj\n")
    objects.append("3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.extend(page_objs)

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(pdf))
        pdf.extend(obj.encode("latin-1"))

    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode("latin-1"))
    pdf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        pdf.extend(f"{off:010d} 00000 n \n".encode("latin-1"))
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin-1")
    )
    return bytes(pdf)
