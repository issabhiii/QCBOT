/** QA Agent web UI — talks to the FastAPI backend on the same origin. */

const $ = (sel) => document.querySelector(sel);

let activeTab = "url";
let pollTimer = null;

function initTabs() {
  document.querySelectorAll(".tab").forEach((btn) => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      document.querySelectorAll(".tab").forEach((b) => b.classList.toggle("active", b === btn));
      document.querySelectorAll(".tab-panel").forEach((p) => {
        p.classList.toggle("active", p.id === `panel-${activeTab}`);
      });
    });
  });
}

async function loadHealth() {
  try {
    const res = await fetch("/health");
    const data = await res.json();
    const browser = $("#pillBrowser");
    const git = $("#pillGit");
    browser.textContent = data.playwright_available ? "Playwright ready" : "HTTP fallback";
    browser.classList.add(data.playwright_available ? "ok" : "no");
    git.textContent = data.git_available ? "Git ready" : "Git unavailable";
    git.classList.add(data.git_available ? "ok" : "no");
  } catch {
    $("#pillBrowser").textContent = "API offline";
    $("#pillGit").textContent = "API offline";
  }
}

async function loadRecentRuns() {
  const list = $("#runsList");
  try {
    const res = await fetch("/reports?limit=12");
    const data = await res.json();
    const runs = data.reports || [];
    if (!runs.length) {
      list.innerHTML = '<p class="muted">No runs yet. Start your first test.</p>';
      return;
    }
    list.innerHTML = runs
      .map((r) => {
        const s = r.summary || {};
        const total = s.total_findings ?? "—";
        const crit = s.critical ?? 0;
        return `
          <div class="run-item" data-id="${r.report_id}">
            <div class="top">
              <span class="mode">${r.mode}</span>
              <span class="status-badge ${r.status}">${r.status}</span>
            </div>
            <div class="target">${escapeHtml(r.target)}</div>
            <div class="counts">${total} issues · ${crit} critical</div>
          </div>`;
      })
      .join("");

    list.querySelectorAll(".run-item").forEach((el) => {
      el.addEventListener("click", () => openReport(el.dataset.id));
    });
  } catch (e) {
    list.innerHTML = `<p class="muted">Could not load runs: ${escapeHtml(e.message)}</p>`;
  }
}

function escapeHtml(str) {
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function setLoading(on, text = "Running QA test…") {
  $("#runBtn").disabled = on;
  $("#spinner").classList.toggle("hidden", !on);
  $("#progress").classList.toggle("hidden", !on);
  $("#progressText").textContent = text;
  if (on) {
    $("#result").classList.add("hidden");
    $("#errorBox").classList.add("hidden");
  }
}

function showError(msg) {
  const box = $("#errorBox");
  box.textContent = msg;
  box.classList.remove("hidden");
  $("#result").classList.add("hidden");
}

function renderResult(data) {
  $("#result").classList.remove("hidden");
  $("#errorBox").classList.add("hidden");

  const badge = $("#resultStatus");
  badge.textContent = data.status;
  badge.className = "status-badge " + data.status;

  $("#resultTarget").textContent = data.target;

  const summary = data.summary || {};
  const sev = summary.severity_breakdown || {};
  $("#metrics").innerHTML = `
    <div class="metric"><div class="num">${summary.total_findings ?? 0}</div><div class="lbl">Issues</div></div>
    <div class="metric crit"><div class="num">${sev.CRITICAL ?? summary.critical ?? 0}</div><div class="lbl">Critical</div></div>
    <div class="metric high"><div class="num">${sev.HIGH ?? summary.high ?? 0}</div><div class="lbl">High</div></div>
    <div class="metric"><div class="num">${summary.pages_tested ?? 0}</div><div class="lbl">Pages</div></div>
  `;

  const id = data.report_id;
  $("#openHtml").href = `/report/${id}/html`;
  $("#openJson").href = `/report/${id}`;
  $("#copyId").onclick = () => {
    navigator.clipboard.writeText(id);
    $("#copyId").textContent = "Copied!";
    setTimeout(() => { $("#copyId").textContent = "Copy Report ID"; }, 1500);
  };
}

function openReport(id) {
  window.open(`/report/${id}/html`, "_blank");
}

async function pollReport(id) {
  const maxAttempts = 120;
  for (let i = 0; i < maxAttempts; i++) {
    const res = await fetch(`/report/${id}`);
    if (!res.ok) throw new Error("Report not found");
    const data = await res.json();
    $("#progressText").textContent = `Status: ${data.status}…`;
    if (data.status === "completed" || data.status === "failed") {
      return {
        report_id: id,
        status: data.status,
        mode: data.mode,
        target: data.target,
        summary: data.summary,
        html_url: `/report/${id}/html`,
        json_url: `/report/${id}`,
      };
    }
    await sleep(2000);
  }
  throw new Error("Test timed out. Check Recent Runs later.");
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function runTest() {
  const isGithub = activeTab === "github";
  const url = isGithub ? $("#repoInput").value.trim() : $("#urlInput").value.trim();

  if (!url) {
    showError(isGithub ? "Enter a GitHub repository URL." : "Enter a website URL.");
    return;
  }

  setLoading(true, isGithub ? "Cloning repo & running analysis…" : "Crawling site & running tests…");

  try {
    const endpoint = isGithub ? "/test-github" : "/test-url";
    const body = isGithub ? { repo_url: url } : { url };
    // GitHub runs can take a while — use background mode and poll.
    const bg = isGithub ? "?background=true" : "";
    const res = await fetch(endpoint + bg, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      throw new Error(err.detail?.[0]?.msg || err.detail || `Request failed (${res.status})`);
    }

    let data = await res.json();

    if (isGithub && (data.status === "pending" || data.status === "running")) {
      setLoading(true, "Analysis in progress…");
      data = await pollReport(data.report_id);
    } else if (!data.summary) {
      const full = await fetch(`/report/${data.report_id}`).then((r) => r.json());
      data.summary = full.summary;
      data.status = full.status;
    }

    renderResult(data);
    loadRecentRuns();
  } catch (e) {
    showError(e.message || String(e));
  } finally {
    setLoading(false);
  }
}

document.addEventListener("DOMContentLoaded", () => {
  initTabs();
  loadHealth();
  loadRecentRuns();
  $("#runBtn").addEventListener("click", runTest);
  $("#refreshRuns").addEventListener("click", loadRecentRuns);

  $("#urlInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && activeTab === "url") runTest();
  });
  $("#repoInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && activeTab === "github") runTest();
  });
});
