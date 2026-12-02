const state = {
  mode: "run",
  activeJobId: null,
  pollTimer: null,
  mcpTools: [],
  settingsData: null,
  clearedSecrets: new Set(),
};

const VIEW_META = {
  workbench: ["Workbench", "Run multi-agent workflows (run, fix, feature, review, test) with HITL & guardrails"],
  compiler: ["Prompt Compiler", "Zero-token pre-flight policy check, filename typo detection & RAG context scoping"],
  rag: ["Codebase RAG", "Incremental codebase indexing and hybrid vector + lexical search"],
  mcp: ["MCP Server", "Inspect and test all 18 MCP tools and JSON-RPC 2.0 server configuration"],
  telemetry: ["Telemetry & Traces", "Token consumption, cache hit rates, regression-gate savings & execution traces"],
  settings: ["Settings (.env)", "Configure LLM keys, execution policies, and enterprise integration tokens"],
};

async function api(url, opts = {}) {
  const res = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(opts.headers || {}) },
    ...opts,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new Error(data.error || `HTTP ${res.status}`);
  }
  return data;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function switchView(view) {
  document.querySelectorAll(".nav-item").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${view}`));
  const [title, sub] = VIEW_META[view] || [view, ""];
  document.getElementById("view-title").textContent = title;
  document.getElementById("view-subtitle").textContent = sub;

  if (view === "mcp") loadMcpInfo();
  if (view === "telemetry") loadTelemetry();
  if (view === "settings") loadSettings();
}

document.querySelectorAll(".nav-item").forEach((btn) => {
  btn.addEventListener("click", () => switchView(btn.dataset.view));
});

// ---- Health & Sidebar ----
async function refreshHealth() {
  try {
    const h = await api("/api/health");
    document.getElementById("sidebar-provider").textContent = h.provider;
    document.getElementById("sidebar-model").textContent = h.model;
    document.getElementById("health-pill").textContent = "Connected";
    document.getElementById("health-pill").className = "pill pill-ok";
    if (!document.getElementById("wb-target-dir").value) {
      document.getElementById("wb-target-dir").value = h.target_project;
      document.getElementById("comp-target-dir").value = h.target_project;
      document.getElementById("rag-target-dir").value = h.target_project;
      document.getElementById("mcp-target-dir").value = h.target_project;
    }
  } catch (e) {
    document.getElementById("health-pill").textContent = "Offline";
    document.getElementById("health-pill").className = "pill pill-err";
  }
}

// ---- Workbench ----
document.querySelectorAll("#workflow-modes .mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("#workflow-modes .mode-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    state.mode = tab.dataset.mode;

    const extraField = document.getElementById("wb-extra-field");
    const extraLabel = document.getElementById("wb-extra-label");
    const extraInput = document.getElementById("wb-extra-input");
    const taskLabel = document.getElementById("wb-task-label");

    if (state.mode === "review") {
      extraField.style.display = "flex";
      extraLabel.textContent = "Specific File (--file, optional)";
      extraInput.placeholder = "e.g. calculator.py";
      taskLabel.textContent = "Review Instructions (optional)";
    } else if (state.mode === "test") {
      extraField.style.display = "flex";
      extraLabel.textContent = "Focus Module (--focus, optional)";
      extraInput.placeholder = "e.g. calculator.py";
      taskLabel.textContent = "Additional Test Focus (optional)";
    } else {
      extraField.style.display = "none";
      taskLabel.textContent =
        state.mode === "fix"
          ? "Bug Report / Issue (--issue)"
          : state.mode === "feature"
          ? "Feature Specification (--spec)"
          : "Task Specification (--task)";
    }
  });
});

document.getElementById("wb-analyze-btn").addEventListener("click", async () => {
  const dir = document.getElementById("wb-target-dir").value.trim() || ".";
  const box = document.getElementById("wb-project-info");
  try {
    const info = await api(`/api/project/analyze?target_dir=${encodeURIComponent(dir)}`);
    box.style.display = "block";
    if (!info.exists) {
      box.innerHTML = `<span class="pill pill-err">Directory not found</span> ${escapeHtml(dir)}`;
      return;
    }
    box.innerHTML = `<strong>Stack:</strong> ${escapeHtml(info.primary_language)} &nbsp;|&nbsp; <strong>Files:</strong> ${info.file_count} &nbsp;|&nbsp; <strong>Test Runner:</strong> <code>${escapeHtml(info.test_runner_command)}</code>`;
  } catch (e) {
    box.style.display = "block";
    box.textContent = `Error: ${e.message}`;
  }
});

function renderCompileHtml(res) {
  const badge = res.passed
    ? `<span class="pill pill-ok">PASSED (${res.quality_score}/100)</span>`
    : `<span class="pill pill-err">BLOCKED (0 Tokens)</span>`;
  const warns = (res.warnings || []).map((w) => `<li>${escapeHtml(w)}</li>`).join("");
  return `
    <div class="card-header">
      <h3>Pre-Flight Prompt Compiler</h3>
      <div>${badge} <span class="badge">${escapeHtml(res.detected_intent.toUpperCase())}</span> <span class="badge">~${res.tokens_saved_estimate} tokens saved</span></div>
    </div>
    ${res.blocked_reason ? `<div class="info-strip mt-12"><strong>Blocked:</strong> ${escapeHtml(res.blocked_reason)}<br/><strong>Fix:</strong> ${escapeHtml(res.remediation_hint || "")}</div>` : ""}
    ${warns ? `<ul class="mt-12 small">${warns}</ul>` : ""}
    <pre class="code-box mt-12">${escapeHtml(res.compiled_prompt)}</pre>
    ${res.preloaded_context ? `<pre class="code-box mt-12">${escapeHtml(res.preloaded_context)}</pre>` : ""}
  `;
}

document.getElementById("wb-precheck-btn").addEventListener("click", async () => {
  const task = document.getElementById("wb-task").value.trim();
  const target_dir = document.getElementById("wb-target-dir").value.trim() || ".";
  const out = document.getElementById("wb-precheck-out");
  if (!task) return alert("Enter a task specification first.");
  try {
    const res = await api("/api/compile", { method: "POST", body: JSON.stringify({ task, target_dir }) });
    out.style.display = "block";
    out.innerHTML = renderCompileHtml(res);
  } catch (e) {
    out.style.display = "block";
    out.textContent = `Error: ${e.message}`;
  }
});

document.getElementById("wb-run-btn").addEventListener("click", async () => {
  const task = document.getElementById("wb-task").value.trim();
  const target_dir = document.getElementById("wb-target-dir").value.trim() || ".";
  const extra = document.getElementById("wb-extra-input").value.trim();
  const provider = document.getElementById("wb-provider").value;
  const model = document.getElementById("wb-model").value.trim();
  const hitl_enabled = document.getElementById("wb-hitl").checked;

  if (["run", "fix", "feature"].includes(state.mode) && !task) {
    return alert("Please enter a task/issue/feature description.");
  }

  const runBtn = document.getElementById("wb-run-btn");
  runBtn.disabled = true;
  document.getElementById("wb-result-card").style.display = "block";
  document.getElementById("wb-result-status").className = "pill pill-warn";
  document.getElementById("wb-result-status").textContent = "Running...";
  document.getElementById("wb-result-metrics").innerHTML = "";
  document.getElementById("wb-result-summary").textContent = "Executing multi-agent workflow...";

  try {
    const job = await api("/api/workflows/run", {
      method: "POST",
      body: JSON.stringify({
        mode: state.mode,
        task,
        target_dir,
        file: state.mode === "review" ? extra : "",
        focus: state.mode === "test" ? extra : "",
        provider,
        model,
        hitl_enabled,
      }),
    });
    state.activeJobId = job.job_id;
    pollJob(job.job_id);
  } catch (e) {
    runBtn.disabled = false;
    document.getElementById("wb-result-status").className = "pill pill-err";
    document.getElementById("wb-result-status").textContent = "Failed";
    document.getElementById("wb-result-summary").textContent = e.message;
  }
});

function pollJob(jobId) {
  if (state.pollTimer) clearInterval(state.pollTimer);
  state.pollTimer = setInterval(async () => {
    try {
      const job = await api(`/api/jobs/${jobId}`);
      const hitlCard = document.getElementById("hitl-card");
      if (job.pending_hitl) {
        hitlCard.style.display = "block";
        hitlCard.dataset.reqId = job.pending_hitl.request_id;
        document.getElementById("hitl-action").textContent = job.pending_hitl.action_name;
        document.getElementById("hitl-risk").textContent = `Risk: ${job.pending_hitl.risk_level.toUpperCase()}`;
        document.getElementById("hitl-details").textContent = job.pending_hitl.details || "";
      } else {
        hitlCard.style.display = "none";
      }

      const statusEl = document.getElementById("wb-result-status");
      if (job.status === "running" || job.status === "waiting_hitl") {
        statusEl.className = "pill pill-warn";
        statusEl.textContent = job.status === "waiting_hitl" ? "Waiting HITL Approval" : "Running...";
        return;
      }

      clearInterval(state.pollTimer);
      state.pollTimer = null;
      document.getElementById("wb-run-btn").disabled = false;
      hitlCard.style.display = "none";

      const res = job.result || {};
      const st = res.status || job.status;
      statusEl.textContent = st.toUpperCase();
      statusEl.className = st === "success" ? "pill pill-ok" : st === "blocked" || st === "rejected" ? "pill pill-warn" : "pill pill-err";

      const m = res.metrics || {};
      document.getElementById("wb-result-metrics").innerHTML = `
        <div class="metric-box"><div class="metric-label">Tokens Used</div><div class="metric-val">${m.tokens_used ?? 0}</div></div>
        <div class="metric-box"><div class="metric-label">Tokens Saved</div><div class="metric-val">${m.total_tokens_saved ?? 0}</div></div>
        <div class="metric-box"><div class="metric-label">Prompt Score</div><div class="metric-val">${m.prompt_quality_score ?? "—"}/100</div></div>
        <div class="metric-box"><div class="metric-label">Trace ID</div><div class="metric-val mono" style="font-size:14px">${escapeHtml(res.trace_id || "—")}</div></div>
      `;
      document.getElementById("wb-result-summary").textContent = res.summary || job.error || "Done.";
    } catch (e) {
      clearInterval(state.pollTimer);
      document.getElementById("wb-run-btn").disabled = false;
    }
  }, 900);
}

async function sendHitl(action) {
  const reqId = document.getElementById("hitl-card").dataset.reqId;
  const feedback = document.getElementById("hitl-feedback").value.trim();
  if (!reqId) return;
  await api(`/api/hitl/${reqId}/respond`, {
    method: "POST",
    body: JSON.stringify({ action, feedback }),
  });
  document.getElementById("hitl-feedback").value = "";
  document.getElementById("hitl-card").style.display = "none";
}

document.getElementById("hitl-approve-btn").addEventListener("click", () => sendHitl("approve"));
document.getElementById("hitl-feedback-btn").addEventListener("click", () => sendHitl("feedback"));
document.getElementById("hitl-reject-btn").addEventListener("click", () => sendHitl("reject"));

// ---- Prompt Compiler View ----
document.getElementById("comp-run-btn").addEventListener("click", async () => {
  const task = document.getElementById("comp-task").value.trim();
  const target_dir = document.getElementById("comp-target-dir").value.trim() || ".";
  const out = document.getElementById("comp-output");
  if (!task) return alert("Enter a prompt to compile.");
  try {
    const res = await api("/api/compile", { method: "POST", body: JSON.stringify({ task, target_dir }) });
    out.style.display = "block";
    out.innerHTML = renderCompileHtml(res);
  } catch (e) {
    out.style.display = "block";
    out.textContent = `Error: ${e.message}`;
  }
});

// ---- RAG View ----
document.getElementById("rag-index-btn").addEventListener("click", async () => {
  const target_dir = document.getElementById("rag-target-dir").value.trim() || ".";
  const rebuild = document.getElementById("rag-rebuild").checked;
  const box = document.getElementById("rag-index-status");
  box.style.display = "block";
  box.textContent = "Indexing codebase...";
  try {
    const res = await api("/api/rag/index", { method: "POST", body: JSON.stringify({ target_dir, rebuild }) });
    box.innerHTML = `<strong>Indexed ${res.chunks_indexed} chunks</strong> in <code>${escapeHtml(res.target_dir)}</code> (${escapeHtml(res.analysis.primary_language)})`;
  } catch (e) {
    box.textContent = `Error: ${e.message}`;
  }
});

document.getElementById("rag-search-btn").addEventListener("click", async () => {
  const query = document.getElementById("rag-query").value.trim();
  const target_dir = document.getElementById("rag-target-dir").value.trim() || ".";
  const top_k = Number(document.getElementById("rag-topk").value || 5);
  const out = document.getElementById("rag-results");
  if (!query) return alert("Enter a search query.");
  try {
    const res = await api("/api/rag/search", { method: "POST", body: JSON.stringify({ query, target_dir, top_k }) });
    if (!res.matches.length) {
      out.innerHTML = `<div class="card muted">No matching code snippets found.</div>`;
      return;
    }
    out.innerHTML = res.matches
      .map(
        (m) => `
      <div class="card mt-12">
        <div class="card-header">
          <div><strong class="mono">${escapeHtml(m.file_path)}:${m.start_line}-${m.end_line}</strong> ${m.symbol_name ? `<span class="badge">${escapeHtml(m.symbol_name)}</span>` : ""}</div>
          <span class="pill pill-ok">Score: ${m.relevance_score}</span>
        </div>
        <pre class="code-box mt-12">${escapeHtml(m.content)}</pre>
      </div>`
      )
      .join("");
  } catch (e) {
    out.innerHTML = `<div class="card">Error: ${escapeHtml(e.message)}</div>`;
  }
});

// ---- MCP Server View ----
const MCP_EXAMPLES = {
  read_file: { file_path: "calculator.py", start_line: 1, end_line: 30 },
  list_directory: { directory_path: "." },
  search_code: { query: "calculate_discount", top_k: 4 },
  analyze_project: {},
  run_project_tests: { test_target: "tests/test_calculator.py" },
  run_shell: { command: "git status -s" },
  jira_get_issue: { issue_key: "PROJ-123" },
  jira_add_comment: { issue_key: "PROJ-123", comment: "Fix verified with regression tests." },
  jira_update_status: { issue_key: "PROJ-123", status_name: "In Review" },
  slack_send_message: { text: "Deployment verified and tests passing." },
  gmail_send: { to_email: "team@example.com", subject: "Build Status", body: "All tests passed." },
  github_workflow: { current_branch: "fix/issue-12", target_branch: "main", commit_message: "Fix bug", create_pr: true },
  gitlab_workflow: { current_branch: "fix/issue-12", target_branch: "main", commit_message: "Fix bug", create_mr: true },
};

state.mcpInfo = null;
state.mcpSnippet = "ide";
state.mcpCategory = "all";

function sampleArgsForTool(tool) {
  const props = (tool.inputSchema && tool.inputSchema.properties) || {};
  const req = new Set((tool.inputSchema && tool.inputSchema.required) || []);
  const sample = {};
  for (const [k, v] of Object.entries(props)) {
    if (req.has(k)) {
      sample[k] = v.type === "integer" ? 1 : v.type === "boolean" ? false : v.type === "array" ? [] : "";
    }
  }
  return sample;
}

function renderMcpSnippet() {
  const info = state.mcpInfo;
  if (!info) return;
  const box = document.getElementById("mcp-snippet-box");
  if (state.mcpSnippet === "ide") {
    box.textContent = JSON.stringify(info.stdio_config_example, null, 2);
  } else if (state.mcpSnippet === "vscode") {
    box.textContent = JSON.stringify(info.vscode_config_example, null, 2);
  } else {
    const rpcUrl = `${window.location.origin}/api/mcp/rpc`;
    box.textContent = `# PowerShell / curl HTTP JSON-RPC 2.0\ncurl -X POST "${rpcUrl}" \\\n  -H "Content-Type: application/json" \\\n  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}'`;
  }
}

function integrationWarningForTool(toolName) {
  const st = (state.mcpInfo && state.mcpInfo.integrations_status) || {};
  if (toolName.startsWith("github_") && !st.github) return "GitHub token not set in .env (GITHUB_TOKEN).";
  if (toolName.startsWith("gitlab_") && !st.gitlab) return "GitLab token not set in .env (GITLAB_TOKEN).";
  if (toolName.startsWith("jira_") && !st.jira) return "Jira settings not complete in .env (JIRA_URL, JIRA_EMAIL, JIRA_API_TOKEN).";
  if (toolName.startsWith("gmail_") && !st.gmail) return "Gmail credentials not set in .env (GMAIL_USER, GMAIL_APP_PASSWORD).";
  if (toolName.startsWith("slack_") && !st.slack) return "Slack bot token not set in .env (SLACK_BOT_TOKEN).";
  return "";
}

function buildMcpDynamicForm(tool, seedValues = null) {
  const container = document.getElementById("mcp-dynamic-form");
  const props = (tool.inputSchema && tool.inputSchema.properties) || {};
  const req = new Set((tool.inputSchema && tool.inputSchema.required) || []);
  const keys = Object.keys(props);

  if (!keys.length) {
    container.innerHTML = `<div class="muted small">This tool takes no parameters. Click <strong>Run Tool</strong> directly.</div>`;
    document.getElementById("mcp-args-json").value = "{}";
    return;
  }

  const values = seedValues || sampleArgsForTool(tool);
  container.innerHTML = keys
    .map((k) => {
      const schema = props[k] || {};
      const isReq = req.has(k);
      const val = values[k] !== undefined ? values[k] : schema.default !== undefined ? schema.default : "";
      const star = isReq ? `<span class="req-star">*</span>` : "";
      const desc = schema.description ? `<span class="muted small">${escapeHtml(schema.description)}</span>` : "";
      if (schema.type === "boolean") {
        return `
          <div class="field">
            <label class="checkbox-label">
              <input type="checkbox" data-mcp-arg="${escapeHtml(k)}" data-arg-type="boolean" ${val ? "checked" : ""} />
              <span class="mono">${escapeHtml(k)}${star}</span>
            </label>
            ${desc}
          </div>`;
      }
      if (schema.type === "integer" || schema.type === "number") {
        return `
          <div class="field">
            <label class="mono">${escapeHtml(k)}${star}</label>
            <input type="number" data-mcp-arg="${escapeHtml(k)}" data-arg-type="number" value="${escapeHtml(val)}" placeholder="Optional number" />
            ${desc}
          </div>`;
      }
      if (schema.type === "array") {
        const strVal = Array.isArray(val) ? val.join(", ") : val;
        return `
          <div class="field">
            <label class="mono">${escapeHtml(k)}${star}</label>
            <input type="text" data-mcp-arg="${escapeHtml(k)}" data-arg-type="array" value="${escapeHtml(strVal)}" placeholder="Comma-separated values" />
            ${desc}
          </div>`;
      }
      return `
        <div class="field">
          <label class="mono">${escapeHtml(k)}${star}</label>
          <input type="text" data-mcp-arg="${escapeHtml(k)}" data-arg-type="string" value="${escapeHtml(val)}" placeholder="${isReq ? "Required" : "Optional"}" />
          ${desc}
        </div>`;
    })
    .join("");

  const syncFormToJson = () => {
    const out = {};
    container.querySelectorAll("[data-mcp-arg]").forEach((el) => {
      const key = el.dataset.mcpArg;
      const t = el.dataset.argType;
      if (t === "boolean") {
        out[key] = el.checked;
      } else if (t === "number") {
        if (el.value.trim() !== "") out[key] = Number(el.value);
      } else if (t === "array") {
        const items = el.value.split(",").map((x) => x.trim()).filter(Boolean);
        if (items.length) out[key] = items;
      } else {
        if (el.value !== "" || req.has(key)) out[key] = el.value;
      }
    });
    document.getElementById("mcp-args-json").value = JSON.stringify(out, null, 2);
  };

  container.querySelectorAll("[data-mcp-arg]").forEach((el) => {
    el.addEventListener("input", syncFormToJson);
    el.addEventListener("change", syncFormToJson);
  });
  syncFormToJson();
}

function renderMcpToolsList(filterText = "") {
  const f = filterText.trim().toLowerCase();
  const list = state.mcpTools.filter((t) => {
    const catOk = state.mcpCategory === "all" || t.category === state.mcpCategory;
    const textOk = !f || t.name.toLowerCase().includes(f) || t.description.toLowerCase().includes(f);
    return catOk && textOk;
  });
  document.getElementById("mcp-tools-list").innerHTML = list.length
    ? list
        .map((t) => {
          const reqCount = ((t.inputSchema && t.inputSchema.required) || []).length;
          return `
        <div class="tool-card" data-tool="${escapeHtml(t.name)}">
          <div class="card-header">
            <strong class="mono">${escapeHtml(t.name)}</strong>
            <span class="badge">${escapeHtml(t.risk_level)}</span>
          </div>
          <p class="muted small mt-8">${escapeHtml(t.description)}</p>
          <div class="muted small mt-8">Category: <strong>${escapeHtml(t.category)}</strong> &middot; Required params: ${reqCount}</div>
        </div>`;
        })
        .join("")
    : `<p class="muted">No tools match this filter.</p>`;

  document.querySelectorAll(".tool-card").forEach((card) => {
    card.addEventListener("click", () => {
      const sel = document.getElementById("mcp-tool-select");
      sel.value = card.dataset.tool;
      sel.dispatchEvent(new Event("change"));
      document.getElementById("mcp-form-runner").scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
  });
}

async function loadMcpInfo() {
  const info = await api("/api/mcp/info");
  state.mcpInfo = info;
  state.mcpTools = info.tools || [];
  document.getElementById("sidebar-tools").textContent = info.tool_count;
  document.getElementById("mcp-proto-badge").textContent = `Protocol ${info.server.protocolVersion} · ${info.tool_count} tools`;
  document.getElementById("mcp-start-cli").textContent = info.start_commands?.cli || "agentic-ai mcp-serve";
  document.getElementById("mcp-start-py").textContent = info.start_commands?.python_module || "python -m agentic_framework.mcp.server";
  renderMcpSnippet();

  const sel = document.getElementById("mcp-tool-select");
  const prev = sel.value;
  sel.innerHTML = state.mcpTools.map((t) => `<option value="${escapeHtml(t.name)}">${escapeHtml(t.name)}</option>`).join("");
  if (prev && state.mcpTools.some((t) => t.name === prev)) sel.value = prev;

  sel.onchange = () => {
    const t = state.mcpTools.find((x) => x.name === sel.value);
    if (!t) return;
    const warn = integrationWarningForTool(t.name);
    const riskPill = t.risk_level === "high" ? "pill-err" : t.risk_level === "medium" ? "pill-warn" : "pill-ok";
    document.getElementById("mcp-tool-meta").innerHTML = `
      <div class="card-header">
        <span>${escapeHtml(t.description)}</span>
        <span class="pill ${riskPill}">Risk: ${escapeHtml(t.risk_level.toUpperCase())}</span>
      </div>
      ${warn ? `<div class="mt-8 small"><strong>Setup note:</strong> ${escapeHtml(warn)} <button type="button" class="link-btn" onclick="switchView('settings')">Configure in Settings (.env)</button></div>` : ""}
    `;
    document.getElementById("mcp-auto-approve").checked = t.risk_level !== "low";
    buildMcpDynamicForm(t);
  };
  sel.dispatchEvent(new Event("change"));
  renderMcpToolsList(document.getElementById("mcp-filter").value);
  setRpcPreset("tools/list");
}

function setRpcPreset(method) {
  const toolName = document.getElementById("mcp-tool-select").value || "analyze_project";
  let payload;
  if (method === "initialize") {
    payload = { jsonrpc: "2.0", id: 1, method: "initialize", params: {} };
  } else if (method === "tools/list") {
    payload = { jsonrpc: "2.0", id: 2, method: "tools/list", params: {} };
  } else if (method === "ping") {
    payload = { jsonrpc: "2.0", id: 3, method: "ping", params: {} };
  } else {
    let args = {};
    try { args = JSON.parse(document.getElementById("mcp-args-json").value || "{}"); } catch {}
    payload = { jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: toolName, arguments: args } };
  }
  document.getElementById("mcp-rpc-payload").value = JSON.stringify(payload, null, 2);
}

document.getElementById("mcp-go-settings-btn").addEventListener("click", () => switchView("settings"));

document.querySelectorAll("#mcp-snippet-tabs .mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("#mcp-snippet-tabs .mode-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    state.mcpSnippet = tab.dataset.snippet;
    renderMcpSnippet();
  });
});

document.querySelectorAll("#mcp-runner-modes .mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("#mcp-runner-modes .mode-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    const isForm = tab.dataset.runner === "form";
    document.getElementById("mcp-form-runner").style.display = isForm ? "block" : "none";
    document.getElementById("mcp-rpc-runner").style.display = isForm ? "none" : "block";
  });
});

document.querySelectorAll("#mcp-category-tabs .mode-tab").forEach((tab) => {
  tab.addEventListener("click", () => {
    document.querySelectorAll("#mcp-category-tabs .mode-tab").forEach((t) => t.classList.remove("active"));
    tab.classList.add("active");
    state.mcpCategory = tab.dataset.cat;
    renderMcpToolsList(document.getElementById("mcp-filter").value);
  });
});

document.querySelectorAll(".copy-btn").forEach((btn) => {
  btn.addEventListener("click", async () => {
    const target = document.getElementById(btn.dataset.copyTarget);
    if (!target) return;
    await navigator.clipboard.writeText(target.textContent);
    const prev = btn.textContent;
    btn.textContent = "Copied!";
    setTimeout(() => (btn.textContent = prev), 1400);
  });
});

document.querySelectorAll(".rpc-preset").forEach((btn) => {
  btn.addEventListener("click", () => setRpcPreset(btn.dataset.method));
});

document.getElementById("mcp-example-btn").addEventListener("click", () => {
  const sel = document.getElementById("mcp-tool-select");
  const t = state.mcpTools.find((x) => x.name === sel.value);
  if (!t) return;
  const ex = MCP_EXAMPLES[t.name] || sampleArgsForTool(t);
  buildMcpDynamicForm(t, ex);
});

document.getElementById("mcp-filter").addEventListener("input", (e) => renderMcpToolsList(e.target.value));
document.getElementById("mcp-refresh-btn").addEventListener("click", loadMcpInfo);
document.getElementById("mcp-copy-config-btn").addEventListener("click", async () => {
  await navigator.clipboard.writeText(document.getElementById("mcp-snippet-box").textContent);
  document.getElementById("mcp-copy-config-btn").textContent = "Copied!";
  setTimeout(() => (document.getElementById("mcp-copy-config-btn").textContent = "Copy Snippet"), 1500);
});

document.getElementById("mcp-call-btn").addEventListener("click", async () => {
  const name = document.getElementById("mcp-tool-select").value;
  const target_dir = document.getElementById("mcp-target-dir").value.trim() || ".";
  const auto_approve = document.getElementById("mcp-auto-approve").checked;
  const out = document.getElementById("mcp-call-output");
  let args;
  try {
    args = JSON.parse(document.getElementById("mcp-args-json").value || "{}");
  } catch (e) {
    return alert("Arguments must be valid JSON.");
  }
  out.style.display = "block";
  out.textContent = "Calling MCP tool...";
  try {
    const resp = await api("/api/mcp/call", {
      method: "POST",
      body: JSON.stringify({ name, arguments: args, target_dir, auto_approve }),
    });
    if (resp.error) {
      out.textContent = JSON.stringify(resp.error, null, 2);
    } else {
      const txt = resp.result?.content?.[0]?.text ?? JSON.stringify(resp.result, null, 2);
      out.textContent = `${resp.result?.isError ? "[isError=true]\n" : ""}${txt}`;
    }
  } catch (e) {
    out.textContent = `Error: ${e.message}`;
  }
});

document.getElementById("mcp-rpc-send-btn").addEventListener("click", async () => {
  const out = document.getElementById("mcp-call-output");
  const autoApprove = document.getElementById("mcp-rpc-auto-approve").checked;
  let payload;
  try {
    payload = JSON.parse(document.getElementById("mcp-rpc-payload").value || "{}");
  } catch (e) {
    return alert("JSON-RPC payload must be valid JSON.");
  }
  if (autoApprove) payload._web_auto_approve = true;
  out.style.display = "block";
  out.textContent = "Sending JSON-RPC request...";
  try {
    const resp = await api("/api/mcp/rpc", { method: "POST", body: JSON.stringify(payload) });
    out.textContent = JSON.stringify(resp, null, 2);
  } catch (e) {
    out.textContent = `Error: ${e.message}`;
  }
});

// ---- Telemetry View ----
async function loadTelemetry() {
  const data = await api("/api/stats");
  const t = data.traces;
  const c = data.cache;
  document.getElementById("tel-metrics").innerHTML = `
    <div class="metric-box"><div class="metric-label">Total Runs</div><div class="metric-val">${t.total_runs}</div></div>
    <div class="metric-box"><div class="metric-label">Succeeded</div><div class="metric-val">${t.succeeded}</div></div>
    <div class="metric-box"><div class="metric-label">Blocked Prompts</div><div class="metric-val">${t.blocked_bad_prompts}</div></div>
    <div class="metric-box"><div class="metric-label">Avg Prompt Score</div><div class="metric-val">${t.avg_prompt_quality_score}/100</div></div>
    <div class="metric-box"><div class="metric-label">Tokens Used</div><div class="metric-val">${t.total_tokens_used.toLocaleString()}</div></div>
    <div class="metric-box"><div class="metric-label">Tokens Saved</div><div class="metric-val">${t.total_tokens_saved.toLocaleString()} (${t.token_reduction_pct}%)</div></div>
    <div class="metric-box"><div class="metric-label">Cache Hit Rate</div><div class="metric-val">${c.hit_rate_pct ?? 0}% (${c.hits ?? 0} hits)</div></div>
    <div class="metric-box"><div class="metric-label">Est. Cost / Saved</div><div class="metric-val" style="font-size:15px">$${t.total_cost_usd.toFixed(5)} / $${t.estimated_cost_saved_usd.toFixed(5)}</div></div>
  `;

  const tr = await api("/api/traces?limit=15");
  const list = tr.traces || [];
  document.getElementById("tel-traces").innerHTML = list.length
    ? list
        .map(
          (item) => `
      <div class="trace-item">
        <div class="card-header">
          <div><strong class="mono">${escapeHtml(item.trace_id)}</strong> &nbsp; ${escapeHtml(item.task_description)}</div>
          <span class="pill ${item.status === "success" ? "pill-ok" : "pill-warn"}">${escapeHtml(item.status)}</span>
        </div>
        <div class="muted small mt-4">Tokens: ${item.total_tokens} | Saved: ${(item.tokens_saved_by_cache || 0) + (item.tokens_saved_by_gates || 0)} | Duration: ${item.duration_ms} ms | Spans: ${item.total_spans}</div>
      </div>`
        )
        .join("")
    : `<p class="muted">No execution traces recorded yet.</p>`;
}

document.getElementById("tel-refresh-btn").addEventListener("click", loadTelemetry);
document.getElementById("tel-clear-cache-btn").addEventListener("click", async () => {
  await api("/api/cache/clear", { method: "POST", body: "{}" });
  loadTelemetry();
});

// ---- Settings (.env) View ----
const GROUP_TITLES = {
  llm: "LLM Provider & Model",
  execution: "Execution, Guardrails & HITL",
  github: "GitHub Integration",
  gitlab: "GitLab Integration",
  jira: "Jira Integration",
  gmail: "Gmail SMTP Integration",
  slack: "Slack Integration",
};

async function loadSettings() {
  const data = await api("/api/settings");
  state.settingsData = data;
  state.clearedSecrets.clear();
  document.getElementById("settings-file-path").textContent = `Target file: ${data.env_file}`;

  const pills = Object.entries(data.integrations_status || {})
    .map(([name, ok]) => `<span class="pill ${ok ? "pill-ok" : ""}">${name.toUpperCase()}: ${ok ? "Configured" : "Not Set"}</span>`)
    .join("");
  document.getElementById("settings-status-pills").innerHTML = pills;

  const grouped = {};
  for (const f of data.fields) {
    grouped[f.group] = grouped[f.group] || [];
    grouped[f.group].push(f);
  }

  document.getElementById("settings-groups").innerHTML = Object.entries(grouped)
    .map(([grp, fields]) => {
      const inputs = fields
        .map((f) => {
          if (f.type === "bool") {
            const checked = f.value === "True" || f.value === "true";
            return `
              <div class="field mt-12">
                <label class="checkbox-label">
                  <input type="checkbox" data-setting-key="${f.key}" data-setting-type="bool" ${checked ? "checked" : ""} />
                  <span>${escapeHtml(f.label)} <span class="muted mono small">(${f.key})</span></span>
                </label>
              </div>`;
          }
          if (f.type === "select") {
            const opts = (f.options || [])
              .map((o) => `<option value="${escapeHtml(o)}" ${f.value === o ? "selected" : ""}>${escapeHtml(o)}</option>`)
              .join("");
            return `
              <div class="field mt-12">
                <label>${escapeHtml(f.label)} <span class="muted mono small">(${f.key})</span></label>
                <select data-setting-key="${f.key}" data-setting-type="select">${opts}</select>
              </div>`;
          }
          if (f.type === "secret") {
            const ph = f.has_value ? `Configured (${f.value}) — leave blank to keep` : "Not set";
            return `
              <div class="field mt-12">
                <label>${escapeHtml(f.label)} <span class="muted mono small">(${f.key})</span></label>
                <div class="secret-row">
                  <input type="password" data-setting-key="${f.key}" data-setting-type="secret" placeholder="${escapeHtml(ph)}" autocomplete="off" />
                  ${f.has_value ? `<button type="button" class="btn btn-secondary btn-clear-secret" data-clear-key="${f.key}">Clear</button>` : ""}
                </div>
              </div>`;
          }
          return `
            <div class="field mt-12">
              <label>${escapeHtml(f.label)} <span class="muted mono small">(${f.key})</span></label>
              <input type="text" data-setting-key="${f.key}" data-setting-type="${f.type}" value="${escapeHtml(f.value)}" />
            </div>`;
        })
        .join("");

      return `<div class="card"><h3>${escapeHtml(GROUP_TITLES[grp] || grp)}</h3>${inputs}</div>`;
    })
    .join("");

  document.querySelectorAll(".btn-clear-secret").forEach((btn) => {
    btn.addEventListener("click", () => {
      const k = btn.dataset.clearKey;
      state.clearedSecrets.add(k);
      const inp = document.querySelector(`[data-setting-key="${k}"]`);
      if (inp) {
        inp.value = "";
        inp.placeholder = "Will be cleared on Save";
      }
      btn.disabled = true;
    });
  });
}

document.getElementById("settings-save-btn").addEventListener("click", async () => {
  const updates = {};
  document.querySelectorAll("[data-setting-key]").forEach((el) => {
    const key = el.dataset.settingKey;
    const type = el.dataset.settingType;
    if (type === "bool") {
      updates[key] = el.checked ? "true" : "false";
    } else if (type === "secret") {
      if (el.value.trim()) updates[key] = el.value.trim();
    } else {
      updates[key] = el.value;
    }
  });

  const banner = document.getElementById("settings-banner");
  try {
    await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({ updates, clear_keys: Array.from(state.clearedSecrets) }),
    });
    banner.style.display = "block";
    banner.innerHTML = `<span class="pill pill-ok">Saved</span> Updated <code>.env</code> and hot-reloaded runtime configuration.`;
    await loadSettings();
    await refreshHealth();
  } catch (e) {
    banner.style.display = "block";
    banner.innerHTML = `<span class="pill pill-err">Error</span> ${escapeHtml(e.message)}`;
  }
});

// Init
refreshHealth();
loadMcpInfo();
