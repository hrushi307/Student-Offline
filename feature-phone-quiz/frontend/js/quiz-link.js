/*
 * quiz-link.js
 * Powers the responsive Web Quiz Link interface (/quiz-link.html?token=...).
 * Allows students to complete a published quiz in the browser and receive
 * immediate score and per-question explanations.
 */

document.addEventListener("DOMContentLoaded", () => {
  const params = new URLSearchParams(window.location.search);
  const token = (params.get("token") || "").trim();

  const alertBox = document.getElementById("web-quiz-alert");
  const titleEl = document.getElementById("web-quiz-title");
  const metaEl = document.getElementById("web-quiz-meta");
  const formPanel = document.getElementById("web-quiz-form-panel");
  const resultPanel = document.getElementById("web-quiz-result-panel");
  const studentSelect = document.getElementById("web-student-select");
  const questionsContainer = document.getElementById("web-questions-container");

  function showAlert(msg, type = "info") {
    alertBox.textContent = msg;
    alertBox.className = `alert alert-${type}`;
  }

  if (!token) {
    titleEl.textContent = "Missing Quiz Link Token";
    metaEl.textContent = "Please ask your teacher for a valid shareable quiz URL.";
    showAlert("No quiz token found in the URL.", "error");
    return;
  }

  async function loadWebQuiz() {
    const [quizRes, stuRes] = await Promise.all([
      apiRequest(`/api/public/quiz/${encodeURIComponent(token)}`),
      apiRequest("/api/students"),
    ]);

    const quiz = quizRes.quiz;
    const students = stuRes.students || [];

    titleEl.textContent = quiz.title;
    metaEl.textContent =
      `Topic: ${quiz.topic || quiz.subject} · Difficulty: ${quiz.difficulty} · ` +
      `Duration: ${quiz.duration_minutes} mins · Deadline: ${formatDateTime(quiz.deadline)}`;

    studentSelect.innerHTML =
      `<option value="">-- Choose your name --</option>` +
      students
        .map(
          (s) =>
            `<option value="${s.id}">${escapeHtml(s.name)} (${escapeHtml(s.phone_number)} · ${escapeHtml(s.grade)})</option>`
        )
        .join("");

    questionsContainer.innerHTML = quiz.questions
      .map((q) => {
        const isTF = q.question_type === "TF" || (!q.option_c && !q.option_d);
        const options = isTF
          ? [
              ["A", q.option_a || "True"],
              ["B", q.option_b || "False"],
            ]
          : [
              ["A", q.option_a],
              ["B", q.option_b],
              ["C", q.option_c],
              ["D", q.option_d],
            ];

        return `
          <div class="question-editor-card">
            <p style="font-weight:700; margin-bottom:10px;">
              Q${q.question_order}. ${escapeHtml(q.question_text)}
              <span class="form-hint mono" style="margin-left:6px;">(${q.marks} mark${q.marks > 1 ? "s" : ""})</span>
            </p>
            <div style="display:flex; flex-direction:column; gap:8px;">
              ${options
                .map(
                  ([letter, text]) => `
                  <label style="display:flex; align-items:center; gap:10px; cursor:pointer;">
                    <input type="radio" name="q_${q.id}" value="${letter}" required />
                    <span><strong>${letter})</strong> ${escapeHtml(text)}</span>
                  </label>
                `
                )
                .join("")}
            </div>
          </div>
        `;
      })
      .join("");

    formPanel.classList.remove("hidden");

    document.getElementById("web-quiz-submit-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      alertBox.className = "alert hidden";
      const studentId = Number(studentSelect.value);
      if (!studentId) {
        showAlert("Please select your student name first.", "error");
        return;
      }

      const answers = {};
      for (const q of quiz.questions) {
        const chosen = document.querySelector(`input[name="q_${q.id}"]:checked`);
        if (!chosen) {
          showAlert(`Please answer Question ${q.question_order}.`, "error");
          return;
        }
        answers[String(q.id)] = chosen.value;
      }

      try {
        const res = await apiRequest(`/api/public/quiz/${encodeURIComponent(token)}/submit`, {
          method: "POST",
          body: JSON.stringify({ student_id: studentId, answers }),
        });

        formPanel.classList.add("hidden");
        resultPanel.classList.remove("hidden");
        document.getElementById("web-result-score").textContent =
          `Score: ${res.result.total_score}/${res.result.max_score} (${Math.round(res.result.percentage)}%)`;

        document.getElementById("web-result-feedback").innerHTML = res.feedback
          .map(
            (f) => `
            <div class="question-editor-card">
              <div style="display:flex; justify-content:space-between; gap:10px;">
                <strong>Q${f.question_order}. ${escapeHtml(f.question_text)}</strong>
                ${
                  f.is_correct
                    ? `<span class="status-text status-ok">✓ Correct</span>`
                    : `<span class="status-text status-err">! Incorrect (Ans: ${escapeHtml(f.correct_option)})</span>`
                }
              </div>
              <div class="form-hint" style="margin-top:4px;">Your answer: <strong>${escapeHtml(f.selected_option)}</strong></div>
              ${f.explanation ? `<div class="form-hint" style="margin-top:4px;">${escapeHtml(f.explanation)}</div>` : ""}
            </div>
          `
          )
          .join("");
        showAlert(`Thank you, ${res.student_name}! Your score has been saved.`, "success");
      } catch (err) {
        showAlert(err.message, "error");
      }
    });
  }

  loadWebQuiz().catch((err) => {
    titleEl.textContent = "Quiz Unavailable";
    metaEl.textContent = "Could not load quiz from link.";
    showAlert(err.message, "error");
  });
});
