# Feature-Phone Quiz and Revision Service over SMS (GraminSMS Quiz)

> **"Learning Without Smartphones. Education Through Simple Messages."**

**Challenge:** Challenge 02 – IEEE Communications Society Software Challenge – Takeoff to Tech  
**Theme:** Eco-Friendly, Low-Bandwidth Offline Educational Technology

---

## 1. Project Introduction

**GraminSMS Quiz** is a full-stack web application designed for students in rural and low-income communities who have access only to basic keypad feature phones without smartphones or mobile internet. Teachers create multiple-choice quizzes on a clean web dashboard and distribute them through a **SIMULATED SMS GATEWAY**. Students receive questions and submit answers (`START`, `A`, `B`, `C`, `D`) via an interactive feature-phone simulator, while the backend evaluates answers, handles edge cases, logs simulated SMS delivery delays/failures/retries, and generates live analytics.

---

## 2. Problem Statement

Millions of students in rural areas lack personal smartphones, high-speed mobile data, or consistent internet connectivity. Traditional e-learning platforms and online quiz apps exclude these learners from daily revision and formative assessment. Meanwhile, basic 2G GSM SMS works reliably on low-cost keypad phones.

---

## 3. Objectives

- Enable teachers to author 4-option quizzes, assign marks, set deadlines, and manage student rosters.
- Enforce the **160-character GSM SMS limit** on every outgoing quiz message.
- Build a transparent **SIMULATED SMS GATEWAY** that models random network delays, occasional failures, and **one automatic retry** without requiring paid SMS APIs.
- Provide an authentic **Feature-Phone SMS Simulator** for students to take quizzes via `START` and `A/B/C/D`.
- Automatically grade answers, reject late/invalid/duplicate submissions, flag non-responders, and display performance charts and delivery logs.

---

## 4. Main Modules

1. **First Login Page (`frontend/index.html`, `js/login.js`)**:
   - Unified **Smart Learning – SMS Quiz Service** entry portal with **Teacher / Student** role switcher, **Show/Hide Password** toggle, verified **Forgot Password** reset, and one-click **Demo Teacher** / **Demo Student** logins.
   - Authenticates credentials using salted **PBKDF2-HMAC-SHA256** hashes, issues `HttpOnly` session cookies, and routes Teachers to `teacher.html` and Students to `student.html`.
2. **Smart Teacher Web Dashboard (`frontend/teacher.html`, `js/teacher.js`)**:
   - **Overview Panel**: Live counters for students, quizzes, drafts, outbound SMS, emails/previews, and responses.
   - **Option A – Topic Quiz Generator (`backend/question_generator.py`)**: Enter a topic name (e.g., *Computer Networks*, *DBMS*, *Artificial Intelligence*, *Python Programming*, *Environmental Science*), pick number of questions, difficulty (`Easy`/`Medium`/`Hard`), question type (`MCQ` or `True/False`), and duration. Uses configured Gemini AI (`GEMINI_API_KEY`) when present, or a transparent local rule-based fallback.
   - **Option B – Study Material Drag-and-Drop (`backend/file_processor.py`)**: Upload `.pdf`, `.docx`, `.pptx`, `.txt`, `.csv`, `.xlsx` (plus legacy `.doc/.ppt/.xls` conversion via LibreOffice if available, or clear conversion instructions). Validates size (5 MB max) and extension, extracts text, and generates grounded questions strictly from the uploaded content.
   - **Quiz Review, Inline Editing & Publishing**: Preview all generated questions, inline-edit text/options/correct answer/marks/explanation, regenerate single questions, delete or manually add questions, keep as `Draft`, or approve & `Publish` before distribution.
   - **One-Click Multi-Channel Distribution**: Dispatch published quizzes via **Simulated SMS Gateway**, **Email / Preview (`backend/email_service.py`)**, or a **Shareable Quiz Link (`frontend/quiz-link.html`, `js/quiz-link.js`)**.
   - **SMS Gateway Testing (`backend/error_simulator.py`)**: Dedicated section with `Test Successful SMS`, `Simulate SMS Failure`, `Simulate Delayed SMS`, `Simulate All Error Cases` (persisting all 4 required error scenarios in SQLite), and `Reset Test Logs`.
   - **Downloadable Reports (`backend/report_generator.py`)**: Export live SQLite student-wise results, class summary, non-responders, and failed deliveries in **CSV**, **Excel (`.xlsx`)**, and **PDF (`.pdf`)** formats.
3. **Student Dashboard & Feature-Phone Simulator (`frontend/student.html`, `js/student.js`)**:
   - Displays **Student Name & ID**, **Available Quizzes**, **`Start Quiz`**, interactive step-by-step **Questions & Answer Options**, **`Submit Answer`**, **`Next Question`**, **Quiz Progress**, **Final Score**, **Correct & Incorrect Answers**, and **Quiz Submission Status**.
   - Preserves the **Feature-Phone SMS Simulator** (`START`, `A/B/C/D`, `T/F`) scoped strictly to the logged-in student, plus a safe **Student SMS Error Testing** (`Test SMS Errors` / `Test Again`) panel.
4. **Results & Analytics Dashboard (`frontend/results.html`, `js/results.js`)**: Role-guarded Teacher analytics view with leaderboard, Chart.js performance & delivery status charts, non-responders list, and failed/retried SMS delivery records.
5. **Simulated SMS Gateway (`backend/sms_gateway.py`)**: Strict 160-character GSM validation/compaction, configurable delay/failure simulation modes (`fast`, `deterministic_demo`, `realistic`), single-retry logic, and SQLite audit logging.
6. **Quiz State Machine & Scoring Engine (`backend/quiz.py`, `backend/scoring.py`)**: Manages `START` -> `Q1..QN` -> completion, validates lowercase/invalid/empty/duplicate/late replies, evaluates interactive and Web Link submissions with explanations, and calculates scores and percentages.

---

## 5. System Architecture Diagram

```
+------------------------------------------+
|        Frontend (HTML5/CSS3/JS)          |
|  - First Login Page (index.html)         |
|  - Smart Teacher Dashboard (teacher)     |
|  - Student Dashboard & Phone (student)   |
|  - Web Quiz Link Runner (quiz-link)      |
|  - Results & Chart.js (results)          |
+--------------------+---------------------+
                     | HttpOnly Cookie / CSRF REST API (/api/*)
                     v
+------------------------------------------+
|     Backend REST API (Python Flask)      |
|  - routes.py & authentication.py         |
|  - question_generator.py (AI / Fallback) |
|  - file_processor.py (PDF/DOCX/PPTX/...) |
|  - error_simulator.py (4 Error Cases)    |
|  - quiz.py & scoring.py (State & Grades) |
|  - report_generator.py (CSV/XLSX/PDF)    |
+--------+-----------------+---------------+
         |                 |
         v                 v
+----------------+  +--------------------------+
|  SQLite DB     |  | DISTRIBUTION CHANNELS    |
| instance/      |  | 1. SIMULATED SMS GATEWAY |
|  quiz.db       |  |    (Max 160c, 1 retry)   |
| (10 tables)    |  | 2. Email (SMTP / Preview)|
+----------------+  | 3. Shareable Quiz Link   |
                    +--------------------------+
```

---

## 6. Technology Stack

- **Frontend:** HTML5, CSS3, Vanilla JavaScript, Chart.js (bundled locally in `frontend/assets/vendor/`)
- **Backend:** Python 3, Flask, Flask REST API (`routes.py`, `app.py`), `PyMuPDF`, `python-docx`, `python-pptx`, `openpyxl`, `pandas`, `reportlab` (with pure-Python stdlib fallbacks where applicable)
- **Database:** SQLite (`instance/quiz.db`)
- **Testing:** Python `unittest` (`tests/test_app.py`)

---

## 7. Folder Structure

```
feature-phone-quiz/
├── frontend/
│   ├── index.html
│   ├── teacher.html
│   ├── student.html
│   ├── quiz-link.html
│   ├── results.html
│   ├── css/
│   │   ├── style.css
│   │   ├── dashboard.css
│   │   └── responsive.css
│   ├── js/
│   │   ├── main.js
│   │   ├── login.js
│   │   ├── teacher.js
│   │   ├── student.js
│   │   ├── quiz-link.js
│   │   └── results.js
│   └── assets/
│       └── vendor/chart.umd.min.js
├── backend/
│   ├── app.py
│   ├── authentication.py
│   ├── database.py
│   ├── models.py
│   ├── quiz.py
│   ├── question_generator.py
│   ├── file_processor.py
│   ├── email_service.py
│   ├── error_simulator.py
│   ├── report_generator.py
│   ├── sms_gateway.py
│   ├── scoring.py
│   ├── routes.py
│   └── requirements.txt
├── tests/
│   └── test_app.py
├── instance/
│   ├── quiz.db
│   └── uploads/
├── .env.example
├── .gitignore
├── README.md
└── run.py
```

---

## 8. Local Installation & Execution Instructions

### Prerequisites
- Python 3.10 or higher
- `pip`

### Step-by-Step Setup
```bash
# 1. Navigate to the project folder
cd feature-phone-quiz

# 2. (Optional) Create and activate a virtual environment
python3 -m venv venv
source venv/bin/activate        # On Windows: venv\Scripts\activate

# 3. Install backend dependencies
pip install -r backend/requirements.txt

# 4. Configure environment variables
cp .env.example .env            # On Windows: copy .env.example .env

# 5. Run the application (starts Flask + initializes SQLite & serves frontend)
python run.py
```
Open your browser and visit: **`http://127.0.0.1:5000`**

### Optional AI, Study Material & Email Configuration
- **Topic / Material Quiz Generation:** Set `GEMINI_API_KEY` in `.env` to enable Gemini 2.5 Flash question generation. When omitted, the system transparently uses its local subject bank / content extractor and labels questions accordingly (`local_fallback` or `material_local`).
- **Supported Upload Formats:** `.pdf`, `.docx`, `.pptx`, `.txt`, `.csv`, `.xlsx` (5 MB max). Legacy `.doc`, `.ppt`, `.xls` files convert automatically when LibreOffice (`soffice`) is installed, or show clear conversion instructions otherwise.
- **Email Distribution:** Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, and `SMTP_FROM` in `.env` for live SMTP sending. When unconfigured, the dashboard logs honest **`Preview Only (SMTP Not Configured)`** records with downloadable `.txt` previews.

> **Note on Frontend & Backend Separation:**  
> `frontend/` contains pure HTML/CSS/JS files that communicate exclusively via HTTP `fetch()` calls to `/api/*`. In production or separate hosting, `frontend/` can also be served from a static host pointing to the Flask API origin.

---

## 9. Database Design (SQLite — 10 Tables)

Stored persistently in `instance/quiz.db`:
1. **`teachers`** — Teacher accounts with salted PBKDF2-HMAC-SHA256 password hashes.
2. **`students`** — Fictional student profiles (`name`, `phone_number`, `grade`, `village`, `email`).
3. **`quizzes`** — Quiz metadata (`title`, `subject`, `topic`, `difficulty`, `duration_minutes`, `deadline`, `total_marks`, `status`, `generation_source`, `source_filename`, `share_token`).
4. **`questions`** — MCQ and True/False items (`option_a`..`option_d`, `correct_option`, `question_type`, `explanation`, `marks`).
5. **`quiz_assignments`** — Tracks each student's state (`Assigned`, `In Progress`, `Completed`, `Late`, `No Response`) and `current_question_order`.
6. **`student_answers`** — Individual evaluated answers (`is_correct`, `marks_awarded`, `UNIQUE(assignment_id, question_id)`).
7. **`results`** — Aggregated scores, percentages, and response statuses per student assignment.
8. **`sms_logs`** — Complete audit trail from `SIMULATED SMS GATEWAY` (`direction`, `char_count <= 160`, `delivery_status`, `delay_ms`, `retry_count`, `error_reason`).
9. **`uploaded_materials`** — Audit metadata for uploaded teacher study materials (`original_filename`, `file_type`, `file_size_bytes`, `extracted_char_count`, `extraction_method`).
10. **`email_logs`** — Tracks SMTP deliveries and honest `Preview Only (SMTP Not Configured)` email previews.

---

## 10. REST API Endpoints

| Method | Endpoint | Auth | Purpose |
|---|---|---|---|
| `GET` | `/api/health` | Public | Health check and gateway label |
| `POST` | `/api/auth/login` | Public | Role-based Teacher/Student login setting `HttpOnly` session cookie |
| `POST` | `/api/auth/demo-login` | Public | One-click Demo Teacher or Demo Student login |
| `POST` | `/api/auth/forgot-password` | Public | Verified password reset stored with PBKDF2-HMAC-SHA256 |
| `POST` | `/api/auth/logout` | Any User | Revoke session token & clear session cookie |
| `GET` | `/api/auth/me` | Any User | Return current authenticated role & profile |
| `GET` | `/api/dashboard/overview` | Public | Aggregate counts for landing proof strip |
| `GET` | `/api/students` | Teacher | List registered students (including email & username) |
| `POST` | `/api/students` | Teacher | Register a new student with hashed login password |
| `DELETE` | `/api/students/<id>` | Teacher | Remove a student |
| `GET` | `/api/quizzes` | Teacher | List all quizzes |
| `POST` | `/api/quizzes` | Teacher | Create a manual quiz |
| `POST` | `/api/quizzes/generate-topic` | Teacher | Generate a Draft quiz from a topic name |
| `POST` | `/api/quizzes/generate-material` | Teacher | Upload study material & generate grounded Draft quiz |
| `GET` | `/api/materials` | Teacher | List uploaded study material logs |
| `GET` | `/api/quizzes/<id>` | Teacher | Get quiz details & ordered questions |
| `POST` | `/api/quizzes/<id>/publish` | Teacher | Approve & publish a Draft quiz (or revert to Draft) |
| `POST` | `/api/quizzes/<id>/questions` | Teacher | Add an MCQ or True/False question |
| `PUT` | `/api/quizzes/<id>/questions/<qid>` | Teacher | Inline-edit a question, options, answer, or explanation |
| `DELETE` | `/api/quizzes/<id>/questions/<qid>` | Teacher | Delete a question and renumber remaining items |
| `POST` | `/api/quizzes/<id>/questions/<qid>/regenerate` | Teacher | Regenerate a single question |
| `POST` | `/api/quizzes/<id>/send` | Teacher | Assign published quiz & dispatch via Simulated SMS Gateway |
| `POST` | `/api/quizzes/<id>/distribute-email` | Teacher | Send quiz via SMTP or generate honest Email Previews |
| `POST` | `/api/quizzes/<id>/share-link` | Teacher | Generate/retrieve shareable web quiz link |
| `GET` | `/api/public/quiz/<token>` | Public | Load published quiz questions for web-link runner (answers hidden) |
| `POST` | `/api/public/quiz/<token>/submit` | Public | Grade & persist web-link submission with explanations |
| `GET` | `/api/student/quizzes` | Student | Load available quizzes, progress & scores for logged-in student |
| `POST` | `/api/student/quiz/<id>/start` | Student | Start/resume quiz on Student Dashboard |
| `POST` | `/api/student/quiz/<id>/answer` | Student | Submit & grade a single question step-by-step |
| `POST` | `/api/student/simulate-errors` | Student | Trigger all 4 simulated SMS error alerts safely for student |
| `GET` | `/api/student/test-logs` | Student | List student's persisted SMS error simulation logs |
| `POST` | `/api/student/test-logs/reset` | Student | Clear student's simulated SMS error logs |
| `GET` | `/api/student/inbox` | Teacher/Student | Load feature-phone SMS inbox & score (scoped to self for Student) |
| `POST` | `/api/student/reply` | Teacher/Student | Submit student SMS (`START`, `A/B/C/D`, or `T/F`) |
| `POST` | `/api/sms-test/simulate` | Teacher | Simulate `success`, `failure`, `delayed`, or `all_errors` SMS logs |
| `GET` | `/api/sms-test/logs` | Teacher | Fetch persisted SMS Gateway test logs |
| `POST` | `/api/sms-test/reset` | Teacher | Reset simulated SMS test logs |
| `GET` | `/api/results` | Teacher | Leaderboard, summary metrics, non-responders |
| `GET` | `/api/delivery-reports` | Teacher | Simulated SMS logs, status counts, failed/delayed deliveries |
| `GET` | `/api/email-reports` | Teacher | Email dispatch & preview logs |
| `GET` | `/api/non-responders` | Teacher | List students who have not responded |
| `GET` | `/api/reports/download?format=csv\|xlsx\|pdf` | Teacher | Download live SQLite performance & delivery reports |
| `POST` | `/api/demo/reset` | Teacher | Restore the 5-student seeded demo dataset |

---

## 11. Demo Credentials & Seeded Scenario

On first launch, `database.py` seeds a complete Challenge 02 demonstration:
- **Teacher Login:** `teacher@graminsms.edu` / `demo1234`
- **Student Demo Login:** `kavita.verma` (or `kavita.verma@demo.graminsms.edu`) / `demo1234` (all 5 seeded students support password `demo1234`)
- **Sample Quiz:** *Rural Science & Digital Basics* (5 questions, 5 marks, Published)
- **5 Fictional Students:**
  - `Asha Devi` (`+919876500001`, `asha.devi@demo.graminsms.edu`, username `asha.devi`) — Completed (4/5 · 80%), immediate SMS delivery
  - `Ravi Kumar` (`+919876500002`, `ravi.kumar@demo.graminsms.edu`, username `ravi.kumar`) — Completed (5/5 · 100%), delayed SMS delivery
  - `Meena Kumari` (`+919876500003`, `meena.kumari@demo.graminsms.edu`, username `meena.kumari`) — Completed (3/5 · 60%), 1 message recovered on 1 retry (`Retried`)
  - `Suresh Patel` (`+919876500004`, `suresh.patel@demo.graminsms.edu`, username `suresh.patel`) — Non-responder (`No Response`) with `Retry Failed` delivery log
  - `Kavita Verma` (`+919876500005`, `kavita.verma@demo.graminsms.edu`, username `kavita.verma`) — Assigned & ready for live interactive testing in `student.html` (`Start Quiz` or SMS `START`!)

---

## 12. Running Automated Tests

```bash
cd feature-phone-quiz
python3 -m unittest discover -s tests -v
```
All 21 automated tests verify role-based PBKDF2 login & Forgot Password reset, HTTP cookie/CSRF & role isolation, manual & topic-generated quizzes (MCQ & True/False), multi-format study material extraction (TXT, CSV, DOCX, PPTX, XLSX, PDF, legacy/unsupported rejection), Draft review/editing/publishing guards, Student Dashboard quiz flow & automatic SMS notifications, 4-case SMS error simulation & single-retry limits, email previews, shareable web quiz link grading & duplicate prevention, CSV/XLSX/PDF exports, 160-character SMS limit, score calculation, and SQLite persistence.

---

## 13. Free-Tier Deployment Instructions

This project uses zero paid APIs and file-based SQLite, making it ideal for free-tier hosting:

### Option A: Render (Free Web Service)
1. Push `feature-phone-quiz/` to a GitHub repository.
2. Create a new **Web Service** on [Render](https://render.com) connected to your repo.
3. Set **Build Command:** `pip install -r backend/requirements.txt`
4. Set **Start Command:** `gunicorn --chdir backend "app:create_app()" --bind 0.0.0.0:$PORT`
5. Add Environment Variable `SECRET_KEY` (random string) and `SMS_SIMULATION_MODE=fast` (plus optional `GEMINI_API_KEY` and `SMTP_*`).

### Option B: PythonAnywhere (Free Beginner Tier)
1. Upload `feature-phone-quiz/` to your PythonAnywhere home directory.
2. Create a virtual environment and run `pip install -r backend/requirements.txt`.
3. Configure the WSGI file to import `create_app` from `backend.app` and expose `application = create_app()`.

---

## 14. Screenshots Section

During hackathon submission, capture and place screenshots in `frontend/assets/`:
1. **Home Page (`index.html`)** — Mission statement and offline architecture flow.
2. **Smart Teacher Dashboard (`teacher.html`)** — Topic & Study Material quiz generators, Draft review/inline editor, multi-channel distribution, and CSV/XLSX/PDF report export.
3. **Student Feature-Phone Simulator (`student.html`)** — Keypad mobile UI with `START` and `A/B/C/D` (or `T/F`) SMS thread.
4. **Shareable Web Quiz Page (`quiz-link.html`)** — Responsive web quiz runner with instant score and explanations.
5. **Results & Analytics Dashboard (`results.html`)** — Chart.js graphs, leaderboard, non-responders, and failed deliveries.

---

## 15. Limitations

- Uses a **SIMULATED SMS GATEWAY** rather than live telecom SMS delivery so no carrier fees or SIM modems are needed.
- Without `SMTP_*` variables configured, email distribution generates honest downloadable preview files instead of sending live emails.
- Legacy binary Office formats (`.doc`, `.ppt`, `.xls`) require LibreOffice (`soffice`) on the host machine for automatic conversion; otherwise users are prompted to convert to `.docx`/`.pptx`/`.xlsx`.
- Single-server SQLite storage is ideal for classroom/school scale rather than nationwide concurrent telecom traffic.

---

## 16. Future Scope

- Optional plug-in adapter for local GSM USB modems or Africa's Talking / Twilio gateways in production pilots.
- Multi-language regional SMS templates (Hindi, Marathi, Tamil, Bengali) within 70-character Unicode SMS limits.
- Scheduled automated reminder SMS for non-responding students before deadlines.

---

## 17. AI-Use Disclosure Template (Takeoff to Tech Rulebook)

- **Tools Used:** AI coding assistance was used to structure boilerplate code, Smart Teacher Dashboard modules, CSS layout, and documentation. Optional runtime `GEMINI_API_KEY` integration supports teacher-reviewed quiz generation, with local rule-based and document-grounded fallbacks always clearly labeled.
- **Human Verification:** All core requirements from Challenge 02—including the 10-table SQLite schema, role-based PBKDF2 authentication, 160-character SMS limit, single-retry simulation logic, 4-case SMS error simulator, file-extraction grounding, draft-before-publish enforcement, export formats, input validation, and all 21 unit & HTTP integration tests—were reviewed, executed, and verified by the team.
- **Synthetic Data Confirmation:** All teacher and student records in `database.py` are 100% fictional.

