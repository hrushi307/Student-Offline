/*
 * teacher.js
 * Powers the Smart Teacher Dashboard with strict Teacher role verification:
 * 01. Overview KPIs
 * 02. Generate Quiz by Topic
 * 03. Upload Study Material
 * 04. Preview & Edit Questions (Approve & Publish)
 * 05. Manage Students
 * 06. Send Quiz (Simulated SMS Gateway, Email/Preview, Shareable Link)
 * 07. SMS Delivery Status
 * 08. Email Delivery Status & Previews
 * 09. Student Performance
 * 10. Download Results (CSV / XLSX / PDF)
 * 11. SMS Gateway Testing (Success, Failure, Delayed, All Error Cases, Reset Test Logs)
 */

document.addEventListener("DOMContentLoaded", async () => {
  const unauthorizedPanel = document.getElementById("teacher-unauthorized-panel");
  const unauthorizedMsg = document.getElementById("teacher-unauthorized-msg");
  const wrongRoleHomeLink = document.getElementById("teacher-wrong-role-home");
  const dashboardMain = document.getElementById("teacher-dashboard-main");

  const alertBox = document.getElementById("teacher-alert");
  const identityText = document.getElementById("teacher-identity-text");
  const logoutBtn = document.getElementById("teacher-logout-btn");
  const resetDemoBtn = document.getElementById("reset-demo-btn");

  const session = await getCurrentSession();
  if (!session || session.role !== "teacher") {
    unauthorizedPanel.classList.remove("hidden");
    if (session && session.role === "student") {
      unauthorizedMsg.textContent =
        "Access denied: You are signed in as a Student. Only Teacher accounts can open the Teacher Dashboard.";
      wrongRoleHomeLink.classList.remove("hidden");
    }
    return;
  }

  dashboardMain.classList.remove("hidden");
  logoutBtn.classList.remove("hidden");
  resetDemoBtn.classList.remove("hidden");
  identityText.textContent = `${session.user.name} (${session.user.school_name || session.user.email})`;

  logoutBtn.addEventListener("click", logoutAndRedirect);

  const quizSelectQuestion = document.getElementById("question-quiz-select");
  const quizSelectSend = document.getElementById("send-quiz-select");
  const downloadQuizFilter = document.getElementById("download-quiz-filter");
  const quizQuestionsList = document.getElementById("quiz-questions-list");
  const selectedQuizMeta = document.getElementById("selected-quiz-meta");
  const quizSourceBanner = document.getElementById("quiz-source-banner");
  const studentChecklist = document.getElementById("student-checklist");
  const smsTestStudentSelect = document.getElementById("sms-test-student-select");
  const smsTestAlertsGrid = document.getElementById("sms-test-alerts-grid");
  const smsTestLogsTbody = document.getElementById("sms-test-logs-tbody");
  const logsTbody = document.getElementById("delivery-logs-tbody");
  const emailTbody = document.getElementById("email-logs-tbody");
  const resultsTbody = document.getElementById("teacher-results-tbody");

  const dropzone = document.getElementById("material-dropzone");
  const fileInput = document.getElementById("material-file-input");
  const dropzoneText = document.getElementById("dropzone-title-text");
  const extractionNote = document.getElementById("material-extraction-note");

  let selectedMaterialFile = null;
  let activeEmailPreview = null;

  const defaultDeadline = new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
  defaultDeadline.setMinutes(defaultDeadline.getMinutes() - defaultDeadline.getTimezoneOffset());
  const defaultDeadlineStr = defaultDeadline.toISOString().slice(0, 16);
  ["quiz-deadline", "gen-deadline"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.value = defaultDeadlineStr;
  });

  function showAlert(message, type = "info") {
    alertBox.textContent = message;
    alertBox.className = `alert alert-${type}`;
    alertBox.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }

  function clearAlert() {
    alertBox.className = "alert hidden";
    alertBox.textContent = "";
  }

  async function refreshOverview() {
    const data = await apiRequest("/api/dashboard/overview");
    document.getElementById("kpi-students").textContent = data.total_students;
    document.getElementById("kpi-quizzes").textContent = data.total_quizzes;
    document.getElementById("kpi-drafts-note").textContent = `${data.draft_quizzes || 0} drafts awaiting review`;
    document.getElementById("kpi-messages").textContent = data.total_messages_sent;
    document.getElementById("kpi-responses").textContent = data.total_responses_received;
  }

  async function refreshQuizzes(focusQuizId = null) {
    const data = await apiRequest("/api/quizzes");
    const quizzes = data.quizzes || [];
    const prevQ = focusQuizId || quizSelectQuestion.value;

    const optionsHtml = quizzes
      .map(
        (q) =>
          `<option value="${q.id}">[${escapeHtml(q.status)}] ${escapeHtml(q.title)} (${q.question_count} Qs)</option>`
      )
      .join("");

    quizSelectQuestion.innerHTML = optionsHtml || `<option value="">No quizzes yet</option>`;
    const publishedOrActive = quizzes.filter((q) => q.status !== "Draft");
    quizSelectSend.innerHTML =
      publishedOrActive
        .map((q) => `<option value="${q.id}">${escapeHtml(q.title)} (${q.question_count} Qs)</option>`)
        .join("") || `<option value="">Publish a quiz first</option>`;

    downloadQuizFilter.innerHTML =
      `<option value="">All Quizzes Combined</option>` +
      quizzes.map((q) => `<option value="${q.id}">${escapeHtml(q.title)}</option>`).join("");

    if (prevQ && quizzes.some((q) => String(q.id) === String(prevQ))) {
      quizSelectQuestion.value = String(prevQ);
    }

    await loadSelectedQuizQuestions();
  }

  function renderSourceLabel(source) {
    const map = {
      ai_gemini: "AI Provider (Gemini)",
      local_fallback: "Local Rule-Based Fallback (No AI Key Configured)",
      material_ai: "Study Material + AI Provider",
      material_local: "Study Material Content Extractor (Local Fallback)",
      manual: "Manual Teacher Authoring",
    };
    return map[source] || source || "Manual";
  }

  async function loadSelectedQuizQuestions() {
    const quizId = quizSelectQuestion.value;
    if (!quizId) {
      quizQuestionsList.innerHTML = `<p class="form-hint">Generate or create a quiz above to review its questions.</p>`;
      selectedQuizMeta.textContent = "No quiz selected";
      quizSourceBanner.classList.add("hidden");
      return;
    }

    const data = await apiRequest(`/api/quizzes/${quizId}`);
    const quiz = data.quiz;
    selectedQuizMeta.innerHTML =
      `${renderStatusHtml(quiz.status)} · ${escapeHtml(quiz.subject)} · Difficulty: ${escapeHtml(quiz.difficulty || "Medium")} · ` +
      `${quiz.duration_minutes || 15} mins · Deadline: ${formatDateTime(quiz.deadline)} · Marks: ${quiz.total_marks}`;

    quizSourceBanner.classList.remove("hidden");
    quizSourceBanner.textContent =
      `Source: ${renderSourceLabel(quiz.generation_source)}` +
      (quiz.source_filename ? ` (${quiz.source_filename})` : "") +
      (quiz.status === "Draft"
        ? " — Status: DRAFT. Review, edit, or regenerate questions below, then click Approve and Publish."
        : ` — Published Link Token: ${quiz.share_token || "ready"}`);

    if (!quiz.questions || quiz.questions.length === 0) {
      quizQuestionsList.innerHTML = `<p class="form-hint">No questions in "${escapeHtml(quiz.title)}" yet.</p>`;
      return;
    }

    quizQuestionsList.innerHTML = quiz.questions
      .map((q) => {
        const isTF = q.question_type === "TF" || (!q.option_c && !q.option_d);
        const optsLine = isTF
          ? `A) ${escapeHtml(q.option_a)} · B) ${escapeHtml(q.option_b)}`
          : `A) ${escapeHtml(q.option_a)} · B) ${escapeHtml(q.option_b)} · C) ${escapeHtml(q.option_c)} · D) ${escapeHtml(q.option_d)}`;
        return `
          <div class="question-editor-card" data-qid="${q.id}">
            <div class="question-editor-head">
              <div>
                <strong>Q${q.question_order}. ${escapeHtml(q.question_text)}</strong>
                <div class="form-hint mono" style="margin-top:4px;">
                  Type: ${escapeHtml(q.question_type || "MCQ")} · Correct: ${escapeHtml(q.correct_option)} · Marks: ${q.marks}
                </div>
              </div>
              <div class="question-actions">
                <button type="button" class="btn btn-outline btn-sm q-edit-toggle-btn" data-qid="${q.id}">Edit</button>
                <button type="button" class="btn btn-outline btn-sm q-regen-btn" data-qid="${q.id}">Regenerate</button>
                <button type="button" class="btn btn-danger-outline btn-sm q-del-btn" data-qid="${q.id}">Delete</button>
              </div>
            </div>
            <div class="form-hint">${optsLine}</div>
            ${q.explanation ? `<div class="form-hint" style="margin-top:6px;"><strong>Explanation:</strong> ${escapeHtml(q.explanation)}</div>` : ""}

            <form class="edit-box hidden q-edit-form" data-qid="${q.id}">
              <div class="form-grid">
                <div class="form-group full-width">
                  <label class="form-label">Question Text</label>
                  <input class="form-control edit-qtext" type="text" value="${escapeHtml(q.question_text)}" required />
                </div>
                <div class="form-group">
                  <label class="form-label">Option A</label>
                  <input class="form-control edit-opta" type="text" value="${escapeHtml(q.option_a)}" required />
                </div>
                <div class="form-group">
                  <label class="form-label">Option B</label>
                  <input class="form-control edit-optb" type="text" value="${escapeHtml(q.option_b)}" required />
                </div>
                <div class="form-group ${isTF ? "hidden" : ""}">
                  <label class="form-label">Option C</label>
                  <input class="form-control edit-optc" type="text" value="${escapeHtml(q.option_c || "")}" />
                </div>
                <div class="form-group ${isTF ? "hidden" : ""}">
                  <label class="form-label">Option D</label>
                  <input class="form-control edit-optd" type="text" value="${escapeHtml(q.option_d || "")}" />
                </div>
                <div class="form-group">
                  <label class="form-label">Correct Answer</label>
                  <select class="form-control edit-correct">
                    <option value="A" ${q.correct_option === "A" ? "selected" : ""}>A</option>
                    <option value="B" ${q.correct_option === "B" ? "selected" : ""}>B</option>
                    ${isTF ? "" : `<option value="C" ${q.correct_option === "C" ? "selected" : ""}>C</option>`}
                    ${isTF ? "" : `<option value="D" ${q.correct_option === "D" ? "selected" : ""}>D</option>`}
                  </select>
                </div>
                <div class="form-group">
                  <label class="form-label">Marks</label>
                  <input class="form-control edit-marks" type="number" min="1" max="100" value="${q.marks}" required />
                </div>
                <div class="form-group full-width">
                  <label class="form-label">Explanation</label>
                  <input class="form-control edit-exp" type="text" value="${escapeHtml(q.explanation || "")}" />
                </div>
              </div>
              <div style="display:flex; gap:10px;">
                <button type="submit" class="btn btn-primary btn-sm">Save Changes</button>
                <button type="button" class="btn btn-outline btn-sm q-cancel-edit-btn">Cancel</button>
              </div>
            </form>
          </div>
        `;
      })
      .join("");

    quizQuestionsList.querySelectorAll(".q-edit-toggle-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const card = btn.closest(".question-editor-card");
        card.querySelector(".q-edit-form").classList.toggle("hidden");
      });
    });

    quizQuestionsList.querySelectorAll(".q-cancel-edit-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        btn.closest(".q-edit-form").classList.add("hidden");
      });
    });

    quizQuestionsList.querySelectorAll(".q-edit-form").forEach((form) => {
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        const qid = form.getAttribute("data-qid");
        const qObj = quiz.questions.find((item) => String(item.id) === String(qid));
        try {
          await apiRequest(`/api/quizzes/${quiz.id}/questions/${qid}`, {
            method: "PUT",
            body: JSON.stringify({
              question_text: form.querySelector(".edit-qtext").value.trim(),
              option_a: form.querySelector(".edit-opta").value.trim(),
              option_b: form.querySelector(".edit-optb").value.trim(),
              option_c: form.querySelector(".edit-optc").value.trim(),
              option_d: form.querySelector(".edit-optd").value.trim(),
              correct_option: form.querySelector(".edit-correct").value,
              marks: Number(form.querySelector(".edit-marks").value || 1),
              question_type: qObj ? qObj.question_type || "MCQ" : "MCQ",
              explanation: form.querySelector(".edit-exp").value.trim(),
            }),
          });
          await refreshQuizzes(quiz.id);
          showAlert("Question updated.", "success");
        } catch (err) {
          showAlert(err.message, "error");
        }
      });
    });

    quizQuestionsList.querySelectorAll(".q-regen-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const qid = btn.getAttribute("data-qid");
        try {
          await apiRequest(`/api/quizzes/${quiz.id}/questions/${qid}/regenerate`, {
            method: "POST",
            body: JSON.stringify({}),
          });
          await refreshQuizzes(quiz.id);
          showAlert("Question regenerated for review.", "info");
        } catch (err) {
          showAlert(err.message, "error");
        }
      });
    });

    quizQuestionsList.querySelectorAll(".q-del-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const qid = btn.getAttribute("data-qid");
        try {
          await apiRequest(`/api/quizzes/${quiz.id}/questions/${qid}`, { method: "DELETE" });
          await refreshQuizzes(quiz.id);
          showAlert("Question deleted from quiz.", "info");
        } catch (err) {
          showAlert(err.message, "error");
        }
      });
    });
  }

  async function refreshStudents() {
    const data = await apiRequest("/api/students");
    const students = data.students || [];

    const prevTestStu = smsTestStudentSelect.value;
    smsTestStudentSelect.innerHTML =
      students
        .map(
          (s) =>
            `<option value="${s.id}">STU-${s.id} · ${escapeHtml(s.name)} (${escapeHtml(s.phone_number)})</option>`
        )
        .join("") || `<option value="">No students registered</option>`;

    if (prevTestStu && students.some((s) => String(s.id) === String(prevTestStu))) {
      smsTestStudentSelect.value = prevTestStu;
    } else {
      const demoStu = students.find((s) => s.phone_number.endsWith("00005"));
      if (demoStu) smsTestStudentSelect.value = String(demoStu.id);
    }

    if (students.length === 0) {
      studentChecklist.innerHTML = `<p style="padding:12px;" class="form-hint">No students registered yet.</p>`;
      return;
    }

    studentChecklist.innerHTML = students
      .map(
        (s) => `
        <div class="student-select-row">
          <label class="student-check-label">
            <input type="checkbox" class="student-dispatch-checkbox" value="${s.id}" checked />
            <span>
              <strong>${escapeHtml(s.name)}</strong>
              <span class="form-hint mono" style="margin-left:6px;">STU-${s.id} · ${escapeHtml(s.phone_number)}</span>
              ${s.email ? `<span class="form-hint" style="margin-left:6px;">· ${escapeHtml(s.email)}</span>` : ""}
              <span class="form-hint" style="margin-left:6px;">· ${escapeHtml(s.grade)}</span>
            </span>
          </label>
          <button type="button" class="btn btn-danger-outline btn-sm delete-student-btn" data-id="${s.id}" data-name="${escapeHtml(s.name)}">
            Remove
          </button>
        </div>
      `
      )
      .join("");

    document.querySelectorAll(".delete-student-btn").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const sid = btn.getAttribute("data-id");
        const sname = btn.getAttribute("data-name");
        try {
          await apiRequest(`/api/students/${sid}`, { method: "DELETE" });
          showAlert(`Removed student ${sname}.`, "info");
          await Promise.all([refreshStudents(), refreshOverview()]);
        } catch (err) {
          showAlert(err.message, "error");
        }
      });
    });
  }

  function renderSmsTestAlertCards(records) {
    if (!records || records.length === 0) {
      smsTestAlertsGrid.classList.add("hidden");
      smsTestAlertsGrid.innerHTML = "";
      return;
    }

    smsTestAlertsGrid.classList.remove("hidden");
    smsTestAlertsGrid.innerHTML = records
      .map((rec) => {
        const color = rec.status_color || "red";
        const cls =
          color === "green"
            ? "sms-alert-green"
            : color === "yellow"
            ? "sms-alert-yellow"
            : "sms-alert-red";
        return `
          <div class="sms-alert-card ${cls}">
            <div class="sms-alert-title">
              <span>${escapeHtml(rec.error_type || "Successful SMS")}</span>
              <span class="mono">Attempt #${rec.attempt_number || 1} · ${escapeHtml(rec.delivery_status)}</span>
            </div>
            <div style="font-weight:600; margin-bottom:4px;">${escapeHtml(rec.alert_message || rec.error_reason)}</div>
            <div style="font-size:0.8rem; opacity:0.9;">${escapeHtml(rec.error_reason || "")}</div>
          </div>
        `;
      })
      .join("");
  }

  async function refreshSmsTestLogs() {
    const data = await apiRequest("/api/sms-test/logs");
    const logs = data.logs || [];
    if (logs.length === 0) {
      smsTestLogsTbody.innerHTML = `<tr><td colspan="8" class="form-hint">No SMS test logs recorded yet. Click a test button above to simulate SMS scenarios.</td></tr>`;
      return;
    }

    smsTestLogsTbody.innerHTML = logs
      .map(
        (l) => `
        <tr>
          <td><strong>${escapeHtml(l.student_name || "Demo Student")}</strong></td>
          <td class="mono">${l.student_id ? `STU-${l.student_id}` : "—"}</td>
          <td style="max-width:260px; font-size:0.83rem;">${escapeHtml(l.message_text)}</td>
          <td><strong>${escapeHtml(l.error_type || "None (Valid)")}</strong></td>
          <td style="max-width:270px; font-size:0.82rem; color:var(--color-text-muted);">${escapeHtml(l.error_reason || "—")}</td>
          <td class="num-col">${l.attempt_number || (l.retry_count || 0) + 1}</td>
          <td>${renderStatusHtml(l.delivery_status)}</td>
          <td style="font-size:0.82rem; white-space:nowrap;">${formatDateTime(l.created_at)}</td>
        </tr>
      `
      )
      .join("");
  }

  async function refreshLogs() {
    const data = await apiRequest("/api/delivery-reports");
    const logs = (data.logs || []).slice(0, 35);

    if (logs.length === 0) {
      logsTbody.innerHTML = `<tr><td colspan="8" class="form-hint">No simulated SMS logs yet.</td></tr>`;
      return;
    }

    logsTbody.innerHTML = logs
      .map(
        (l) => `
        <tr>
          <td>${escapeHtml(l.student_name || "Unknown")}</td>
          <td class="mono">${escapeHtml(l.phone_number)}</td>
          <td style="max-width:290px; font-size:0.84rem;">${escapeHtml(l.message_text)}</td>
          <td class="num-col">${l.char_count}/160</td>
          <td>${renderStatusHtml(l.delivery_status)}</td>
          <td class="num-col">${l.attempt_number || (l.retry_count || 0) + 1}</td>
          <td class="num-col">${l.delay_ms}</td>
          <td style="font-size:0.82rem; color:var(--color-text-muted);">
            ${escapeHtml(l.error_reason || l.gateway_label)}
          </td>
        </tr>
      `
      )
      .join("");
  }

  async function refreshEmailLogs() {
    const data = await apiRequest("/api/email-reports");
    const smtpHint = document.getElementById("smtp-status-hint");
    smtpHint.textContent = data.smtp_configured
      ? "SMTP configured via environment variables"
      : "SMTP not configured — showing downloadable email previews (emails are NOT sent)";

    const logs = (data.logs || []).slice(0, 25);
    if (logs.length === 0) {
      emailTbody.innerHTML = `<tr><td colspan="6" class="form-hint">No email dispatches or previews yet.</td></tr>`;
      return;
    }

    emailTbody.innerHTML = logs
      .map(
        (e, idx) => `
        <tr>
          <td>${escapeHtml(e.student_name || "Unknown")}</td>
          <td class="mono">${escapeHtml(e.recipient_email)}</td>
          <td>${escapeHtml(e.quiz_title || "—")}</td>
          <td>${renderStatusHtml(e.delivery_status)}</td>
          <td style="font-size:0.82rem; color:var(--color-text-muted);">${escapeHtml(e.provider_label)}</td>
          <td>
            <button type="button" class="btn btn-outline btn-sm view-email-preview-btn" data-idx="${idx}">View Preview</button>
          </td>
        </tr>
      `
      )
      .join("");

    emailTbody.querySelectorAll(".view-email-preview-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const item = logs[Number(btn.getAttribute("data-idx"))];
        activeEmailPreview = item;
        document.getElementById("email-preview-heading").textContent =
          `Email Preview for ${item.student_name || item.recipient_email} — ${item.delivery_status}`;
        document.getElementById("email-preview-body").textContent =
          `To: ${item.recipient_email}\nSubject: ${item.subject}\nStatus: ${item.delivery_status}\n\n${item.body_preview}`;
        document.getElementById("email-preview-container").classList.remove("hidden");
      });
    });
  }

  async function refreshResultsSnapshot() {
    const data = await apiRequest("/api/results");
    const rows = (data.results || []).slice(0, 10);
    if (rows.length === 0) {
      resultsTbody.innerHTML = `<tr><td colspan="5" class="form-hint">No quiz results yet.</td></tr>`;
      return;
    }
    resultsTbody.innerHTML = rows
      .map(
        (r) => `
        <tr>
          <td><strong>${escapeHtml(r.student_name)}</strong></td>
          <td>${escapeHtml(r.quiz_title)}</td>
          <td class="num-col">${r.total_score}/${r.max_score}</td>
          <td class="num-col">${Math.round(r.percentage)}%</td>
          <td>${renderStatusHtml(r.response_status)}</td>
        </tr>
      `
      )
      .join("");
  }

  async function loadAllDashboardData() {
    await Promise.all([
      refreshOverview(),
      refreshQuizzes(),
      refreshStudents(),
      refreshSmsTestLogs(),
      refreshLogs(),
      refreshEmailLogs(),
      refreshResultsSnapshot(),
    ]);
  }

  // SMS Gateway Testing Buttons
  async function runSmsGatewayTest(caseName, btnEl) {
    clearAlert();
    const originalText = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "Running Test...";
    try {
      const sid = smsTestStudentSelect.value ? Number(smsTestStudentSelect.value) : null;
      const res = await apiRequest("/api/sms-test/simulate", {
        method: "POST",
        body: JSON.stringify({ case: caseName, student_id: sid }),
      });
      renderSmsTestAlertCards(res.records || []);
      await Promise.all([refreshSmsTestLogs(), refreshLogs(), refreshOverview()]);
      showAlert(
        `[${res.gateway_label}] Executed '${caseName.replace("_", " ")}' simulation for ${res.student.name}.`,
        caseName === "success" ? "success" : "info"
      );
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      btnEl.disabled = false;
      btnEl.textContent = originalText;
    }
  }

  document.getElementById("btn-test-sms-success").addEventListener("click", (e) =>
    runSmsGatewayTest("success", e.currentTarget)
  );
  document.getElementById("btn-test-sms-failure").addEventListener("click", (e) =>
    runSmsGatewayTest("failure", e.currentTarget)
  );
  document.getElementById("btn-test-sms-delayed").addEventListener("click", (e) =>
    runSmsGatewayTest("delayed", e.currentTarget)
  );
  document.getElementById("btn-test-sms-all-errors").addEventListener("click", (e) =>
    runSmsGatewayTest("all_errors", e.currentTarget)
  );

  document.getElementById("btn-test-sms-reset").addEventListener("click", async () => {
    clearAlert();
    try {
      const res = await apiRequest("/api/sms-test/reset", {
        method: "POST",
        body: JSON.stringify({}),
      });
      smsTestAlertsGrid.classList.add("hidden");
      smsTestAlertsGrid.innerHTML = "";
      await Promise.all([refreshSmsTestLogs(), refreshLogs(), refreshOverview()]);
      showAlert(res.message, "info");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  // Topic suggestion chips
  document.querySelectorAll(".topic-chip-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.getElementById("gen-topic").value = btn.getAttribute("data-topic");
    });
  });

  // Generate Quiz by Topic
  document.getElementById("topic-generate-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const btn = document.getElementById("topic-generate-btn");
    btn.disabled = true;
    btn.textContent = "Generating Questions...";
    try {
      const deadlineVal = document.getElementById("gen-deadline").value;
      const res = await apiRequest("/api/quizzes/generate-topic", {
        method: "POST",
        body: JSON.stringify({
          topic: document.getElementById("gen-topic").value.trim(),
          title: document.getElementById("gen-topic-title").value.trim(),
          num_questions: Number(document.getElementById("gen-num-questions").value || 5),
          difficulty: document.getElementById("gen-difficulty").value,
          question_type: document.getElementById("gen-qtype").value,
          duration_minutes: Number(document.getElementById("gen-duration").value || 15),
          deadline: deadlineVal ? new Date(deadlineVal).toISOString() : "",
        }),
      });
      await Promise.all([refreshQuizzes(res.quiz.id), refreshOverview()]);
      showAlert(`Draft created: "${res.quiz.title}". Review questions below and click Approve and Publish.`, "success");
      document.getElementById("sec-preview-edit").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Generate Questions";
    }
  });

  // Upload Study Material
  function setMaterialFile(file) {
    selectedMaterialFile = file;
    if (file) {
      dropzoneText.textContent = `Selected: ${file.name} (${Math.round(file.size / 1024)} KB)`;
    } else {
      dropzoneText.textContent = "Drop study material here or click to choose file";
    }
  }

  dropzone.addEventListener("click", () => fileInput.click());
  dropzone.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      fileInput.click();
    }
  });
  fileInput.addEventListener("change", () => {
    if (fileInput.files && fileInput.files[0]) setMaterialFile(fileInput.files[0]);
  });
  dropzone.addEventListener("dragover", (e) => {
    e.preventDefault();
    dropzone.classList.add("dragover");
  });
  dropzone.addEventListener("dragleave", () => dropzone.classList.remove("dragover"));
  dropzone.addEventListener("drop", (e) => {
    e.preventDefault();
    dropzone.classList.remove("dragover");
    if (e.dataTransfer.files && e.dataTransfer.files[0]) {
      setMaterialFile(e.dataTransfer.files[0]);
    }
  });

  document.getElementById("material-generate-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    extractionNote.classList.add("hidden");
    if (!selectedMaterialFile) {
      showAlert("Please select or drop a study material file first.", "error");
      return;
    }

    const btn = document.getElementById("material-generate-btn");
    btn.disabled = true;
    btn.textContent = "Extracting & Generating...";
    try {
      const formData = new FormData();
      formData.append("file", selectedMaterialFile);
      formData.append("title", document.getElementById("mat-title").value.trim());
      formData.append("num_questions", document.getElementById("mat-num-questions").value || "5");
      formData.append("difficulty", document.getElementById("mat-difficulty").value);
      formData.append("question_type", document.getElementById("mat-qtype").value);
      formData.append("duration_minutes", document.getElementById("mat-duration").value || "15");

      const res = await apiUpload("/api/quizzes/generate-material", formData);
      extractionNote.classList.remove("hidden");
      extractionNote.textContent =
        `Extracted ${res.material.extracted_char_count} chars from ${res.material.original_filename} ` +
        `via ${res.material.extraction_method}. ${res.generator_note}`;

      await Promise.all([refreshQuizzes(res.quiz.id), refreshOverview()]);
      showAlert(`Draft created from "${res.material.original_filename}". Review and click Approve and Publish in Section 04.`, "success");
      document.getElementById("sec-preview-edit").scrollIntoView({ behavior: "smooth" });
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Extract Text & Generate Questions";
    }
  });

  // Approve & Publish / Save Draft
  document.getElementById("publish-quiz-btn").addEventListener("click", async () => {
    clearAlert();
    const qid = quizSelectQuestion.value;
    if (!qid) return;
    try {
      const res = await apiRequest(`/api/quizzes/${qid}/publish`, {
        method: "POST",
        body: JSON.stringify({ status: "Published" }),
      });
      await Promise.all([refreshQuizzes(qid), refreshOverview()]);
      quizSelectSend.value = String(qid);
      showAlert(`Quiz "${res.quiz.title}" approved and published! Select students and click Send Quiz.`, "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  document.getElementById("save-draft-btn").addEventListener("click", async () => {
    clearAlert();
    const qid = quizSelectQuestion.value;
    if (!qid) return;
    try {
      const res = await apiRequest(`/api/quizzes/${qid}/publish`, {
        method: "POST",
        body: JSON.stringify({ status: "Draft" }),
      });
      await Promise.all([refreshQuizzes(qid), refreshOverview()]);
      showAlert(`Quiz "${res.quiz.title}" saved as Draft.`, "info");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  const manualQType = document.getElementById("manual-qtype");
  manualQType.addEventListener("change", () => {
    const isTF = manualQType.value === "TF";
    document.getElementById("manual-opt-c-wrap").classList.toggle("hidden", isTF);
    document.getElementById("manual-opt-d-wrap").classList.toggle("hidden", isTF);
    if (isTF) {
      document.getElementById("opt-a").value = "True";
      document.getElementById("opt-b").value = "False";
      document.getElementById("opt-c").value = "";
      document.getElementById("opt-d").value = "";
    }
  });

  function updateSmsPreview() {
    const q = document.getElementById("question-text").value.trim();
    const a = document.getElementById("opt-a").value.trim();
    const b = document.getElementById("opt-b").value.trim();
    const c = document.getElementById("opt-c").value.trim();
    const d = document.getElementById("opt-d").value.trim();
    const sample =
      manualQType.value === "TF"
        ? `Q1/5: ${q} A)${a || "True"} B)${b || "False"} Reply A or B.`
        : `Q1/5: ${q} A)${a} B)${b} C)${c} D)${d} Reply A, B, C or D.`;
    document.getElementById("sms-char-preview").textContent =
      `SMS Length Preview: ${sample.length} / 160 chars${
        sample.length > 160 ? " (Will auto-compact to <= 160 chars)" : " (Fits in 1 SMS)"
      }`;
  }

  ["question-text", "opt-a", "opt-b", "opt-c", "opt-d"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.addEventListener("input", updateSmsPreview);
  });

  // Manual Quiz & Question Forms
  document.getElementById("create-quiz-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    try {
      const res = await apiRequest("/api/quizzes", {
        method: "POST",
        body: JSON.stringify({
          title: document.getElementById("quiz-title").value.trim(),
          subject: document.getElementById("quiz-subject").value.trim(),
          deadline: new Date(document.getElementById("quiz-deadline").value).toISOString(),
          description: document.getElementById("quiz-description").value.trim(),
        }),
      });
      e.target.reset();
      document.getElementById("quiz-deadline").value = defaultDeadlineStr;
      await Promise.all([refreshQuizzes(res.quiz.id), refreshOverview()]);
      showAlert(`Manual quiz "${res.quiz.title}" created.`, "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  document.getElementById("add-question-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const quizId = quizSelectQuestion.value;
    if (!quizId) {
      showAlert("Please select a quiz first.", "error");
      return;
    }
    try {
      await apiRequest(`/api/quizzes/${quizId}/questions`, {
        method: "POST",
        body: JSON.stringify({
          question_type: manualQType.value,
          question_text: document.getElementById("question-text").value.trim(),
          option_a: document.getElementById("opt-a").value.trim(),
          option_b: document.getElementById("opt-b").value.trim(),
          option_c: document.getElementById("opt-c").value.trim(),
          option_d: document.getElementById("opt-d").value.trim(),
          correct_option: document.getElementById("correct-option").value,
          marks: Number(document.getElementById("question-marks").value || 1),
          explanation: document.getElementById("question-explanation").value.trim(),
        }),
      });
      e.target.reset();
      document.getElementById("question-marks").value = "1";
      updateSmsPreview();
      await refreshQuizzes(quizId);
      showAlert("Question added.", "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  quizSelectQuestion.addEventListener("change", loadSelectedQuizQuestions);

  // Add Student Form
  document.getElementById("add-student-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    try {
      const res = await apiRequest("/api/students", {
        method: "POST",
        body: JSON.stringify({
          name: document.getElementById("student-name").value.trim(),
          phone_number: document.getElementById("student-phone").value.trim(),
          email: document.getElementById("student-email").value.trim(),
          grade: document.getElementById("student-grade").value.trim(),
          village: document.getElementById("student-village").value.trim(),
        }),
      });
      e.target.reset();
      document.getElementById("student-grade").value = "Grade 8";
      await Promise.all([refreshStudents(), refreshOverview()]);
      showAlert(`Student "${res.student.name}" registered (Username: ${res.student.username}, default password: demo1234).`, "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  document.getElementById("select-all-students-btn").addEventListener("click", () => {
    const boxes = Array.from(document.querySelectorAll(".student-dispatch-checkbox"));
    const allChecked = boxes.every((b) => b.checked);
    boxes.forEach((b) => {
      b.checked = !allChecked;
    });
  });

  function getSelectedStudents() {
    return Array.from(document.querySelectorAll(".student-dispatch-checkbox:checked")).map((cb) =>
      Number(cb.value)
    );
  }

  // Send Quiz via Simulated SMS Gateway
  document.getElementById("send-quiz-btn").addEventListener("click", async () => {
    clearAlert();
    const quizId = quizSelectSend.value;
    const selectedIds = getSelectedStudents();
    if (!quizId) return showAlert("Please approve and publish a quiz first.", "error");
    if (selectedIds.length === 0) return showAlert("Please select at least one student.", "error");

    const btn = document.getElementById("send-quiz-btn");
    btn.disabled = true;
    try {
      const report = await apiRequest(`/api/quizzes/${quizId}/send`, {
        method: "POST",
        body: JSON.stringify({
          student_ids: selectedIds,
          simulation_mode: document.getElementById("sim-mode-select").value,
        }),
      });
      await Promise.all([refreshLogs(), refreshOverview(), refreshResultsSnapshot()]);
      showAlert(
        `[${report.gateway_label}] Dispatched "${report.quiz_title}" to ${report.sent_count} student(s).`,
        "success"
      );
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  document.getElementById("send-email-btn").addEventListener("click", async () => {
    clearAlert();
    const quizId = quizSelectSend.value;
    const selectedIds = getSelectedStudents();
    if (!quizId) return showAlert("Please approve and publish a quiz first.", "error");
    if (selectedIds.length === 0) return showAlert("Please select at least one student.", "error");

    try {
      const res = await apiRequest(`/api/quizzes/${quizId}/distribute-email`, {
        method: "POST",
        body: JSON.stringify({ student_ids: selectedIds }),
      });
      await Promise.all([refreshEmailLogs(), refreshOverview(), refreshResultsSnapshot()]);
      const modeMsg = res.smtp_configured
        ? `Sent quiz email to ${res.count} student(s) via SMTP.`
        : `Generated ${res.count} email preview(s) in Section 08 (SMTP not configured — no real email sent).`;
      showAlert(modeMsg, res.smtp_configured ? "success" : "info");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  document.getElementById("generate-link-btn").addEventListener("click", async () => {
    clearAlert();
    const quizId = quizSelectSend.value || quizSelectQuestion.value;
    if (!quizId) return showAlert("Please select a quiz first.", "error");

    try {
      const res = await apiRequest(`/api/quizzes/${quizId}/share-link`, {
        method: "POST",
        body: JSON.stringify({ student_ids: getSelectedStudents() }),
      });
      const box = document.getElementById("share-link-result");
      const inp = document.getElementById("share-link-input");
      const anchor = document.getElementById("open-link-anchor");
      inp.value = res.share_url;
      anchor.href = `/quiz-link.html?token=${encodeURIComponent(res.share_token)}`;
      box.classList.remove("hidden");
      await refreshResultsSnapshot();
      showAlert("Shareable web quiz link generated.", "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  document.getElementById("copy-link-btn").addEventListener("click", async () => {
    const val = document.getElementById("share-link-input").value;
    if (navigator.clipboard && val) {
      await navigator.clipboard.writeText(val);
      showAlert("Quiz link copied to clipboard.", "info");
    }
  });

  document.getElementById("download-eml-btn").addEventListener("click", () => {
    if (!activeEmailPreview) return;
    const text = `To: ${activeEmailPreview.recipient_email}\nSubject: ${activeEmailPreview.subject}\nStatus: ${activeEmailPreview.delivery_status}\n\n${activeEmailPreview.body_preview}`;
    const blob = new Blob([text], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `email_preview_${activeEmailPreview.id}.txt`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  function triggerReportDownload(fmt, ext) {
    clearAlert();
    const qid = downloadQuizFilter.value;
    const query = qid ? `&quiz_id=${qid}` : "";
    apiDownload(`/api/reports/download?format=${fmt}${query}`, `graminsms_quiz_report.${ext}`)
      .then(() => showAlert(`Downloaded ${ext.toUpperCase()} report from live SQLite records.`, "success"))
      .catch((err) => showAlert(err.message, "error"));
  }

  document.getElementById("download-csv-btn").addEventListener("click", () => triggerReportDownload("csv", "csv"));
  document.getElementById("download-xlsx-btn").addEventListener("click", () => triggerReportDownload("xlsx", "xlsx"));
  document.getElementById("download-pdf-btn").addEventListener("click", () => triggerReportDownload("pdf", "pdf"));

  document.getElementById("refresh-logs-btn").addEventListener("click", refreshLogs);

  resetDemoBtn.addEventListener("click", async () => {
    clearAlert();
    try {
      const res = await apiRequest("/api/demo/reset", { method: "POST" });
      smsTestAlertsGrid.classList.add("hidden");
      smsTestAlertsGrid.innerHTML = "";
      await loadAllDashboardData();
      showAlert(res.message, "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  loadAllDashboardData().catch((err) => showAlert(err.message, "error"));
});
