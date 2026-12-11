/*
 * login.js
 * Powers the First Login Page (Smart Learning – SMS Quiz Service):
 * - Role toggle (Teacher / Student)
 * - Email/Username & Password validation + Show/Hide Password
 * - Demo Login buttons for Teacher & Student testing
 * - Forgot Password verified reset workflow
 * - Live platform stats & existing session check
 */

document.addEventListener("DOMContentLoaded", async () => {
  const alertBox = document.getElementById("login-alert");
  const loginForm = document.getElementById("primary-login-form");
  const identifierInput = document.getElementById("login-identifier");
  const passwordInput = document.getElementById("login-password");
  const roleInput = document.getElementById("login-role");
  const loginSubmitBtn = document.getElementById("login-submit-btn");
  const togglePasswordBtn = document.getElementById("toggle-password-btn");

  const roleTabs = document.querySelectorAll(".role-tab-btn");
  const demoTeacherBtn = document.getElementById("demo-teacher-btn");
  const demoStudentBtn = document.getElementById("demo-student-btn");

  const forgotToggleBtn = document.getElementById("forgot-toggle-btn");
  const forgotPanel = document.getElementById("forgot-password-panel");
  const forgotForm = document.getElementById("forgot-password-form");
  const forgotRoleSelect = document.getElementById("forgot-role");
  const forgotVerifyLabel = document.getElementById("forgot-verify-label");
  const forgotVerifyInput = document.getElementById("forgot-verify-input");

  const activeSessionBanner = document.getElementById("active-session-banner");
  const activeSessionText = document.getElementById("active-session-text");
  const continueDashboardLink = document.getElementById("continue-dashboard-link");
  const headerLoginCta = document.getElementById("header-auth-cta");
  const signOutCurrentBtn = document.getElementById("sign-out-current-btn");

  function showAlert(msg, type = "error") {
    alertBox.textContent = msg;
    alertBox.className = `alert alert-${type}`;
  }

  function clearAlert() {
    alertBox.className = "alert hidden";
    alertBox.textContent = "";
  }

  function setRole(role) {
    roleInput.value = role;
    roleTabs.forEach((btn) => {
      const isMatch = btn.getAttribute("data-role") === role;
      btn.classList.toggle("active", isMatch);
      btn.setAttribute("aria-pressed", String(isMatch));
    });
    if (role === "teacher") {
      identifierInput.placeholder = "teacher@graminsms.edu";
    } else {
      identifierInput.placeholder = "kavita.verma or kavita.verma@demo.graminsms.edu";
    }
  }

  roleTabs.forEach((btn) => {
    btn.addEventListener("click", () => {
      clearAlert();
      setRole(btn.getAttribute("data-role"));
    });
  });

  // Show / Hide Password toggle
  togglePasswordBtn.addEventListener("click", () => {
    const isHidden = passwordInput.type === "password";
    passwordInput.type = isHidden ? "text" : "password";
    togglePasswordBtn.textContent = isHidden ? "Hide" : "Show";
    togglePasswordBtn.setAttribute("aria-label", isHidden ? "Hide password" : "Show password");
  });

  // Forgot Password toggle & verification prompt swap
  forgotToggleBtn.addEventListener("click", () => {
    forgotPanel.classList.toggle("hidden");
    clearAlert();
  });

  forgotRoleSelect.addEventListener("change", () => {
    if (forgotRoleSelect.value === "teacher") {
      forgotVerifyLabel.textContent = "School Name (for verification)";
      forgotVerifyInput.placeholder = "Rampur Public High School";
    } else {
      forgotVerifyLabel.textContent = "Registered Phone Number or Last 4 Digits";
      forgotVerifyInput.placeholder = "e.g., +919876500005 or 0005";
    }
  });

  forgotForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();
    const btn = document.getElementById("forgot-submit-btn");
    btn.disabled = true;
    btn.textContent = "Updating Password...";
    try {
      const res = await apiRequest("/api/auth/forgot-password", {
        method: "POST",
        body: JSON.stringify({
          identifier: document.getElementById("forgot-identifier").value.trim(),
          role: forgotRoleSelect.value,
          verification_value: forgotVerifyInput.value.trim(),
          new_password: document.getElementById("forgot-new-password").value,
        }),
      });
      showAlert(res.message, "success");
      forgotForm.reset();
      forgotPanel.classList.add("hidden");
    } catch (err) {
      showAlert(err.message, "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Reset Password";
    }
  });

  // Standard Login Form Submission
  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearAlert();

    const identifier = identifierInput.value.trim();
    const password = passwordInput.value;
    const role = roleInput.value;

    if (!identifier || !password) {
      showAlert("Please enter your Email / Username and Password.", "error");
      return;
    }

    loginSubmitBtn.disabled = true;
    loginSubmitBtn.textContent = "Signing in...";
    try {
      const res = await apiRequest("/api/auth/login", {
        method: "POST",
        body: JSON.stringify({ identifier, password, role }),
      });
      window.location.href = (res.redirect_to || "teacher.html").replace(/^\//, "");
    } catch (err) {
      showAlert(err.message, "error");
      loginSubmitBtn.disabled = false;
      loginSubmitBtn.textContent = "Login to Dashboard";
    }
  });

  // Demo Login Helpers
  async function runDemoLogin(role, btnEl) {
    clearAlert();
    const original = btnEl.textContent;
    btnEl.disabled = true;
    btnEl.textContent = "Signing in...";
    try {
      const res = await apiRequest("/api/auth/demo-login", {
        method: "POST",
        body: JSON.stringify({ role }),
      });
      window.location.href = (res.redirect_to || "teacher.html").replace(/^\//, "");
    } catch (err) {
      showAlert(err.message, "error");
      btnEl.disabled = false;
      btnEl.textContent = original;
    }
  }

  demoTeacherBtn.addEventListener("click", () => runDemoLogin("teacher", demoTeacherBtn));
  demoStudentBtn.addEventListener("click", () => runDemoLogin("student", demoStudentBtn));

  signOutCurrentBtn.addEventListener("click", logoutAndRedirect);

  // Load live aggregate overview stats & check existing session
  try {
    const [overview, session] = await Promise.all([
      apiRequest("/api/dashboard/overview"),
      getCurrentSession(),
    ]);
    document.getElementById("home-total-students").textContent = overview.total_students;
    document.getElementById("home-total-quizzes").textContent = overview.total_quizzes;
    document.getElementById("home-total-messages").textContent = overview.total_messages_sent;
    document.getElementById("home-total-responses").textContent = overview.total_responses_received;

    if (session && session.user) {
      const u = session.user;
      const targetHref = u.role === "teacher" ? "teacher.html" : "student.html";
      const roleLabel = u.role === "teacher" ? "Teacher" : "Student";
      activeSessionBanner.classList.remove("hidden");
      activeSessionText.textContent = `Signed in as ${u.name} (${roleLabel})`;
      continueDashboardLink.href = targetHref;
      headerLoginCta.textContent = `${roleLabel} Dashboard`;
      headerLoginCta.href = targetHref;
      setRole(u.role);
    }
  } catch (err) {
    console.error("Home load check:", err);
  }
});
