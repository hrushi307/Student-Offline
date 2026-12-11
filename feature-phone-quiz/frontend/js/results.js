/*
 * results.js
 * Powers the Results & Analytics Dashboard (Teacher-authorized):
 * - Role check (/api/auth/me)
 * - Quiz filter & KPI summary
 * - Chart.js Bar Chart (Student Scores) & Doughnut Chart (Delivered, Retried, Delayed, Retry Failed, Failed, Pending)
 * - Leaderboard, Non-Responders, and Failed/Delayed/Retried SMS Records
 */

document.addEventListener("DOMContentLoaded", async () => {
  const unauthorizedPanel = document.getElementById("results-unauthorized-panel");
  const unauthorizedMsg = document.getElementById("results-unauthorized-msg");
  const studentHomeLink = document.getElementById("results-student-home");
  const authorizedContent = document.getElementById("results-authorized-content");
  const filterControls = document.getElementById("results-filter-controls");
  const logoutBtn = document.getElementById("results-logout-btn");

  const session = await getCurrentSession();
  if (!session || session.role !== "teacher") {
    unauthorizedPanel.classList.remove("hidden");
    if (session && session.role === "student") {
      unauthorizedMsg.textContent =
        "Access denied: Class performance reports are only available to Teachers.";
      studentHomeLink.classList.remove("hidden");
    }
    return;
  }

  authorizedContent.classList.remove("hidden");
  filterControls.classList.remove("hidden");
  logoutBtn.classList.remove("hidden");
  logoutBtn.addEventListener("click", logoutAndRedirect);

  const quizFilter = document.getElementById("results-quiz-filter");
  const refreshBtn = document.getElementById("refresh-results-btn");

  let scoresChart = null;
  let deliveryChart = null;

  async function loadQuizFilterOptions() {
    const data = await apiRequest("/api/quizzes");
    const quizzes = data.quizzes || [];
    quizFilter.innerHTML =
      `<option value="">All Quizzes</option>` +
      quizzes.map((q) => `<option value="${q.id}">${escapeHtml(q.title)}</option>`).join("");
  }

  function renderCharts(results, deliveryCounts) {
    if (typeof Chart === "undefined") {
      return;
    }

    const barCtx = document.getElementById("scores-bar-chart").getContext("2d");
    const labels = results.map((r) => r.student_name);
    const scores = results.map((r) => r.percentage);

    if (scoresChart) scoresChart.destroy();
    scoresChart = new Chart(barCtx, {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Score Percentage (%)",
            data: scores,
            backgroundColor: results.map((r) =>
              r.percentage >= 70 ? "#1b4332" : r.percentage >= 40 ? "#40916c" : "#d97706"
            ),
            borderRadius: 6,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
          y: {
            beginAtZero: true,
            max: 100,
            ticks: { callback: (v) => v + "%" },
          },
        },
        plugins: {
          legend: { display: false },
        },
      },
    });

    const doughnutCtx = document.getElementById("delivery-doughnut-chart").getContext("2d");
    const breakdown = deliveryCounts.status_breakdown || {};
    const statusLabels = ["Delivered", "Retried", "Delayed", "Retry Failed", "Failed", "Pending"];
    const statusValues = statusLabels.map((k) => breakdown[k] || 0);

    if (deliveryChart) deliveryChart.destroy();
    deliveryChart = new Chart(doughnutCtx, {
      type: "doughnut",
      data: {
        labels: statusLabels,
        datasets: [
          {
            data: statusValues,
            backgroundColor: ["#16a34a", "#eab308", "#d97706", "#dc2626", "#991b1b", "#64748b"],
            borderWidth: 1,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom" },
        },
      },
    });
  }

  async function loadReports() {
    const selectedQuiz = quizFilter.value;
    const query = selectedQuiz ? `?quiz_id=${selectedQuiz}` : "";

    const [resultsData, deliveryData] = await Promise.all([
      apiRequest(`/api/results${query}`),
      apiRequest(`/api/delivery-reports${query}`),
    ]);

    const summary = resultsData.summary || {};
    const results = resultsData.results || [];
    const nonResponders = resultsData.non_responders || [];
    const failedRecords = deliveryData.failed_records || [];

    document.getElementById("res-total-assigned").textContent = summary.total_assigned || 0;
    document.getElementById("res-completed").textContent = summary.completed || 0;
    document.getElementById("res-non-responders").textContent = summary.non_responders || 0;
    document.getElementById("res-avg-pct").textContent = `${Math.round(summary.average_percentage || 0)}%`;

    const lbBody = document.getElementById("results-leaderboard-tbody");
    if (results.length === 0) {
      lbBody.innerHTML = `<tr><td colspan="10" class="form-hint">No quiz assignments found.</td></tr>`;
    } else {
      lbBody.innerHTML = results
        .map(
          (r, idx) => `
          <tr>
            <td class="num-col">#${idx + 1}</td>
            <td><strong>${escapeHtml(r.student_name)}</strong></td>
            <td>${escapeHtml(r.quiz_title)}</td>
            <td class="num-col">${r.total_questions}</td>
            <td class="num-col">${r.correct_answers}</td>
            <td class="num-col">${r.incorrect_answers}</td>
            <td class="num-col">${r.total_score}/${r.max_score}</td>
            <td class="num-col">${Math.round(r.percentage)}%</td>
            <td>${renderStatusHtml(r.response_status)}</td>
            <td>${renderStatusHtml(r.latest_delivery_status || "Pending")}</td>
          </tr>
        `
        )
        .join("");
    }

    const nrBody = document.getElementById("non-responders-tbody");
    if (nonResponders.length === 0) {
      nrBody.innerHTML = `<tr><td colspan="5" class="form-hint">All assigned students have responded.</td></tr>`;
    } else {
      nrBody.innerHTML = nonResponders
        .map(
          (n) => `
          <tr>
            <td><strong>${escapeHtml(n.student_name)}</strong></td>
            <td class="mono">${escapeHtml(n.phone_number)}</td>
            <td>${escapeHtml(n.village || "—")}</td>
            <td>${escapeHtml(n.quiz_title)}</td>
            <td>${renderStatusHtml(n.status)}</td>
          </tr>
        `
        )
        .join("");
    }

    const failBody = document.getElementById("failed-deliveries-tbody");
    if (failedRecords.length === 0) {
      failBody.innerHTML = `<tr><td colspan="5" class="form-hint">No failed, delayed, or retried deliveries recorded.</td></tr>`;
    } else {
      failBody.innerHTML = failedRecords
        .map(
          (f) => `
          <tr>
            <td>${escapeHtml(f.student_name || "Unknown")}</td>
            <td class="mono">${escapeHtml(f.phone_number)}</td>
            <td>${renderStatusHtml(f.delivery_status)}</td>
            <td class="num-col">${f.attempt_number || (f.retry_count || 0) + 1}</td>
            <td style="font-size:0.84rem; color:var(--color-text-muted);">${escapeHtml(f.error_reason || "—")}</td>
          </tr>
        `
        )
        .join("");
    }

    renderCharts(results, deliveryData.counts || {});
  }

  quizFilter.addEventListener("change", loadReports);
  refreshBtn.addEventListener("click", loadReports);

  loadQuizFilterOptions().then(loadReports).catch((err) => {
    console.error("Error loading results:", err);
  });
});
