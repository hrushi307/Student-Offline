/*
 * student.js
 * Powers the Student Dashboard & Feature-Phone SMS Simulator:
 * - Enforces Student role session guard on /student.html
 * - Displays Student Name, ID, Available Quizzes, and Start Quiz workflow
 * - Interactive Quiz Runner: Submit Answer, Next Question, Quiz Progress, Final Score & Review
 * - Feature-Phone SMS Simulator scoped strictly to the logged-in student
 * - Student SMS Error Testing (Test SMS Errors, Test Again, Reset Error Logs)
 */

document.addEventListener("DOMContentLoaded", async () => {
  const unauthorizedPanel = document.getElementById("student-unauthorized-panel");
  const unauthorizedMsg = document.getElementById("student-unauthorized-msg");
  const wrongRoleHomeBtn = document.getElementById("student-wrong-role-home");
  const dashboardMain = document.getElementById("student-dashboard-main");
  const logoutBtn = document.getElementById("student-logout-btn");

  const session = await getCurrentSession();
  if (!session || session.role !== "student") {
    unauthorizedPanel.classList.remove("hidden");
    if (session && session.role === "teacher") {
      unauthorizedMsg.textContent =
        "You are signed in as a Teacher. Only Student accounts can access the Student Dashboard.";
      wrongRoleHomeBtn.classList.remove("hidden");
      logoutBtn.classList.remove("hidden");
      logoutBtn.addEventListener("click", logoutAndRedirect);
    }
    return;
  }

  dashboardMain.classList.remove("hidden");
  logoutBtn.classList.remove("hidden");
  logoutBtn.addEventListener("click", logoutAndRedirect);

  const alertBox = document.getElementById("student-alert");
  const quizzesGrid = document.getElementById("student-quizzes-grid");

  // Quiz runner elements
  const runnerSection = document.getElementById("student-quiz-runner");
  const runnerTitle = document.getElementById("runner-quiz-title");
  const runnerMeta = document.getElementById("runner-quiz-meta");
  const runnerStatusWrap = document.getElementById("runner-submission-status");
  const runnerProgressLabel = document.getElementById("runner-progress-label");
  const runnerProgressPct = document.getElementById("runner-progress-pct");
  const runnerProgressTrack = document.getElementById("runner-progress-track");
  const runnerProgressFill = document.getElementById("runner-progress-fill");
  const runnerQuestionPanel = document.getElementById("runner-question-panel");
  const runnerQuestionHeading = document.getElementById("runner-question-heading");
  const runnerOptionsContainer = document.getElementById("runner-options-container");
  const runnerFeedbackBox = document.getElementById("runner-feedback-box");
  const runnerSubmitBtn = document.getElementById("runner-submit-btn");
  const runnerNextBtn = document.getElementById("runner-next-btn");
  const runnerViewScoreBtn = document.getElementById("runner-view-score-btn");
  const runnerResultPanel = document.getElementById("runner-result-panel");

  // Feature-Phone Simulator elements
  const phoneActiveNumber = document.getElementById("phone-active-number");
  const phoneInbox = document.getElementById("phone-inbox");
  const replyForm = document.getElementById("phone-reply-form");
  const replyInput = document.getElementById("phone-reply-input");
  const activeQuestionBox = document.getElementById("active-question-box");
  const deliveryTbody = document.getElementById("student-delivery-tbody");

  // SMS Error Testing elements
  const testErrorsBtn = document.getElementById("btn-student-test-errors");
  const retestErrorsBtn = document.getElementById("btn-student-retest-errors");
  const resetErrorsBtn = document.getElementById("btn-student-reset-errors");
  const errorSummaryBox = document.getElementById("student-error-summary");
  const errorCardsBox = document.getElementById("student-error-cards");
  const errorLogsTbody = document.getElementById("student-error-logs-tbody");

  let studentProfile = session.student || session.user;
  let quizzesCache = [];
  let activeRunnerQuizId = null;
  let activeQuestionId = null;
  let selectedChoice = "";
  let awaitingNextAdvance = false;

  function showAlert(msg, type = "info") {
    alertBox.textContent = msg;
    alertBox.className = `alert alert-${type}`;
  }

  function clearAlert() {
    alertBox.className = "alert hidden";
  }

  function renderProfileBanner(student, quizzes) {
    studentProfile = student;
    const formattedId = `STU-${String(student.id).padStart(3, "0")}`;
    document.getElementById("stu-profile-name").textContent = student.name;
    document.getElementById("stu-profile-meta").textContent =
      `${student.grade || "Student"} · ${student.village || "Community"} · ${student.email || student.phone_number}`;
    document.getElementById("stu-profile-id").textContent = `ID: ${formattedId}`;

    document.getElementById("kpi-stu-name").textContent = student.name;
    document.getElementById("kpi-stu-username").textContent = student.username ? `@${student.username}` : student.email || "";
    document.getElementById("kpi-stu-id").textContent = formattedId;
    document.getElementById("kpi-stu-phone").textContent = student.phone_number;

    const completed = quizzes.filter((q) => q.submission_status === "Completed");
    document.getElementById("kpi-stu-total-quizzes").textContent = String(quizzes.length);
    document.getElementById("kpi-stu-completed-note").textContent = `${completed.length} completed`;

    const latestScored = completed[0] || quizzes.find((q) => q.answered_count > 0);
    if (latestScored && latestScored.score_summary) {
      const s = latestScored.score_summary;
      document.getElementById("kpi-stu-latest-score").textContent = `${s.total_score} / ${s.max_score} (${Math.round(s.percentage)}%)`;
      document.getElementById("kpi-stu-latest-status").textContent = `${latestScored.title} · ${latestScored.submission_status}`;
    } else {
      document.getElementById("kpi-stu-latest-score").textContent = "—";
      document.getElementById("kpi-stu-latest-status").textContent = "Start a quiz below";
    }
  }

  function renderAvailableQuizzes(quizzes) {
    if (!quizzes.length) {
      quizzesGrid.innerHTML = `<p class="form-hint">No published quizzes are available right now. Check back after your teacher publishes a quiz.</p>`;
      return;
    }

    quizzesGrid.innerHTML = quizzes
      .map((q) => {
        const s = q.score_summary || { total_score: 0, max_score: q.total_marks, percentage: 0 };
        const isDone = q.submission_status === "Completed";
        const isLate = q.submission_status === "Late" && !isDone;
        const btnLabel = isDone
          ? "View Final Score"
          : q.answered_count > 0 || q.submission_status === "In Progress"
          ? "Continue Quiz"
          : "Start Quiz";
        const btnClass = isDone ? "btn-outline" : "btn-primary";
        const scoreLine =
          isDone || q.answered_count > 0
            ? `<div class="form-hint mono">Score: ${s.total_score}/${s.max_score} (${Math.round(s.percentage)}%) · Progress: ${q.answered_count}/${q.total_questions}</div>`
            : `<div class="form-hint">Questions: ${q.total_questions} · Total Marks: ${q.total_marks} · ${q.duration_minutes} mins</div>`;

        return `
          <article class="student-quiz-card">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px; margin-bottom:6px;">
                <strong style="color:var(--color-primary); font-size:1rem;">${escapeHtml(q.title)}</strong>
                ${renderStatusHtml(q.submission_status)}
              </div>
              <div class="form-hint" style="margin-bottom:6px;">
                ${escapeHtml(q.subject)} · Difficulty: ${escapeHtml(q.difficulty)} · Due ${escapeHtml(formatDateTime(q.deadline))}
              </div>
              ${scoreLine}
            </div>
            <div>
              <button type="button" class="btn ${btnClass} btn-sm start-quiz-card-btn" data-quiz-id="${q.id}" ${isLate ? "disabled" : ""}>
                ${isLate ? "Deadline Passed" : btnLabel}
              </button>
            </div>
          </article>
        `;
      })
      .join("");

    quizzesGrid.querySelectorAll(".start-quiz-card-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const qid = Number(btn.getAttribute("data-quiz-id"));
        handleStartOrOpenQuiz(qid);
      });
    });
  }

  function renderQuizRunner(quiz) {
    if (!quiz) {
      runnerSection.classList.add("hidden");
      return;
    }

    activeRunnerQuizId = quiz.id;
    runnerSection.classList.remove("hidden");
    runnerTitle.textContent = quiz.title;
    runnerMeta.textContent = `${quiz.subject} · ${quiz.difficulty} · ${quiz.duration_minutes} mins · Due ${formatDateTime(quiz.deadline)}`;
    runnerStatusWrap.innerHTML = renderStatusHtml(quiz.submission_status);

    const totalQ = quiz.total_questions || 1;
    const answeredCount = quiz.answered_count || 0;
    const pct = Math.min(100, Math.round((answeredCount / totalQ) * 100));
    runnerProgressLabel.textContent = `Quiz Progress: ${answeredCount} of ${totalQ} questions answered`;
    runnerProgressPct.textContent = `${pct}%`;
    runnerProgressTrack.setAttribute("aria-valuenow", String(pct));
    runnerProgressFill.style.width = `${pct}%`;

    const isCompleted = quiz.submission_status === "Completed" || answeredCount >= totalQ;
    const nextUnanswered = quiz.questions.find((item) => !item.answered);

    if (isCompleted && !awaitingNextAdvance) {
      renderFinalScorePanel(quiz);
      return;
    }

    if (!awaitingNextAdvance && nextUnanswered) {
      runnerResultPanel.classList.add("hidden");
      runnerQuestionPanel.classList.remove("hidden");
      runnerFeedbackBox.className = "alert hidden";
      runnerNextBtn.classList.add("hidden");
      runnerViewScoreBtn.classList.add("hidden");
      runnerSubmitBtn.classList.remove("hidden");
      runnerSubmitBtn.disabled = false;
      runnerSubmitBtn.textContent = "Submit Answer";

      activeQuestionId = nextUnanswered.id;
      selectedChoice = "";
      runnerQuestionHeading.textContent = `Question ${nextUnanswered.question_order} of ${totalQ}: ${nextUnanswered.question_text}`;

      const isTF = nextUnanswered.question_type === "TF" || (!nextUnanswered.option_c && !nextUnanswered.option_d);
      const opts = [
        { key: "A", text: nextUnanswered.option_a },
        { key: "B", text: nextUnanswered.option_b },
      ];
      if (!isTF) {
        opts.push({ key: "C", text: nextUnanswered.option_c });
        opts.push({ key: "D", text: nextUnanswered.option_d });
      }

      runnerOptionsContainer.innerHTML = opts
        .map(
          (opt) => `
            <label class="quiz-option-card" data-opt="${opt.key}">
              <input type="radio" name="runner-opt" value="${opt.key}" />
              <span><strong>${opt.key})</strong> ${escapeHtml(opt.text)}</span>
            </label>
          `
        )
        .join("");

      runnerOptionsContainer.querySelectorAll(".quiz-option-card").forEach((card) => {
        card.addEventListener("click", () => {
          if (awaitingNextAdvance) return;
          selectedChoice = card.getAttribute("data-opt");
          runnerOptionsContainer.querySelectorAll(".quiz-option-card").forEach((c) => c.classList.remove("selected"));
          card.classList.add("selected");
          const radio = card.querySelector("input[type=radio]");
          if (radio) radio.checked = true;
        });
      });
    }
  }

  function renderFinalScorePanel(quiz) {
    runnerQuestionPanel.classList.add("hidden");
    runnerResultPanel.classList.remove("hidden");
    const s = quiz.score_summary || {
      total_score: 0,
      max_score: quiz.total_marks,
      percentage: 0,
      correct_answers: 0,
      incorrect_answers: 0,
    };
    document.getElementById("runner-final-score").textContent = `${s.total_score} / ${s.max_score}`;
    document.getElementById("runner-final-pct").textContent = `${Math.round(s.percentage)}%`;
    document.getElementById("runner-correct-count").textContent = String(s.correct_answers);
    document.getElementById("runner-incorrect-count").textContent = String(s.incorrect_answers);
    document.getElementById("runner-final-status").textContent = quiz.submission_status;

    const reviewList = document.getElementById("runner-review-list");
    reviewList.innerHTML = quiz.questions
      .map((q) => {
        const badge = q.is_correct
          ? `<span class="status-text status-ok">✓ Correct</span>`
          : `<span class="status-text status-err">! Incorrect</span>`;
        return `
          <div class="question-editor-card">
            <div class="question-editor-head">
              <strong>Q${q.question_order}. ${escapeHtml(q.question_text)}</strong>
              ${badge}
            </div>
            <div class="form-hint">
              Your answer: <strong class="mono">${escapeHtml(q.selected_option || "—")}</strong>
              · Correct answer: <strong class="mono">${escapeHtml(q.correct_option || "—")}</strong>
            </div>
            ${q.explanation ? `<div class="form-hint" style="margin-top:4px;">${escapeHtml(q.explanation)}</div>` : ""}
          </div>
        `;
      })
      .join("");
  }

  async function loadStudentQuizzes() {
    const data = await apiRequest("/api/student/quizzes");
    quizzesCache = data.quizzes || [];
    renderProfileBanner(data.student, quizzesCache);
    renderAvailableQuizzes(quizzesCache);

    if (activeRunnerQuizId) {
      const updated = quizzesCache.find((q) => q.id === activeRunnerQuizId);
      if (updated) {
        renderQuizRunner(updated);
      }
    }
  }

  async function handleStartOrOpenQuiz(quizId) {
    clearAlert();
    awaitingNextAdvance = false;
    const existing = quizzesCache.find((q) => q.id === quizId);
    if (existing && existing.submission_status === "Completed") {
      renderQuizRunner(existing);
      runnerSection.scrollIntoView({ behavior: "smooth", block: "start" });
      return;
    }
    try {
      const res = await apiRequest(`/api/student/quiz/${quizId}/start`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      await loadStudentQuizzes();
      await loadInbox();
      if (res.quiz) {
        renderQuizRunner(res.quiz);
        runnerSection.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    } catch (err) {
      showAlert(err.message, "error");
    }
  }

  runnerSubmitBtn.addEventListener("click", async () => {
    if (!activeRunnerQuizId || !activeQuestionId) return;
    if (!selectedChoice) {
      showAlert("Please select an answer option before submitting.", "error");
      return;
    }
    clearAlert();
    runnerSubmitBtn.disabled = true;
    runnerSubmitBtn.textContent = "Submitting...";

    try {
      const res = await apiRequest(`/api/student/quiz/${activeRunnerQuizId}/answer`, {
        method: "POST",
        body: JSON.stringify({
          question_id: activeQuestionId,
          selected_option: selectedChoice,
        }),
      });

      awaitingNextAdvance = true;
      runnerSubmitBtn.classList.add("hidden");

      const statusLine = res.is_correct
        ? `✓ Correct! Your answer (${res.selected_option}) has been recorded.`
        : `! Incorrect. Correct answer is ${res.correct_option}. Your answer has been recorded.`;
      const expLine = res.explanation ? ` ${res.explanation}` : "";
      runnerFeedbackBox.textContent = `${statusLine}${expLine}`;
      runnerFeedbackBox.className = `alert ${res.is_correct ? "alert-success" : "alert-error"}`;

      if (res.completed) {
        runnerNextBtn.classList.add("hidden");
        runnerViewScoreBtn.classList.remove("hidden");
      } else {
        runnerViewScoreBtn.classList.add("hidden");
        runnerNextBtn.classList.remove("hidden");
      }

      // Refresh progress bar & KPI cards immediately
      if (res.quiz) {
        const totalQ = res.quiz.total_questions || 1;
        const ansCnt = res.quiz.answered_count || 0;
        const pct = Math.min(100, Math.round((ansCnt / totalQ) * 100));
        runnerProgressLabel.textContent = `Quiz Progress: ${ansCnt} of ${totalQ} questions answered`;
        runnerProgressPct.textContent = `${pct}%`;
        runnerProgressFill.style.width = `${pct}%`;
        runnerStatusWrap.innerHTML = renderStatusHtml(res.quiz.submission_status);
      }

      await loadStudentQuizzes();
      await loadInbox();
    } catch (err) {
      runnerSubmitBtn.disabled = false;
      runnerSubmitBtn.textContent = "Submit Answer";
      showAlert(err.message, "error");
    }
  });

  runnerNextBtn.addEventListener("click", () => {
    awaitingNextAdvance = false;
    const quiz = quizzesCache.find((q) => q.id === activeRunnerQuizId);
    if (quiz) renderQuizRunner(quiz);
  });

  runnerViewScoreBtn.addEventListener("click", () => {
    awaitingNextAdvance = false;
    const quiz = quizzesCache.find((q) => q.id === activeRunnerQuizId);
    if (quiz) renderQuizRunner(quiz);
  });

  // =========================================================================
  // Feature-Phone SMS Simulator (Scoped to Authenticated Student)
  // =========================================================================
  async function loadInbox() {
    const data = await apiRequest("/api/student/inbox");
    const student = data.student;
    const assignment = data.assignment;
    const currentQ = data.current_question;
    const result = data.result;
    const messages = data.messages || [];

    phoneActiveNumber.textContent = student.phone_number;

    if (messages.length === 0) {
      phoneInbox.innerHTML = `
        <div class="sms-bubble sms-outbound">
          No SMS messages yet for ${escapeHtml(student.name)}. Ask your teacher to send a quiz.
        </div>
      `;
    } else {
      phoneInbox.innerHTML = messages
        .map((m) => {
          const cls = m.direction === "INBOUND" ? "sms-inbound" : "sms-outbound";
          const statusNote =
            m.direction === "OUTBOUND"
              ? `${m.delivery_status} · ${m.char_count}/160 chars · ${m.delay_ms}ms`
              : `Sent · ${m.char_count} chars`;
          return `
            <div class="sms-bubble ${cls}">
              <div>${escapeHtml(m.message_text)}</div>
              <span class="sms-meta">${escapeHtml(statusNote)}</span>
            </div>
          `;
        })
        .join("");
      phoneInbox.scrollTop = phoneInbox.scrollHeight;
    }

    document.getElementById("stu-status").textContent = assignment ? assignment.status : "No Quiz";
    if (result) {
      document.getElementById("stu-score").textContent = `${result.total_score} / ${result.max_score}`;
      document.getElementById("stu-pct").textContent = `${Math.round(result.percentage)}%`;
    } else {
      document.getElementById("stu-score").textContent = "0 / 0";
      document.getElementById("stu-pct").textContent = "0%";
    }

    document.getElementById("stu-quiz-title").textContent = assignment
      ? `${assignment.quiz_title} (${assignment.total_questions} Qs)`
      : "No active quiz";

    if (!assignment) {
      activeQuestionBox.innerHTML = `<p class="form-hint">No quiz assigned via SMS yet. Start any available quiz above or ask your teacher to send an SMS quiz.</p>`;
    } else if (assignment.status === "Completed") {
      activeQuestionBox.innerHTML = `
        <div class="alert alert-success" style="margin-bottom:0;">
          <strong>Quiz Completed!</strong> Score: <span class="mono">${result ? result.total_score : 0}/${result ? result.max_score : 0}</span>
          (${result ? Math.round(result.percentage) : 0}%).
        </div>
      `;
    } else if (assignment.status === "Late") {
      activeQuestionBox.innerHTML = `
        <div class="alert alert-error" style="margin-bottom:0;">
          <strong>Deadline Passed.</strong> Late answers are rejected for this quiz.
        </div>
      `;
    } else if (currentQ) {
      const isTF = currentQ.question_type === "TF" || (!currentQ.option_c && !currentQ.option_d);
      const cdButtons = isTF
        ? ""
        : `<button type="button" class="btn btn-outline quick-answer-btn" data-ans="C">C) ${escapeHtml(currentQ.option_c)}</button>
           <button type="button" class="btn btn-outline quick-answer-btn" data-ans="D">D) ${escapeHtml(currentQ.option_d)}</button>`;
      activeQuestionBox.innerHTML = `
        <p style="font-weight:700; margin-bottom:10px;">
          Question ${currentQ.question_order} of ${assignment.total_questions}: ${escapeHtml(currentQ.question_text)}
        </p>
        <div class="grid-2" style="gap:10px;">
          <button type="button" class="btn btn-outline quick-answer-btn" data-ans="A">A) ${escapeHtml(currentQ.option_a)}</button>
          <button type="button" class="btn btn-outline quick-answer-btn" data-ans="B">B) ${escapeHtml(currentQ.option_b)}</button>
          ${cdButtons}
        </div>
      `;
      activeQuestionBox.querySelectorAll(".quick-answer-btn").forEach((btn) => {
        btn.addEventListener("click", () => submitReply(btn.getAttribute("data-ans")));
      });
    } else {
      activeQuestionBox.innerHTML = `
        <p class="form-hint" style="margin-bottom:10px;">
          Quiz is ready! Press <strong>START</strong> on the phone keypad or click below to receive Question 1.
        </p>
        <button type="button" class="btn btn-primary btn-sm" id="inline-start-btn">Reply START</button>
      `;
      document.getElementById("inline-start-btn").addEventListener("click", () => submitReply("START"));
    }

    if (messages.length === 0) {
      deliveryTbody.innerHTML = `<tr><td colspan="5" class="form-hint">No SMS history yet.</td></tr>`;
    } else {
      deliveryTbody.innerHTML = messages
        .slice()
        .reverse()
        .map(
          (m) => `
          <tr>
            <td class="mono">${escapeHtml(m.direction)}</td>
            <td style="font-size:0.84rem;">${escapeHtml(m.message_text)}</td>
            <td class="num-col">${m.char_count}/160</td>
            <td>${renderStatusHtml(m.delivery_status)}</td>
            <td class="num-col">${m.delay_ms}</td>
          </tr>
        `
        )
        .join("");
    }
  }

  async function submitReply(messageText) {
    clearAlert();
    try {
      await apiRequest("/api/student/reply", {
        method: "POST",
        body: JSON.stringify({
          message: messageText,
          simulation_mode: "fast",
        }),
      });
      replyInput.value = "";
      await Promise.all([loadInbox(), loadStudentQuizzes()]);
    } catch (err) {
      showAlert(err.message, "error");
    }
  }

  replyForm.addEventListener("submit", (e) => {
    e.preventDefault();
    submitReply(replyInput.value);
  });

  document.getElementById("refresh-inbox-btn").addEventListener("click", () => {
    loadInbox().catch((err) => showAlert(err.message, "error"));
  });

  document.getElementById("refresh-student-dashboard-btn").addEventListener("click", () => {
    Promise.all([loadStudentQuizzes(), loadInbox()]).catch((err) => showAlert(err.message, "error"));
  });

  document.querySelectorAll(".key-btn[data-key]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.getAttribute("data-key");
      if (key === "START" || key === "A" || key === "B" || key === "C" || key === "D") {
        replyInput.value = key;
      } else if (key === "0") {
        replyInput.value += " ";
      } else {
        replyInput.value += key;
      }
      replyInput.focus();
    });
  });

  document.getElementById("keypad-clear-btn").addEventListener("click", () => {
    replyInput.value = "";
    replyInput.focus();
  });

  document.getElementById("keypad-send-btn").addEventListener("click", () => {
    submitReply(replyInput.value);
  });

  document.querySelectorAll(".quick-cmd-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      submitReply(btn.getAttribute("data-cmd"));
    });
  });

  // =========================================================================
  // Student SMS Error Testing Panel
  // =========================================================================
  function renderStudentErrorRecords(records) {
    if (!records || records.length === 0) {
      errorCardsBox.innerHTML = "";
      return;
    }
    errorCardsBox.innerHTML = records
      .map((rec) => {
        const cls =
          rec.status_color === "green"
            ? "sms-alert-green"
            : rec.status_color === "yellow"
            ? "sms-alert-yellow"
            : "sms-alert-red";
        const retryText =
          rec.retried || rec.retry_count > 0
            ? `Yes (1 retry · Attempt #${rec.attempt_number || 2})`
            : `No (Attempt #${rec.attempt_number || 1})`;
        return `
          <div class="sms-alert-card ${cls}">
            <div class="sms-alert-title">
              <span>${escapeHtml(rec.error_type || "SMS Alert")}</span>
              <span>${renderStatusHtml(rec.delivery_status)}</span>
            </div>
            <div style="font-weight:600; margin-bottom:4px;">${escapeHtml(rec.alert_message || rec.error_reason)}</div>
            <div class="form-hint" style="color:inherit; opacity:0.9;">
              Reason: ${escapeHtml(rec.error_reason || "—")}
            </div>
            <div class="form-hint mono" style="color:inherit; margin-top:4px;">
              Retried: ${escapeHtml(retryText)} · Chars: ${rec.char_count}/160
            </div>
          </div>
        `;
      })
      .join("");
  }

  async function loadStudentErrorLogs() {
    const res = await apiRequest("/api/student/test-logs");
    const logs = res.logs || [];
    if (logs.length > 0) {
      retestErrorsBtn.classList.remove("hidden");
    }
    if (!logs.length) {
      errorLogsTbody.innerHTML = `<tr><td colspan="7" class="form-hint">No student SMS error tests recorded yet. Click "Test SMS Errors" above.</td></tr>`;
      return;
    }
    errorLogsTbody.innerHTML = logs
      .map((row) => {
        const retryTxt = row.retry_count > 0 ? `Yes (1 retry · Attempt #${row.attempt_number || 2})` : `No (Attempt #${row.attempt_number || 1})`;
        return `
          <tr>
            <td class="mono">${escapeHtml(formatDateTime(row.created_at))}</td>
            <td class="mono">${escapeHtml(row.phone_number)}</td>
            <td><strong>${escapeHtml(row.error_type || "Test")}</strong></td>
            <td style="font-size:0.83rem;">${escapeHtml(row.message_text)}</td>
            <td class="num-col">${row.char_count}/160</td>
            <td class="mono">${escapeHtml(retryTxt)}</td>
            <td>${renderStatusHtml(row.delivery_status)}</td>
          </tr>
        `;
      })
      .join("");
  }

  async function runStudentErrorSimulation() {
    testErrorsBtn.disabled = true;
    retestErrorsBtn.disabled = true;
    testErrorsBtn.textContent = "Simulating...";
    try {
      const res = await apiRequest("/api/student/simulate-errors", {
        method: "POST",
        body: JSON.stringify({}),
      });
      renderStudentErrorRecords(res.records || []);
      errorSummaryBox.textContent =
        `Simulated all 4 SMS error cases for ${studentProfile.name} via ${res.gateway_label}. Your quiz scores remain untouched.`;
      errorSummaryBox.className = "alert alert-info";
      retestErrorsBtn.classList.remove("hidden");
      await Promise.all([loadStudentErrorLogs(), loadInbox()]);
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      testErrorsBtn.disabled = false;
      retestErrorsBtn.disabled = false;
      testErrorsBtn.textContent = "Test SMS Errors";
    }
  }

  testErrorsBtn.addEventListener("click", runStudentErrorSimulation);
  retestErrorsBtn.addEventListener("click", runStudentErrorSimulation);

  resetErrorsBtn.addEventListener("click", async () => {
    try {
      await apiRequest("/api/student/test-logs/reset", {
        method: "POST",
        body: JSON.stringify({}),
      });
      errorCardsBox.innerHTML = "";
      errorSummaryBox.className = "alert hidden";
      retestErrorsBtn.classList.add("hidden");
      await Promise.all([loadStudentErrorLogs(), loadInbox()]);
      showAlert("Simulated SMS error logs cleared cleanly.", "success");
    } catch (err) {
      showAlert(err.message, "error");
    }
  });

  Promise.all([loadStudentQuizzes(), loadInbox(), loadStudentErrorLogs()]).catch((err) => {
    showAlert(err.message, "error");
  });
});
