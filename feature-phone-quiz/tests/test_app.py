"""
test_app.py
Automated unit and integration tests for GraminSMS Quiz.
Covers all 21 backend, role-based authentication, AI/fallback quiz generation,
multi-format file extraction, teacher review/publish, student dashboard quiz runner,
4-case SMS error simulator, HTTP cookie/CSRF/role isolation, report downloads (CSV/XLSX/PDF),
SMS gateway, scoring, and SQLite persistence scenarios.

Run with:
    python3 -m unittest discover -s tests -v
"""

from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
import io
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile

# Add backend directory to Python path
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BACKEND_DIR = os.path.join(ROOT_DIR, "backend")
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from authentication import (
    authenticate_user,
    create_session_token,
    demo_login,
    reset_forgotten_password,
    revoke_session_token,
    verify_session_token,
)
from database import get_connection, init_db
from dev_bridge import BackendBridgeHandler
from email_service import send_quiz_emails
from error_simulator import list_test_logs, reset_test_logs, simulate_single_sms_case
from file_processor import extract_text_from_file, record_uploaded_material, validate_and_save_upload
from models import create_student, get_quiz_by_share_token, get_quiz_with_questions, list_students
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
    get_student_dashboard_quizzes,
    process_student_sms,
    publish_quiz,
    send_quiz_to_students,
    start_student_dashboard_quiz,
    submit_web_quiz,
    update_question,
)
from report_generator import generate_csv_report, generate_pdf_report, generate_xlsx_report
from scoring import get_delivery_report, get_results_report
from sms_gateway import MAX_SMS_LENGTH, SimulatedSMSGateway, enforce_sms_limit, format_question_sms


class TestGraminSMSQuiz(unittest.TestCase):
    """Test suite verifying quiz workflow, simulated SMS gateway, and SQLite persistence."""

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_quiz.db")
        init_db(db_path=self.db_path, seed_demo=True)
        self.future_deadline = (datetime.now(timezone.utc) + timedelta(days=3)).replace(microsecond=0).isoformat()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_01_successful_quiz_creation(self):
        quiz = create_quiz(
            teacher_id=1,
            title="Village Math Revision",
            subject="Mathematics",
            deadline=self.future_deadline,
            description="Quick arithmetic quiz",
            db_path=self.db_path,
        )
        self.assertIsNotNone(quiz["id"])
        self.assertEqual(quiz["title"], "Village Math Revision")

        q1 = add_question_to_quiz(
            quiz_id=quiz["id"],
            question_text="What is 12 + 8?",
            option_a="18",
            option_b="20",
            option_c="22",
            option_d="24",
            correct_option="B",
            marks=2,
            db_path=self.db_path,
        )
        self.assertEqual(q1["correct_option"], "B")
        fetched = get_quiz_with_questions(quiz["id"], db_path=self.db_path)
        self.assertEqual(len(fetched["questions"]), 1)
        self.assertEqual(fetched["total_marks"], 2)

    def test_02_successful_student_registration(self):
        stu = create_student(
            name="Ramesh Yadav",
            phone_number="+919876500099",
            grade="Grade 8",
            village="Bhimpur",
            email="ramesh@example.edu",
            db_path=self.db_path,
        )
        self.assertEqual(stu["name"], "Ramesh Yadav")
        self.assertEqual(stu["phone_number"], "+919876500099")
        self.assertEqual(stu["email"], "ramesh@example.edu")
        all_students = list_students(db_path=self.db_path)
        self.assertTrue(any(s["phone_number"] == "+919876500099" for s in all_students))

        # Duplicate phone number must be rejected
        with self.assertRaises(ValueError):
            create_student("Duplicate", "+919876500099", db_path=self.db_path)

    def test_03_correct_answer_evaluation(self):
        # Kavita Verma (+919876500005) is seeded with Quiz 1 assigned and not started
        start_res = process_student_sms(
            phone_number="+919876500005",
            reply_text="START",
            simulation_mode="fast",
            db_path=self.db_path,
        )
        self.assertEqual(start_res["status"], "started")

        # Q1 correct answer is B
        ans_res = process_student_sms(
            phone_number="+919876500005",
            reply_text="B",
            simulation_mode="fast",
            db_path=self.db_path,
        )
        self.assertEqual(ans_res["status"], "answered")
        self.assertTrue(ans_res["is_correct"])
        self.assertIn("Correct!", ans_res["outbound_messages"][0]["message_text"])

    def test_04_incorrect_answer_evaluation(self):
        process_student_sms(phone_number="+919876500005", reply_text="START", db_path=self.db_path)
        # Q1 wrong answer A (correct is B)
        ans_res = process_student_sms(
            phone_number="+919876500005",
            reply_text="A",
            simulation_mode="fast",
            db_path=self.db_path,
        )
        self.assertEqual(ans_res["status"], "answered")
        self.assertFalse(ans_res["is_correct"])
        self.assertIn("Incorrect", ans_res["outbound_messages"][0]["message_text"])
        self.assertIn("B", ans_res["outbound_messages"][0]["message_text"])

    def test_05_invalid_empty_and_lowercase_answer_handling(self):
        process_student_sms(phone_number="+919876500005", reply_text="START", db_path=self.db_path)

        empty_res = process_student_sms(phone_number="+919876500005", reply_text="   ", db_path=self.db_path)
        self.assertEqual(empty_res["status"], "empty")

        invalid_res = process_student_sms(phone_number="+919876500005", reply_text="HELLO", db_path=self.db_path)
        self.assertEqual(invalid_res["status"], "invalid_answer")

        # Lowercase 'b' should be accepted cleanly for Q1
        lower_res = process_student_sms(phone_number="+919876500005", reply_text="b", db_path=self.db_path)
        self.assertEqual(lower_res["status"], "answered")
        self.assertTrue(lower_res["is_correct"])

    def test_06_late_answer_handling(self):
        # Create quiz with a past deadline and verify late submission is rejected
        past_deadline = (datetime.now(timezone.utc) - timedelta(hours=2)).replace(microsecond=0).isoformat()
        quiz = create_quiz(1, "Expired Quiz", "History", past_deadline, db_path=self.db_path)
        add_question_to_quiz(quiz["id"], "Year of India independence?", "1945", "1947", "1950", "1952", "B", 1, db_path=self.db_path)
        stu = create_student("Late Tester", "+919876500088", db_path=self.db_path)
        send_quiz_to_students(quiz["id"], [stu["id"]], simulation_mode="fast", db_path=self.db_path)

        late_res = process_student_sms(
            student_id=stu["id"],
            quiz_id=quiz["id"],
            reply_text="START",
            db_path=self.db_path,
        )
        self.assertEqual(late_res["status"], "late")
        self.assertIn("Late response rejected", late_res["outbound_messages"][0]["message_text"])

    def test_07_sms_delivery_success(self):
        gw = SimulatedSMSGateway(mode="fast", db_path=self.db_path)
        res = gw.send_sms("+919876500001", "Quiz reminder", force_initial_fail=False)
        self.assertEqual(res["delivery_status"], "Delivered")
        self.assertEqual(res["retry_count"], 0)
        self.assertEqual(res["gateway_label"], "SIMULATED SMS GATEWAY")

    def test_08_sms_delivery_failure(self):
        gw = SimulatedSMSGateway(mode="fast", db_path=self.db_path)
        res = gw.send_sms(
            "+919876500004",
            "Quiz reminder",
            force_initial_fail=True,
            force_retry_fail=True,
        )
        self.assertEqual(res["delivery_status"], "Retry Failed")
        self.assertEqual(res["retry_count"], 1)

    def test_09_single_retry_recovery(self):
        gw = SimulatedSMSGateway(mode="fast", db_path=self.db_path)
        res = gw.send_sms(
            "+919876500003",
            "Quiz question",
            force_initial_fail=True,
            force_retry_fail=False,
        )
        self.assertEqual(res["delivery_status"], "Retried")
        self.assertEqual(res["retry_count"], 1)

    def test_10_160_character_sms_limit(self):
        long_text = "A" * 240
        trimmed = enforce_sms_limit(long_text)
        self.assertLessEqual(len(trimmed), MAX_SMS_LENGTH)

        q_row = {
            "question_text": "This is a deliberately very long science question meant to test whether the SMS formatter keeps messages under the strict limit?",
            "option_a": "First Long Option",
            "option_b": "Second Long Option",
            "option_c": "Third Long Option",
            "option_d": "Fourth Long Option",
        }
        formatted = format_question_sms(1, 5, q_row)
        self.assertLessEqual(len(formatted), MAX_SMS_LENGTH)

        gw = SimulatedSMSGateway(mode="fast", db_path=self.db_path)
        logged = gw.send_sms("+919876500001", long_text, force_initial_fail=False)
        self.assertLessEqual(logged["char_count"], MAX_SMS_LENGTH)

    def test_11_score_and_percentage_calculation(self):
        # Complete all 5 questions for Kavita Verma (4 right, 1 wrong -> 80%)
        process_student_sms(phone_number="+919876500005", reply_text="START", db_path=self.db_path)
        replies = ["B", "B", "C", "B", "A"]  # Q5 correct is C
        final = None
        for r in replies:
            final = process_student_sms(phone_number="+919876500005", reply_text=r, db_path=self.db_path)

        self.assertEqual(final["status"], "completed")
        self.assertEqual(final["result"]["total_score"], 4)
        self.assertEqual(final["result"]["max_score"], 5)
        self.assertEqual(final["result"]["percentage"], 80.0)

        # Duplicate reply after completion is ignored
        dup_res = process_student_sms(phone_number="+919876500005", reply_text="C", db_path=self.db_path)
        self.assertEqual(dup_res["status"], "duplicate_ignored")

    def test_12_database_persistence_and_reports(self):
        create_student("Persisted Learner", "+919876500077", db_path=self.db_path)
        # Open a brand-new connection to the same SQLite file to verify persistence
        conn = get_connection(self.db_path)
        try:
            row = conn.execute(
                "SELECT name FROM students WHERE phone_number = ?", ("+919876500077",)
            ).fetchone()
            self.assertIsNotNone(row)
            self.assertEqual(row["name"], "Persisted Learner")
        finally:
            conn.close()

        report = get_results_report(db_path=self.db_path)
        self.assertGreaterEqual(report["summary"]["total_assigned"], 5)
        self.assertGreaterEqual(len(report["non_responders"]), 1)

        delivery = get_delivery_report(db_path=self.db_path)
        self.assertEqual(delivery["gateway_label"], "SIMULATED SMS GATEWAY")
        self.assertGreaterEqual(len(delivery["failed_records"]), 1)

    def test_13_topic_quiz_generation_mcq_and_tf(self):
        # Verify deterministic fallback when no external GEMINI_API_KEY is active
        old_key = os.environ.pop("GEMINI_API_KEY", None)
        try:
            mcq_gen = generate_questions_from_topic(
                topic="Computer Networks",
                num_questions=4,
                difficulty="Medium",
                question_type="MCQ",
            )
            self.assertEqual(len(mcq_gen["questions"]), 4)
            self.assertEqual(mcq_gen["generation_source"], "local_fallback")
            for q in mcq_gen["questions"]:
                self.assertIn(q["correct_option"], ("A", "B", "C", "D"))
                self.assertTrue(q["explanation"])

            tf_gen = generate_questions_from_topic(
                topic="Python Programming",
                num_questions=3,
                difficulty="Easy",
                question_type="TF",
            )
            self.assertEqual(len(tf_gen["questions"]), 3)
            for q in tf_gen["questions"]:
                self.assertEqual(q["question_type"], "TF")
                self.assertEqual(q["option_a"], "True")
                self.assertEqual(q["option_b"], "False")
                self.assertIn(q["correct_option"], ("A", "B"))

            draft_quiz = create_quiz_with_questions(
                teacher_id=1,
                title="Networks Topic Draft",
                subject="Computer Networks",
                deadline=self.future_deadline,
                questions_list=mcq_gen["questions"],
                topic="Computer Networks",
                difficulty="Medium",
                duration_minutes=20,
                generation_source=mcq_gen["generation_source"],
                status="Draft",
                db_path=self.db_path,
            )
            self.assertEqual(draft_quiz["status"], "Draft")
            self.assertEqual(len(draft_quiz["questions"]), 4)
        finally:
            if old_key is not None:
                os.environ["GEMINI_API_KEY"] = old_key

    def test_14_material_upload_and_extraction_all_formats(self):
        upload_dir = os.path.join(self.temp_dir.name, "uploads")

        # 1. Plain TXT
        txt_bytes = (
            b"Photosynthesis converts sunlight into chemical energy inside plant chloroplasts.\n"
            b"Chlorophyll is the green pigment that absorbs light energy during photosynthesis.\n"
            b"Carbon dioxide enters plant leaves through tiny pores called stomata.\n"
            b"Glucose and oxygen are the primary products released by photosynthesis.\n"
        )
        saved_txt = validate_and_save_upload("biology_notes.txt", txt_bytes, upload_dir=upload_dir)
        text_txt, _ = extract_text_from_file(saved_txt["file_path"], ".txt")
        self.assertIn("chloroplasts", text_txt)

        # 2. CSV
        csv_bytes = (
            b"Term,Definition\n"
            b"Router,Forwards packets between networks using IP addresses\n"
            b"Switch,Forwards frames inside a LAN using MAC addresses\n"
            b"DNS,Translates domain names into numeric IP addresses\n"
        )
        saved_csv = validate_and_save_upload("net.csv", csv_bytes, upload_dir=upload_dir)
        text_csv, _ = extract_text_from_file(saved_csv["file_path"], ".csv")
        self.assertIn("Router", text_csv)

        # 3. DOCX archive
        docx_buf = io.BytesIO()
        with zipfile.ZipFile(docx_buf, "w") as zf:
            zf.writestr(
                "word/document.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:body><w:p><w:r><w:t>Solar energy is a clean renewable resource harvested by photovoltaic cells.</w:t></w:r></w:p>'
                '<w:p><w:r><w:t>Wind turbines convert kinetic wind energy into electrical power.</w:t></w:r></w:p></w:body>'
                "</w:document>",
            )
        saved_docx = validate_and_save_upload("renewables.docx", docx_buf.getvalue(), upload_dir=upload_dir)
        text_docx, _ = extract_text_from_file(saved_docx["file_path"], ".docx")
        self.assertIn("photovoltaic", text_docx)

        # 4. PPTX archive
        pptx_buf = io.BytesIO()
        with zipfile.ZipFile(pptx_buf, "w") as zf:
            zf.writestr(
                "ppt/slides/slide1.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                '<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Rainwater harvesting stores rooftop runoff to recharge village groundwater wells.</a:t></a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld>'
                "</p:sld>",
            )
        saved_pptx = validate_and_save_upload("water.pptx", pptx_buf.getvalue(), upload_dir=upload_dir)
        text_pptx, _ = extract_text_from_file(saved_pptx["file_path"], ".pptx")
        self.assertIn("Rainwater harvesting", text_pptx)

        # 5. XLSX archive
        xlsx_buf = io.BytesIO()
        with zipfile.ZipFile(xlsx_buf, "w") as zf:
            zf.writestr(
                "xl/worksheets/sheet1.xml",
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData><row r="1"><c r="A1" t="inlineStr"><is><t>Gas</t></is></c>'
                '<c r="B1" t="inlineStr"><is><t>Role</t></is></c></row>'
                '<row r="2"><c r="A2" t="inlineStr"><is><t>Nitrogen</t></is></c>'
                '<c r="B2" t="inlineStr"><is><t>Makes up 78 percent of Earth atmosphere</t></is></c></row>'
                "</sheetData></worksheet>",
            )
        saved_xlsx = validate_and_save_upload("gases.xlsx", xlsx_buf.getvalue(), upload_dir=upload_dir)
        text_xlsx, _ = extract_text_from_file(saved_xlsx["file_path"], ".xlsx")
        self.assertIn("Nitrogen", text_xlsx)

        # 6. Minimal uncompressed PDF
        pdf_bytes = (
            b"%PDF-1.4\n1 0 obj << >> endobj\nstream\nBT /F1 12 Tf "
            b"(Mitosis is cell division that produces two genetically identical daughter cells.) Tj ET\n"
            b"endstream\n%%EOF"
        )
        saved_pdf = validate_and_save_upload("cells.pdf", pdf_bytes, upload_dir=upload_dir)
        text_pdf, _ = extract_text_from_file(saved_pdf["file_path"], ".pdf")
        self.assertIn("Mitosis", text_pdf)

        # Grounded question generation from extracted TXT
        old_key = os.environ.pop("GEMINI_API_KEY", None)
        try:
            gen = generate_questions_from_material(
                extracted_text=text_txt,
                source_filename=saved_txt["original_filename"],
                num_questions=3,
                difficulty="Medium",
                question_type="MCQ",
            )
            self.assertGreaterEqual(len(gen["questions"]), 1)
            self.assertEqual(gen["generation_source"], "material_local")
            self.assertIn("biology_notes.txt", gen["questions"][0]["explanation"])
        finally:
            if old_key is not None:
                os.environ["GEMINI_API_KEY"] = old_key

        # Persistence in uploaded_materials table
        quiz = create_quiz_with_questions(
            teacher_id=1,
            title="Material Draft",
            subject="Biology",
            deadline=self.future_deadline,
            questions_list=gen["questions"],
            source_filename="biology_notes.txt",
            status="Draft",
            db_path=self.db_path,
        )
        mat_id = record_uploaded_material(
            teacher_id=1,
            quiz_id=quiz["id"],
            original_filename=saved_txt["original_filename"],
            saved_filename=saved_txt["saved_filename"],
            file_type=".txt",
            file_size_bytes=saved_txt["size_bytes"],
            extracted_char_count=len(text_txt),
            extraction_method="plain_text",
            db_path=self.db_path,
        )
        self.assertGreater(mat_id, 0)

        # Unsupported format rejection
        with self.assertRaises(ValueError):
            validate_and_save_upload("malware.exe", b"MZ...", upload_dir=upload_dir)

        # Legacy DOC guidance (or LibreOffice conversion if present)
        saved_doc = validate_and_save_upload("legacy.doc", b"legacy bytes", upload_dir=upload_dir)
        with self.assertRaises(ValueError) as ctx:
            extract_text_from_file(saved_doc["file_path"], ".doc")
        self.assertIn(".docx", str(ctx.exception))

    def test_15_teacher_review_edit_regenerate_delete_publish(self):
        gen = generate_questions_from_topic("Environmental Science", num_questions=3, difficulty="Easy", question_type="MCQ")
        draft = create_quiz_with_questions(
            teacher_id=1,
            title="Eco Review Draft",
            subject="Environmental Science",
            deadline=self.future_deadline,
            questions_list=gen["questions"],
            status="Draft",
            db_path=self.db_path,
        )

        # Draft quiz must NOT be distributed before teacher approval
        with self.assertRaises(ValueError):
            send_quiz_to_students(draft["id"], [5], simulation_mode="fast", db_path=self.db_path)

        # Inline edit Q1
        q1_id = draft["questions"][0]["id"]
        edited = update_question(
            quiz_id=draft["id"],
            question_id=q1_id,
            question_text="Updated: Which gas do plants absorb during photosynthesis?",
            option_a="Oxygen",
            option_b="Carbon Dioxide",
            option_c="Helium",
            option_d="Neon",
            correct_option="B",
            marks=3,
            question_type="MCQ",
            explanation="Plants take in CO2 through stomata.",
            db_path=self.db_path,
        )
        self.assertEqual(edited["marks"], 3)
        self.assertIn("Updated:", edited["question_text"])

        # Regenerate Q2
        fresh = regenerate_question_item("Environmental Science", question_type="MCQ", difficulty="Medium")
        self.assertIn(fresh["correct_option"], ("A", "B", "C", "D"))

        # Delete Q3 and verify remaining questions renumber cleanly
        q3_id = draft["questions"][2]["id"]
        after_del = delete_question(draft["id"], q3_id, db_path=self.db_path)
        self.assertEqual([q["question_order"] for q in after_del["questions"]], [1, 2])
        self.assertEqual(after_del["total_marks"], 4)

        # Publish quiz and verify distribution succeeds
        published = publish_quiz(draft["id"], status="Published", db_path=self.db_path)
        self.assertEqual(published["status"], "Published")
        self.assertTrue(published["share_token"])
        dispatch = send_quiz_to_students(published["id"], [5], simulation_mode="fast", db_path=self.db_path)
        self.assertEqual(dispatch["sent_count"], 1)

    def test_16_email_preview_and_web_quiz_link_submission(self):
        # Create and publish a 2-question mixed quiz
        quiz = create_quiz(1, "Web Link Quiz", "Science", self.future_deadline, status="Published", db_path=self.db_path)
        q1 = add_question_to_quiz(quiz["id"], "Water boils at 100C?", "True", "False", "", "", "A", 1, "TF", "Standard pressure boiling point is 100C.", db_path=self.db_path)
        q2 = add_question_to_quiz(quiz["id"], "Planet closest to Sun?", "Earth", "Mercury", "Mars", "Venus", "B", 2, "MCQ", "Mercury orbits closest to the Sun.", db_path=self.db_path)

        stu = create_student("Web Learner", "+919876500066", grade="Grade 9", village="Sonpur", email="web@example.edu", db_path=self.db_path)

        # Email preview when SMTP is not configured
        saved_smtp = {k: os.environ.pop(k, None) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD")}
        try:
            share_url = f"http://localhost:3000/quiz-link.html?token={quiz['share_token']}"
            email_res = send_quiz_emails(quiz, [stu], share_url, db_path=self.db_path)
            self.assertFalse(email_res["smtp_configured"])
            self.assertEqual(email_res["dispatches"][0]["delivery_status"], "Preview Only (SMTP Not Configured)")
            self.assertIn(share_url, email_res["dispatches"][0]["body_preview"])
        finally:
            for k, v in saved_smtp.items():
                if v is not None:
                    os.environ[k] = v

        # Fetch via share_token and submit answers via web link
        fetched = get_quiz_by_share_token(quiz["share_token"], db_path=self.db_path)
        self.assertEqual(fetched["id"], quiz["id"])

        submission = submit_web_quiz(
            share_token=quiz["share_token"],
            student_id=stu["id"],
            answers_map={str(q1["id"]): "A", str(q2["id"]): "B"},
            db_path=self.db_path,
        )
        self.assertEqual(submission["result"]["total_score"], 3)
        self.assertEqual(submission["result"]["max_score"], 3)
        self.assertEqual(submission["result"]["percentage"], 100.0)
        self.assertEqual(len(submission["feedback"]), 2)

        # Duplicate web submission must be blocked
        with self.assertRaises(ValueError):
            submit_web_quiz(
                share_token=quiz["share_token"],
                student_id=stu["id"],
                answers_map={str(q1["id"]): "A", str(q2["id"]): "B"},
                db_path=self.db_path,
            )

    def test_17_downloadable_reports_csv_xlsx_pdf(self):
        csv_bytes = generate_csv_report(db_path=self.db_path)
        csv_text = csv_bytes.decode("utf-8")
        self.assertIn("STUDENT-WISE QUIZ RESULTS", csv_text)
        self.assertIn("Asha Devi", csv_text)
        self.assertIn("NON-RESPONDERS", csv_text)
        self.assertIn("Suresh Patel", csv_text)

        xlsx_bytes = generate_xlsx_report(db_path=self.db_path)
        with zipfile.ZipFile(io.BytesIO(xlsx_bytes), "r") as zf:
            names = zf.namelist()
            self.assertIn("xl/workbook.xml", names)
            self.assertIn("xl/worksheets/sheet1.xml", names)
            sheet1 = zf.read("xl/worksheets/sheet1.xml").decode("utf-8")
            self.assertIn("Asha Devi", sheet1)

        pdf_bytes = generate_pdf_report(db_path=self.db_path)
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
        self.assertIn(b"Asha Devi", pdf_bytes)
        self.assertIn(b"%%EOF", pdf_bytes)

    def test_18_role_based_authentication_and_forgot_password(self):
        # 1. Valid teacher login and wrong password / wrong role checks
        teacher = authenticate_user("teacher@graminsms.edu", "demo1234", "teacher", db_path=self.db_path)
        self.assertIsNotNone(teacher)
        self.assertEqual(teacher["role"], "teacher")
        self.assertNotIn("password_hash", teacher)

        self.assertIsNone(authenticate_user("teacher@graminsms.edu", "wrongpass", "teacher", db_path=self.db_path))
        self.assertIsNone(authenticate_user("teacher@graminsms.edu", "demo1234", "student", db_path=self.db_path))

        # 2. Valid student login by username or email and cross-role rejection
        student = authenticate_user("kavita.verma", "demo1234", "student", db_path=self.db_path)
        self.assertIsNotNone(student)
        self.assertEqual(student["role"], "student")
        self.assertEqual(student["name"], "Kavita Verma")
        self.assertNotIn("password_hash", student)
        self.assertIsNone(authenticate_user("kavita.verma", "demo1234", "teacher", db_path=self.db_path))

        # 3. Token issuance, verification, and revocation on logout
        token = create_session_token(student)
        verified = verify_session_token(token, required_role="student")
        self.assertIsNotNone(verified)
        self.assertIsNone(verify_session_token(token, required_role="teacher"))
        self.assertTrue(revoke_session_token(token))
        self.assertIsNone(verify_session_token(token))

        # 4. Demo login for both roles
        demo_t = demo_login("teacher", db_path=self.db_path)
        demo_s = demo_login("student", db_path=self.db_path)
        self.assertEqual(demo_t["user"]["role"], "teacher")
        self.assertEqual(demo_s["user"]["role"], "student")

        # 5. Verified Forgot Password flow (rejects bad phone/school, accepts verified match)
        with self.assertRaises(ValueError):
            reset_forgotten_password("kavita.verma", "student", "9999", "newpass123", db_path=self.db_path)

        reset_forgotten_password("kavita.verma", "student", "0005", "newpass123", db_path=self.db_path)
        self.assertIsNone(authenticate_user("kavita.verma", "demo1234", "student", db_path=self.db_path))
        self.assertIsNotNone(authenticate_user("kavita.verma", "newpass123", "student", db_path=self.db_path))

    def test_19_student_dashboard_quiz_flow_and_automatic_messages(self):
        # Kavita Verma (student_id=5) logs into Student Dashboard
        stu = authenticate_user("kavita.verma", "demo1234", "student", db_path=self.db_path)
        dash_before = get_student_dashboard_quizzes(stu["id"], db_path=self.db_path)
        self.assertEqual(dash_before["student"]["id"], stu["id"])
        self.assertGreaterEqual(len(dash_before["quizzes"]), 1)

        quiz = dash_before["quizzes"][0]
        # Answers & explanations must NOT leak for unattempted questions
        self.assertNotIn("correct_option", quiz["questions"][0])

        # Verify quiz invitation automatic message phrasing & 160-char limit
        send_report = send_quiz_to_students(quiz["id"], [stu["id"]], simulation_mode="fast", db_path=self.db_path)
        invite_sms = send_report["dispatches"][0]["message_text"]
        self.assertEqual(invite_sms, "You have received a new quiz. Reply START to begin.")
        self.assertLessEqual(len(invite_sms), MAX_SMS_LENGTH)

        started = start_student_dashboard_quiz(stu["id"], quiz["id"], db_path=self.db_path)
        self.assertEqual(started["quiz"]["submission_status"], "In Progress")

        # Answer all 5 questions cleanly (Q1=B, Q2=B, Q3=C, Q4=B, Q5=A -> 4/5 = 80%)
        choices = ["B", "B", "C", "B", "A"]
        last_res = None
        for q_item, choice in zip(started["quiz"]["questions"], choices):
            last_res = answer_student_dashboard_question(
                student_id=stu["id"],
                quiz_id=quiz["id"],
                question_id=q_item["id"],
                selected_option=choice,
                db_path=self.db_path,
            )
            self.assertGreaterEqual(len(last_res["sms_notifications"]), 1)
            for note in last_res["sms_notifications"]:
                self.assertLessEqual(len(note["message_text"]), MAX_SMS_LENGTH)

        self.assertTrue(last_res["completed"])
        self.assertEqual(last_res["result"]["total_score"], 4)
        self.assertEqual(last_res["result"]["correct_answers"], 4)
        self.assertEqual(last_res["result"]["incorrect_answers"], 1)
        self.assertEqual(last_res["quiz"]["submission_status"], "Completed")

        # Verify final automated SMS message wording
        note_texts = [n["message_text"] for n in last_res["sms_notifications"]]
        self.assertTrue(any("Your answer has been recorded successfully." in t for t in note_texts))
        self.assertTrue(any("Quiz completed. Your score is available." in t for t in note_texts))

    def test_20_sms_error_simulator_all_four_cases_and_single_retry(self):
        # Record student baseline score before testing SMS errors
        conn = get_connection(self.db_path)
        try:
            before_scores = [
                dict(r) for r in conn.execute("SELECT student_id, total_score FROM results ORDER BY id ASC").fetchall()
            ]
        finally:
            conn.close()

        sim = simulate_single_sms_case("all_errors", student_id=5, db_path=self.db_path)
        self.assertEqual(sim["gateway_label"], "SIMULATED SMS GATEWAY")
        self.assertEqual(len(sim["records"]), 4)

        by_type = {rec["error_type"]: rec for rec in sim["records"]}
        self.assertIn("Invalid Phone Number", by_type)
        self.assertIn("Network Unavailable", by_type)
        self.assertIn("Message Delivery Timeout", by_type)
        self.assertIn("Message Too Long", by_type)

        # Verify exact statuses, 1-retry cap, and >160 pre-delivery validation
        self.assertEqual(by_type["Invalid Phone Number"]["delivery_status"], "Failed")
        self.assertEqual(by_type["Invalid Phone Number"]["retry_count"], 0)

        self.assertEqual(by_type["Network Unavailable"]["delivery_status"], "Failed")
        self.assertEqual(by_type["Network Unavailable"]["retry_count"], 1)
        self.assertEqual(by_type["Network Unavailable"]["attempt_number"], 2)

        self.assertEqual(by_type["Message Delivery Timeout"]["delivery_status"], "Delayed / Failed")
        self.assertEqual(by_type["Message Delivery Timeout"]["retry_count"], 1)

        self.assertEqual(by_type["Message Too Long"]["delivery_status"], "Failed")
        self.assertGreater(by_type["Message Too Long"]["char_count"], MAX_SMS_LENGTH)
        self.assertEqual(by_type["Message Too Long"]["retry_count"], 0)

        # Verify SQLite persistence and delivery report visibility
        persisted = list_test_logs(student_id=5, db_path=self.db_path)
        self.assertEqual(len(persisted), 4)
        delivery_rep = get_delivery_report(db_path=self.db_path)
        self.assertEqual(delivery_rep["counts"]["test_logs_count"], 4)

        # Reset test logs clears simulated test rows without touching student quiz scores
        cleared = reset_test_logs(db_path=self.db_path)
        self.assertEqual(cleared["cleared"], 4)
        self.assertEqual(len(list_test_logs(db_path=self.db_path)), 0)

        conn = get_connection(self.db_path)
        try:
            after_scores = [
                dict(r) for r in conn.execute("SELECT student_id, total_score FROM results ORDER BY id ASC").fetchall()
            ]
        finally:
            conn.close()
        self.assertEqual(before_scores, after_scores)

    def test_21_http_role_isolation_cookies_and_csrf_protection(self):
        old_db_env = os.environ.get("DATABASE_PATH")
        os.environ["DATABASE_PATH"] = self.db_path
        server = ThreadingHTTPServer(("127.0.0.1", 0), BackendBridgeHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def call_api(method, path, body=None, cookie=None, csrf=True):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method)
            if body is not None:
                req.data = json.dumps(body).encode("utf-8")
                req.add_header("Content-Type", "application/json")
            if cookie:
                req.add_header("Cookie", cookie)
            if csrf:
                req.add_header("X-Requested-With", "XMLHttpRequest")
            try:
                with urllib.request.urlopen(req, timeout=5) as resp:
                    raw = resp.read().decode("utf-8")
                    return resp.status, json.loads(raw), resp.headers.get("Set-Cookie", "")
            except urllib.error.HTTPError as err:
                raw = err.read().decode("utf-8")
                return err.code, json.loads(raw), ""

        try:
            # Unauthenticated access to protected endpoints -> 401
            st, _, _ = call_api("GET", "/api/students")
            self.assertEqual(st, 401)
            st, _, _ = call_api("GET", "/api/student/quizzes")
            self.assertEqual(st, 401)

            # Student cookie login -> allowed on /api/student/quizzes, forbidden (403) on /api/students
            st, data, set_cookie = call_api("POST", "/api/auth/demo-login", {"role": "student"})
            self.assertEqual(st, 200)
            self.assertEqual(data["role"], "student")
            self.assertIn("HttpOnly", set_cookie)
            stu_cookie = set_cookie.split(";", 1)[0]

            st, stu_dash, _ = call_api("GET", "/api/student/quizzes", cookie=stu_cookie)
            self.assertEqual(st, 200)
            self.assertEqual(stu_dash["student"]["name"], "Kavita Verma")

            st, _, _ = call_api("GET", "/api/students", cookie=stu_cookie)
            self.assertEqual(st, 403)
            st, _, _ = call_api("POST", "/api/sms-test/simulate", {"case": "all_errors"}, cookie=stu_cookie)
            self.assertEqual(st, 403)

            # Cookie POST without CSRF header or Origin -> 403
            st, _, _ = call_api("POST", "/api/student/simulate-errors", {}, cookie=stu_cookie, csrf=False)
            self.assertEqual(st, 403)

            # With CSRF header -> succeeds cleanly
            st, sim_res, _ = call_api("POST", "/api/student/simulate-errors", {}, cookie=stu_cookie, csrf=True)
            self.assertEqual(st, 200)
            self.assertEqual(len(sim_res["records"]), 4)

            # Teacher cookie login -> allowed on /api/students & /api/sms-test/logs, forbidden (403) on /api/student/quizzes
            st, t_data, t_set_cookie = call_api("POST", "/api/auth/demo-login", {"role": "teacher"})
            self.assertEqual(st, 200)
            self.assertEqual(t_data["role"], "teacher")
            t_cookie = t_set_cookie.split(";", 1)[0]

            st, _, _ = call_api("GET", "/api/students", cookie=t_cookie)
            self.assertEqual(st, 200)
            st, _, _ = call_api("GET", "/api/student/quizzes", cookie=t_cookie)
            self.assertEqual(st, 403)
        finally:
            server.shutdown()
            server.server_close()
            if old_db_env is None:
                os.environ.pop("DATABASE_PATH", None)
            else:
                os.environ["DATABASE_PATH"] = old_db_env


if __name__ == "__main__":
    unittest.main()

