/*
 * main.js
 * Shared frontend utilities:
 * - Cookie-authenticated HTTP fetch wrapper with CSRF header (X-Requested-With)
 * - Session identity check (/api/auth/me) & Logout (/api/auth/logout)
 * - Explicit Red / Yellow / Green + Icon status rendering
 * - Mobile navigation toggle
 */

async function apiRequest(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    "X-Requested-With": "XMLHttpRequest",
    ...(options.headers || {}),
  };

  const response = await fetch(path, {
    ...options,
    credentials: "same-origin",
    headers,
  });

  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }

  if (!response.ok) {
    const message = data.error || `Request failed with status ${response.status}`;
    const err = new Error(message);
    err.status = response.status;
    throw err;
  }

  return data;
}

async function apiUpload(path, formData) {
  const response = await fetch(path, {
    method: "POST",
    credentials: "same-origin",
    headers: {
      "X-Requested-With": "XMLHttpRequest",
    },
    body: formData,
  });

  let data = {};
  try {
    data = await response.json();
  } catch {
    data = {};
  }

  if (!response.ok) {
    throw new Error(data.error || `Upload failed with status ${response.status}`);
  }
  return data;
}

async function apiDownload(path, fallbackFilename) {
  const response = await fetch(path, {
    method: "GET",
    credentials: "same-origin",
    headers: {
      "X-Requested-With": "XMLHttpRequest",
    },
  });
  if (!response.ok) {
    let errMsg = `Download failed (${response.status})`;
    try {
      const errData = await response.json();
      if (errData.error) errMsg = errData.error;
    } catch {
      // ignore non-json body
    }
    throw new Error(errMsg);
  }

  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fallbackFilename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function getCurrentSession() {
  try {
    const res = await apiRequest("/api/auth/me");
    return res && res.authenticated ? res : null;
  } catch {
    return null;
  }
}

async function logoutAndRedirect() {
  try {
    await apiRequest("/api/auth/logout", { method: "POST", body: JSON.stringify({}) });
  } catch {
    // ignore logout error and still return to login screen
  }
  window.location.href = "/index.html";
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}

function formatDateTime(isoStr) {
  if (!isoStr) return "—";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderStatusHtml(status) {
  const s = String(status || "");
  if (
    s === "Delivered" ||
    s === "Completed" ||
    s === "Sent" ||
    s === "Published" ||
    s === "Active" ||
    s === "Received"
  ) {
    return `<span class="status-text status-ok">✓ ${escapeHtml(s)}</span>`;
  }
  if (
    s === "Delayed" ||
    s === "Delayed / Failed" ||
    s === "Retried" ||
    s === "In Progress" ||
    s === "Pending" ||
    s === "Draft" ||
    s.startsWith("Preview Only")
  ) {
    return `<span class="status-text status-warn">↻ ${escapeHtml(s)}</span>`;
  }
  if (s === "Failed" || s === "Retry Failed" || s === "Late" || s === "No Response") {
    return `<span class="status-text status-err">! ${escapeHtml(s)}</span>`;
  }
  return `<span class="status-text status-muted">• ${escapeHtml(s || "Available")}</span>`;
}

document.addEventListener("DOMContentLoaded", () => {
  const toggleBtn = document.getElementById("mobile-menu-toggle");
  const navLinks = document.getElementById("primary-nav");
  if (toggleBtn && navLinks) {
    toggleBtn.addEventListener("click", () => {
      const isOpen = navLinks.classList.toggle("open");
      toggleBtn.setAttribute("aria-expanded", String(isOpen));
    });
  }
});
