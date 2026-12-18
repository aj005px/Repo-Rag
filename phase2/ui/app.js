"use strict";

// Phase 2 UI. No frameworks, no build step, and no network calls except to the
// local Phase 2 server that served this page. The only operation that causes
// the *server* to use the internet is the optional GitHub import (git clone).

const API = {
  chat: "/api/phase2/chat",
  reset: "/api/phase2/reset",
  health: "/api/phase2/health",
  repositories: "/api/phase2/repositories",
  repositoryImport: "/api/phase2/repositories/import",
  imports: "/api/phase2/imports",
};

const state = {
  sessionId: newSessionId(),
  busy: false,
  importing: false,
};

const log = document.getElementById("chat-log");
const form = document.getElementById("composer");
const input = document.getElementById("input");
const sendBtn = document.getElementById("send-btn");
const whyBtn = document.getElementById("why-btn");
const resetBtn = document.getElementById("reset-btn");
const statusEl = document.getElementById("status");
const factCountEl = document.getElementById("fact-count");
const ruleCountEl = document.getElementById("rule-count");
const repoCountEl = document.getElementById("repo-count");
const importedCountEl = document.getElementById("imported-count");
const engineHintEl = document.getElementById("engine-hint");
const lastMetaEl = document.getElementById("last-meta");
const lastSourcesEl = document.getElementById("last-sources");

const importStatusEl = document.getElementById("import-status");
const importProgressWrap = document.getElementById("import-progress-wrap");
const importProgressEl = document.getElementById("import-progress");
const importedReposEl = document.getElementById("imported-repos");
const refreshReposBtn = document.getElementById("refresh-repos");
const urlForm = document.getElementById("import-url-form");
const folderForm = document.getElementById("import-folder-form");
const zipForm = document.getElementById("import-zip-form");

function newSessionId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return "s-" + Math.random().toString(36).slice(2) + Date.now().toString(36);
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function scrollToBottom() {
  log.scrollTop = log.scrollHeight;
}

function addUserMessage(text) {
  const msg = el("article", "msg user");
  const body = el("div", "msg-body");
  const p = el("p", null, text);
  body.appendChild(p);
  msg.appendChild(body);
  log.appendChild(msg);
  scrollToBottom();
}

function addBotMessage(payload) {
  const msg = el("article", "msg bot");
  const body = el("div", "msg-body");

  if (payload.intent) {
    const badge = el(
      "span",
      "badge " + (payload.status || "answered"),
      formatStatus(payload.status)
    );
    body.appendChild(badge);
  }

  const text = payload.answer || "(no answer)";
  // Split on blank lines so multi-line answers keep readable spacing.
  text.split(/\n{2,}/).forEach((chunk) => {
    const p = el("p");
    chunk.split("\n").forEach((line, i) => {
      if (i > 0) p.appendChild(document.createElement("br"));
      p.appendChild(document.createTextNode(line));
    });
    body.appendChild(p);
  });

  if (payload.follow_up) {
    const follow = el("p", "hint", "↳ " + payload.follow_up);
    body.appendChild(follow);
  }

  msg.appendChild(body);
  log.appendChild(msg);
  scrollToBottom();
  updateLastAnswer(payload);
}

function addSystemMessage(text) {
  const msg = el("article", "msg system");
  const body = el("div", "msg-body");
  body.appendChild(el("p", null, text));
  msg.appendChild(body);
  log.appendChild(msg);
  scrollToBottom();
}

function formatStatus(status) {
  const map = {
    answered: "answered",
    follow_up: "follow-up",
    missing: "missing info",
    unsupported: "unsupported",
    rule_pending: "needs inference engine",
    explained: "explanation",
    reset: "reset",
  };
  return map[status] || status || "answer";
}

function updateLastAnswer(payload) {
  lastMetaEl.innerHTML = "";
  lastSourcesEl.innerHTML = "";

  const rows = [
    ["Status", formatStatus(payload.status)],
    ["Intent", payload.intent || "—"],
    ["Confidence", formatConfidence(payload.intent_confidence)],
    ["Method", payload.intent_method || "—"],
    ["Facts used", String((payload.facts_used || []).length)],
    ["Time", (payload.duration_ms || 0).toFixed(2) + " ms"],
  ];

  rows.forEach(([label, value]) => {
    const row = el("div", "row");
    row.appendChild(el("span", null, label));
    row.appendChild(el("span", null, value));
    lastMetaEl.appendChild(row);
  });

  if (payload.facts_used && payload.facts_used.length) {
    const seen = new Set();
    payload.facts_used.forEach((fact) => {
      if (!fact.source || seen.has(fact.source)) return;
      seen.add(fact.source);
      lastSourcesEl.appendChild(el("code", null, fact.source));
    });
  }
}

function formatConfidence(value) {
  if (typeof value !== "number") return "—";
  return Math.round(value * 100) + "%";
}

async function sendMessage(text) {
  const message = (text || "").trim();
  if (!message || state.busy) return;

  state.busy = true;
  sendBtn.disabled = true;
  addUserMessage(message);

  try {
    const response = await fetch(API.chat, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message, session_id: state.sessionId }),
    });
    if (!response.ok) {
      throw new Error("HTTP " + response.status);
    }
    const payload = await response.json();
    addBotMessage(payload);
  } catch (error) {
    addBotMessage({
      status: "unsupported",
      intent: "error",
      answer:
        "I could not reach the local Phase 2 server. Make sure it is running:\n\n" +
        "python -m phase2",
    });
  } finally {
    state.busy = false;
    sendBtn.disabled = false;
    input.focus();
  }
}

async function askWhy() {
  await sendMessage("why");
}

async function resetChat() {
  state.sessionId = newSessionId();
  log.innerHTML = "";
  lastMetaEl.innerHTML = '<p class="hint">No answer yet.</p>';
  lastSourcesEl.innerHTML = "";
  try {
    await fetch(API.reset, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session_id: state.sessionId }),
    });
  } catch (error) {
    // The local server may be down; the UI still resets fine.
  }
  addBotMessage({
    status: "reset",
    intent: "reset",
    answer: "Conversation reset. Ask a new question.",
  });
}

function autoGrow() {
  input.style.height = "auto";
  input.style.height = Math.min(input.scrollHeight, 160) + "px";
}

// ---------------------------------------------------------------------------
// Repository import
// ---------------------------------------------------------------------------
function setImportStatus(message, kind, percent) {
  importStatusEl.textContent = message;
  importStatusEl.className = "import-status" + (kind ? " " + kind : "");
  if (typeof percent === "number") {
    importProgressWrap.hidden = false;
    importProgressEl.style.width = Math.max(0, Math.min(100, percent)) + "%";
    if (percent >= 100 || percent <= 0) {
      window.setTimeout(() => {
        if (percent >= 100) importProgressWrap.hidden = true;
      }, 900);
    }
  }
}

function setImportBusy(busy) {
  state.importing = busy;
  [urlForm, folderForm, zipForm].forEach((formEl) => {
    if (!formEl) return;
    formEl.querySelectorAll("button, input").forEach((node) => {
      node.disabled = busy;
    });
  });
  if (refreshReposBtn) refreshReposBtn.disabled = busy;
}

function importErrorMessage(payload, fallback) {
  if (payload && payload.error) return payload.error;
  return fallback || "Import failed.";
}

async function startImport(sourceType, source) {
  if (state.importing) return;
  const cleanSource = (source || "").trim();
  if (!cleanSource) {
    setImportStatus("Please enter a GitHub URL or a local path first.", "bad", 0);
    return;
  }

  setImportBusy(true);
  setImportStatus("Starting import…", "info", 2);
  try {
    const response = await fetch(API.repositoryImport, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ source_type: sourceType, source: cleanSource }),
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(importErrorMessage(payload, "HTTP " + response.status));
    }
    await pollImport(payload.job.job_id);
  } catch (error) {
    setImportStatus(error.message || "Import failed.", "bad", 0);
    setImportBusy(false);
  }
}

async function pollImport(jobId) {
  try {
    const response = await fetch(API.imports + "/" + encodeURIComponent(jobId));
    const job = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(importErrorMessage(job, "Import status unavailable."));
    }

    const percent = typeof job.progress === "number" ? job.progress : 0;
    const kind = job.status === "failed" ? "bad" : job.status === "succeeded" ? "ok" : "info";
    setImportStatus(job.message || job.stage || "Working…", kind, percent);

    if (job.status === "succeeded") {
      setImportBusy(false);
      await loadRepositories();
      const repo = job.repository || {};
      addSystemMessage(
        "Imported " +
          (repo.full_name || job.repo_id) +
          " (" +
          (repo.file_count || 0) +
          " indexed files). Try: show the structure of " +
          (repo.full_name || job.repo_id)
      );
      return;
    }
    if (job.status === "failed") {
      setImportStatus(job.error || "Import failed.", "bad", percent);
      setImportBusy(false);
      return;
    }
    window.setTimeout(() => pollImport(jobId), 600);
  } catch (error) {
    setImportStatus(error.message || "Lost contact with the import job.", "bad", 0);
    setImportBusy(false);
  }
}

async function loadRepositories() {
  try {
    const response = await fetch(API.repositories);
    if (!response.ok) throw new Error("HTTP " + response.status);
    const payload = await response.json();
    renderRepositories(payload.repositories || []);
    if (importedCountEl) importedCountEl.textContent = String(payload.count || 0);
  } catch (error) {
    if (importedReposEl) {
      importedReposEl.innerHTML = "";
      importedReposEl.appendChild(
        el("p", "hint", "Could not load imported repositories. Is the server running?")
      );
    }
  }
}

function renderRepositories(repositories) {
  if (!importedReposEl) return;
  importedReposEl.innerHTML = "";
  if (!repositories.length) {
    importedReposEl.appendChild(el("p", "hint", "None imported yet."));
    return;
  }

  repositories.forEach((record) => {
    const item = el("div", "repo-item");
    item.appendChild(el("div", "repo-title", record.full_name));
    item.appendChild(
      el(
        "div",
        "repo-meta",
        record.source_type +
          " · " +
          record.file_count +
          " files · " +
          record.chunk_count +
          " chunks"
      )
    );
    item.appendChild(el("code", "repo-id", record.repo_id));

    const remove = el("button", "link danger", "Remove");
    remove.type = "button";
    remove.addEventListener("click", () => {
      deleteRepository(record.repo_id, record.full_name);
    });
    item.appendChild(remove);
    importedReposEl.appendChild(item);
  });
}

async function deleteRepository(repoId, fullName) {
  if (state.importing) return;
  if (!window.confirm("Remove " + fullName + " from the local index?")) return;
  try {
    const response = await fetch(
      API.repositories + "?repo_id=" + encodeURIComponent(repoId),
      { method: "DELETE" }
    );
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(importErrorMessage(payload, "Could not remove repository."));
    }
    addSystemMessage("Removed " + fullName + " from the local index.");
    await loadRepositories();
  } catch (error) {
    addSystemMessage(error.message || "Could not remove repository.");
  }
}

async function loadHealth() {
  try {
    const response = await fetch(API.health);
    const data = await response.json();
    const knowledge = data.knowledge || {};
    const engine = data.engine || {};
    const imports = data.imports || {};

    factCountEl.textContent = knowledge.facts ?? "—";
    ruleCountEl.textContent = knowledge.rules ?? "—";
    repoCountEl.textContent = (knowledge.repositories || []).length;
    if (importedCountEl) importedCountEl.textContent = imports.count ?? "—";

    if (engine.ready) {
      statusEl.textContent = "Engine ready";
      statusEl.className = "status ok";
      engineHintEl.textContent =
        "Inference engine is connected. Proofs are available.";
    } else {
      statusEl.textContent = "Engine pending";
      statusEl.className = "status warn";
      const stubs = Object.entries(engine.functions || {})
        .filter(([, value]) => value === "stub")
        .map(([name]) => name);
      engineHintEl.textContent =
        "Student task pending: " +
        (stubs.length ? stubs.join(", ") : "inference functions") +
        ". Direct facts still work; rule proofs do not.";
    }
  } catch (error) {
    statusEl.textContent = "Server offline";
    statusEl.className = "status bad";
    engineHintEl.textContent = "Start the server with: python -m phase2";
  }
}

// ---------------------------------------------------------------------------
// Event wiring
// ---------------------------------------------------------------------------
form.addEventListener("submit", (event) => {
  event.preventDefault();
  const text = input.value;
  input.value = "";
  autoGrow();
  sendMessage(text);
});

input.addEventListener("input", autoGrow);
input.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    form.requestSubmit();
  }
});

whyBtn.addEventListener("click", askWhy);
resetBtn.addEventListener("click", resetChat);

urlForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const field = document.getElementById("github-url");
  startImport("url", field.value);
});

folderForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const field = document.getElementById("folder-path");
  startImport("folder", field.value);
});

zipForm.addEventListener("submit", (event) => {
  event.preventDefault();
  const field = document.getElementById("zip-path");
  startImport("zip", field.value);
});

if (refreshReposBtn) refreshReposBtn.addEventListener("click", loadRepositories);

document.addEventListener("click", (event) => {
  const target = event.target.closest(".chip[data-fill]");
  if (!target) return;
  const text = target.getAttribute("data-fill");
  input.value = text;
  autoGrow();
  sendMessage(text);
  input.value = "";
  autoGrow();
});

// Keep the keyboard focus in the composer.
input.focus();
loadHealth();
loadRepositories();
