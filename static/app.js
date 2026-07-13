const $ = (id) => document.getElementById(id);

const state = {
  config: null,
  advisors: [],
  reports: [],
  pollingTimer: null,
  currentJobId: null,
  pathBrowser: { target: null, mode: "file" },
};

async function requestJson(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json();
  if (!response.ok || data.success === false) {
    throw new Error(data.error || `请求失败：${response.status}`);
  }
  return data;
}

function setStatus(message, type = "") {
  const el = $("status");
  el.textContent = message;
  el.className = `status ${type}`.trim();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function listHtml(items) {
  return (items || []).map((item) => `<li>${escapeHtml(item)}</li>`).join("");
}

async function loadConfig() {
  state.config = await requestJson("/api/config");
  $("apiKey").value = state.config.api?.api_key || "";
  $("baseUrl").value = state.config.api?.base_url || "";
  $("model").value = state.config.api?.model || "";
  $("temperature").value = state.config.api?.temperature ?? 0.4;
  $("reportsDir").value = state.config.output?.reports_dir || "";
  await loadAdvisors();
}

async function loadAdvisors() {
  const data = await requestJson("/api/advisors");
  state.advisors = data.candidates || [];
  renderAdvisorCandidates();
}

function selectedAdvisorIds() {
  return Array.from(document.querySelectorAll(".advisor-checkbox:checked")).map((input) => input.value);
}

function renderAdvisorCandidates() {
  const selected = new Set(state.config?.advisors?.selected || []);
  const count = selected.size || state.advisors.filter((a) => a.selected).length;
  $("advisorCount").textContent = `${count} / ${state.advisors.length} 已选`;
  $("advisorCandidates").innerHTML = state.advisors.map((advisor) => {
    const checked = selected.has(advisor.id) || (!selected.size && advisor.selected);
    return `
      <label class="advisor-option">
        <input class="advisor-checkbox" type="checkbox" value="${escapeHtml(advisor.id)}" ${checked ? "checked" : ""}>
        <span>
          <strong>${escapeHtml(advisor.name)}</strong>
          <small>${escapeHtml(advisor.description || advisor.id)}</small>
        </span>
      </label>
    `;
  }).join("");
  document.querySelectorAll(".advisor-checkbox").forEach((input) => {
    input.addEventListener("change", () => {
      const selectedCount = selectedAdvisorIds().length;
      $("advisorCount").textContent = `${selectedCount} / ${state.advisors.length} 已选`;
    });
  });
}

async function openPathBrowser(target, mode) {
  state.pathBrowser = { target, mode };
  $("pathBrowserTitle").textContent = mode === "directory" ? "选择输出文件夹" : "选择文件";
  $("chooseCurrentDir").classList.toggle("hidden", mode !== "directory");
  $("pathBrowser").classList.remove("hidden");
  await browsePath($(target).value || "~", mode);
}

async function browsePath(path, mode = state.pathBrowser.mode) {
  const data = await requestJson(`/api/browse-paths?mode=${encodeURIComponent(mode)}&path=${encodeURIComponent(path)}`);
  $("pathBrowserCurrent").textContent = data.path;
  $("pathBrowserEntries").innerHTML = (data.entries || []).map((entry) => `
    <button class="path-entry" type="button" data-path="${escapeHtml(entry.path)}" data-type="${escapeHtml(entry.type)}">
      ${entry.type === "directory" ? "[目录]" : "[文件]"} ${escapeHtml(entry.name)}
    </button>
  `).join("") || `<p class="hint">当前目录没有可选项。</p>`;
  document.querySelectorAll(".path-entry").forEach((button) => {
    button.addEventListener("click", () => {
      const entryPath = button.dataset.path;
      if (button.dataset.type === "directory") {
        browsePath(entryPath, mode).catch((e) => setStatus(e.message, "error"));
      } else {
        $(state.pathBrowser.target).value = entryPath;
        $("pathBrowser").classList.add("hidden");
      }
    });
  });
}

function chooseCurrentDirectory() {
  if (state.pathBrowser.mode !== "directory") {
    return;
  }
  $(state.pathBrowser.target).value = $("pathBrowserCurrent").textContent;
  $("pathBrowser").classList.add("hidden");
}

function readConfigForm() {
  return {
    api: {
      api_key: $("apiKey").value.trim(),
      base_url: $("baseUrl").value.trim(),
      model: $("model").value.trim(),
      temperature: Number($("temperature").value || 0.4),
    },
    persona: state.config?.persona || { persona_path: "" },
    output: {
      reports_dir: $("reportsDir").value.trim(),
    },
    advisors: {
      selected: selectedAdvisorIds(),
    },
    ui: state.config?.ui || { port: 5300, auto_open_browser: true },
  };
}

async function saveConfig() {
  const selectedCount = selectedAdvisorIds().length;
  if (selectedCount < 2 || selectedCount > 8) {
    throw new Error("请勾选 2-8 位军师");
  }
  await requestJson("/api/config", {
    method: "PUT",
    body: JSON.stringify(readConfigForm()),
  });
  await loadConfig();
  setStatus("配置已保存", "ok");
}

async function testLlm() {
  setStatus("正在测试连接...", "running");
  await requestJson("/api/test-llm", { method: "POST", body: "{}" });
  setStatus("模型连接成功", "ok");
}

async function runMeeting() {
  const idea = $("idea").value.trim();
  if (!idea) {
    setStatus("请输入一个想法", "error");
    return;
  }

  $("runMeeting").disabled = true;
  $("cancelMeeting").disabled = true;
  $("cancelMeeting").classList.remove("hidden");
  state.currentJobId = null;
  $("result").classList.add("hidden");
  $("saveOptionsPanel").classList.add("hidden");
  showProgress("会议任务已提交，正在启动", 0, 1, "");
  setStatus("会议进行中", "running");
  try {
    const created = await requestJson("/api/meetings", {
      method: "POST",
      body: JSON.stringify({ idea }),
    });
    state.currentJobId = created.job_id;
    $("cancelMeeting").disabled = false;
    pollMeeting(created.job_id);
  } catch (error) {
    $("runMeeting").disabled = false;
    $("cancelMeeting").classList.add("hidden");
    hideProgress();
    setStatus(error.message, "error");
  }
}

async function generateAdvisor() {
  const personName = $("advisorPersonName").value.trim();
  if (!personName) {
    setAdvisorGenerationStatus("请输入军师人名", "error");
    return;
  }
  $("generateAdvisor").disabled = true;
  setAdvisorGenerationStatus("已提交，正在调用女娲蒸馏...", "running");
  try {
    const created = await requestJson("/api/advisors/generate", {
      method: "POST",
      body: JSON.stringify({ person_name: personName }),
    });
    pollAdvisorGeneration(created.job_id);
  } catch (error) {
    $("generateAdvisor").disabled = false;
    setAdvisorGenerationStatus(error.message, "error");
  }
}

function pollAdvisorGeneration(jobId) {
  const timer = setInterval(async () => {
    try {
      const job = await requestJson(`/api/advisors/generate/${jobId}`);
      setAdvisorGenerationStatus(job.message || "正在生成军师 skill...", job.status === "failed" ? "error" : "running");
      if (job.status === "completed") {
        clearInterval(timer);
        $("generateAdvisor").disabled = false;
        $("advisorPersonName").value = "";
        await loadAdvisors();
        setAdvisorGenerationStatus("军师 skill 已生成，候选人卡片已刷新", "ok");
      }
      if (job.status === "failed") {
        clearInterval(timer);
        $("generateAdvisor").disabled = false;
        setAdvisorGenerationStatus(job.output || job.message || "生成失败", "error");
      }
    } catch (error) {
      clearInterval(timer);
      $("generateAdvisor").disabled = false;
      setAdvisorGenerationStatus(error.message, "error");
    }
  }, 3000);
}

function setAdvisorGenerationStatus(message, type = "") {
  const el = $("advisorGenerationStatus");
  el.textContent = message;
  el.className = `hint wide ${type}`.trim();
}

async function cancelMeeting() {
  if (!state.currentJobId) {
    return;
  }
  $("cancelMeeting").disabled = true;
  setStatus("正在停止会议...", "running");
  try {
    await requestJson(`/api/meetings/${state.currentJobId}/cancel`, {
      method: "POST",
      body: "{}",
    });
    showProgress("已发送停止请求，等待当前步骤结束", null, null, $("latestOutput").value);
  } catch (error) {
    setStatus(error.message, "error");
    $("cancelMeeting").disabled = false;
  }
}

function finishMeeting(statusMessage, statusType) {
  clearInterval(state.pollingTimer);
  $("runMeeting").disabled = false;
  $("cancelMeeting").classList.add("hidden");
  $("cancelMeeting").disabled = false;
  setStatus(statusMessage, statusType);
}

function pollMeeting(jobId) {
  clearInterval(state.pollingTimer);
  state.pollingTimer = setInterval(async () => {
    try {
      const job = await requestJson(`/api/meetings/${jobId}`);
      showProgress(job.message || "会议进行中", job.current, job.total, job.latest_output);
      if (job.status === "completed") {
        renderResult(job.result);
        showSaveOptions();
        await loadReports();
        finishMeeting("会议完成，SWOT 已默认保存", "ok");
      }
      if (job.status === "failed") {
        finishMeeting(job.error || "会议失败", "error");
      }
      if (job.status === "cancelled") {
        finishMeeting("会议已停止", "ok");
      }
    } catch (error) {
      finishMeeting(error.message, "error");
    }
  }, 1200);
}

function showProgress(message, current, total, latestOutput = "") {
  $("progressPanel").classList.remove("hidden");
  $("progressMessage").textContent = message;
  $("latestOutput").value = latestOutput || "";
  const hasNumbers = Number.isFinite(current) && Number.isFinite(total) && total > 0;
  $("progressCount").textContent = hasNumbers ? `${current} / ${total}` : "";
  $("progressBar").style.width = hasNumbers ? `${Math.min(100, Math.round((current / total) * 100))}%` : "12%";
}

function hideProgress() {
  $("progressPanel").classList.add("hidden");
}

function renderResult(result) {
  $("result").classList.remove("hidden");
  $("disclaimer").textContent = result.disclaimer || "";
  $("ideaSummary").textContent = result.idea_summary || "";

  $("firstRound").innerHTML = (result.first_round || []).map((item) => {
    const silent = item.status === "未发言";
    const body = silent
      ? `未发言（${escapeHtml(item.reason || "原因未知")}）`
      : escapeHtml(item.opinion);
    return `
    <article class="card${silent ? " silent" : ""}">
      <h3>${escapeHtml(item.advisor)}</h3>
      <p class="preline">${body}</p>
    </article>
  `;
  }).join("");

  $("consensus").innerHTML = listHtml(result.consensus);
  $("disagreements").innerHTML = (result.disagreements || []).map((item) => `
    <article class="disagreement">
      <h3>${escapeHtml(item.topic)}</h3>
      <p><strong>涉及军师：</strong>${escapeHtml((item.advisors || []).join("、"))}</p>
      <p><strong>重要性：</strong>${escapeHtml(item.why_it_matters || "")}</p>
      <ul>${(item.positions || []).map((p) => `<li><strong>${escapeHtml(p.advisor)}：</strong>${escapeHtml(p.position)}</li>`).join("")}</ul>
    </article>
  `).join("");

  $("debate").innerHTML = (result.debate || []).map((topic) => `
    <details class="debate-topic" open>
      <summary>${escapeHtml(topic.topic)}</summary>
      ${(topic.rounds || []).map((round) => `
        <div class="round">
          <h4>第 ${escapeHtml(round.round)} 轮</h4>
          ${(round.turns || []).map((turn) => {
            const silent = turn.status === "未发言";
            const body = silent
              ? `未发言（${escapeHtml(turn.reason || "原因未知")}）`
              : escapeHtml(turn.response);
            return `
            <article class="turn${silent ? " silent" : ""}">
              <strong>${escapeHtml(turn.advisor)}</strong>
              <p class="preline">${body}</p>
            </article>
          `;
          }).join("")}
        </div>
      `).join("")}
    </details>
  `).join("");

  $("minutes").textContent = result.minutes || "";
  renderSwot(result.swot || {}, "swot");
  $("actions").innerHTML = listHtml(result.actions);
}

function showSaveOptions() {
  $("saveOptionsPanel").classList.remove("hidden");
  $("saveMinutes").checked = false;
  $("saveFullRecord").checked = false;
  $("saveStatus").textContent = "SWOT 已默认保存";
  $("saveStatus").className = "status ok";
}

async function saveMeetingSelection() {
  if (!state.currentJobId) {
    return;
  }
  const saveMinutes = $("saveMinutes").checked;
  const saveFullRecord = $("saveFullRecord").checked;
  if (!saveMinutes && !saveFullRecord) {
    $("saveStatus").textContent = "SWOT 已默认保存，无需额外保存";
    $("saveStatus").className = "status ok";
    return;
  }
  $("saveMeetingSelection").disabled = true;
  $("saveStatus").textContent = "正在保存...";
  $("saveStatus").className = "status running";
  try {
    await requestJson(`/api/meetings/${state.currentJobId}/save`, {
      method: "POST",
      body: JSON.stringify({
        save_minutes: saveMinutes,
        save_full_record: saveFullRecord,
      }),
    });
    $("saveStatus").textContent = "保存成功";
    $("saveStatus").className = "status ok";
    await loadReports();
  } catch (error) {
    $("saveStatus").textContent = error.message;
    $("saveStatus").className = "status error";
  } finally {
    $("saveMeetingSelection").disabled = false;
  }
}

function renderSwot(swot, targetId) {
  const labels = [
    ["strengths", "优势 Strengths"],
    ["weaknesses", "劣势 Weaknesses"],
    ["opportunities", "机会 Opportunities"],
    ["threats", "威胁 Threats"],
  ];
  $(targetId).innerHTML = labels.map(([key, label]) => `
    <article class="swot-card ${key}">
      <h3>${label}</h3>
      <ul>${listHtml(swot[key] || [])}</ul>
    </article>
  `).join("");
}

async function loadReports() {
  const data = await requestJson("/api/reports");
  state.reports = data.reports || [];
  renderReports(state.reports);
}

function rawMeetingRecordHtml(text) {
  return `<pre class="meeting-record-raw">${escapeHtml(text)}</pre>`;
}

function meetingRecordHtml(report) {
  if (report.formatted_record) {
    return `<div class="meeting-record llm-formatted-record">${report.formatted_record}</div>`;
  }
  return rawMeetingRecordHtml(report.full_record || "");
}

function reportContentHtml(report) {
  const swotLabels = [
    ["strengths", "优势 Strengths"],
    ["weaknesses", "劣势 Weaknesses"],
    ["opportunities", "机会 Opportunities"],
    ["threats", "威胁 Threats"],
  ];
  const minutesHtml = report.save_minutes
    ? `<section class="export-section"><h3>会议纪要</h3><p class="preline">${escapeHtml(report.minutes)}</p></section>`
    : `<p class="hint">本报告仅默认保存了 SWOT。可在会议完成页选择保存会议纪要或会议记录。</p>`;
  const fullRecordHtml = report.save_full_record
    ? `<details class="full-record"><summary>会议记录</summary>${meetingRecordHtml(report)}</details>`
    : "";
  return `
    <article class="export-report-body">
      <header class="export-cover">
        <p class="eyebrow">Strategic Decision Council</p>
        <h2>${escapeHtml(report.idea_summary || report.idea)}</h2>
        <p class="export-meta">生成时间：${escapeHtml(report.created_at)}</p>
      </header>
      <section class="export-section">
        <h3>原始议题</h3>
        <p class="preline">${escapeHtml(report.idea)}</p>
      </section>
      <section class="export-section">
        <h3>参会军师</h3>
        <div class="advisor-tags">${(report.advisors || []).map((advisor) => `<span>${escapeHtml(advisor)}</span>`).join("")}</div>
      </section>
      ${minutesHtml}
      ${fullRecordHtml}
      <section class="export-section">
        <h3>SWOT 分析</h3>
        <div class="swot mini-swot">
          ${swotLabels.map(([key, label]) => `
            <article class="swot-card ${key}">
              <h3>${label}</h3>
              <ul>${listHtml(report.swot?.[key] || [])}</ul>
            </article>
          `).join("")}
        </div>
      </section>
      <section class="export-section">
        <h3>行动建议</h3>
        <ol>${listHtml(report.actions || [])}</ol>
      </section>
    </article>
  `;
}

function renderReports(reports) {
  if (!reports.length) {
    $("reports").innerHTML = `<p class="hint">暂无已保存报告。</p>`;
    return;
  }
  $("reports").innerHTML = reports.map((report) => {
    return `
      <details class="report-item">
        <summary>
          <strong>${escapeHtml(report.idea_summary || report.idea)}</strong>
          <span>${escapeHtml(report.created_at)}</span>
        </summary>
        <div class="report-actions">
          <button class="export-report secondary" type="button" data-report-id="${escapeHtml(report.id)}">导出报告</button>
          <button class="delete-report secondary" type="button" data-report-id="${escapeHtml(report.id)}">删除报告</button>
        </div>
        ${reportContentHtml(report)}
      </details>
    `;
  }).join("");
  document.querySelectorAll(".export-report").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      exportReport(button.dataset.reportId);
    });
  });
  document.querySelectorAll(".delete-report").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.preventDefault();
      event.stopPropagation();
      deleteReport(button.dataset.reportId).catch((error) => setStatus(error.message, "error"));
    });
  });
}

function exportReport(reportId) {
  const report = state.reports.find((item) => item.id === reportId);
  if (!report) {
    setStatus("报告不存在，无法导出", "error");
    return;
  }
  const html = `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>${escapeHtml(report.idea_summary || report.idea || "军师团报告")}</title>
  <style>${exportReportCss()}</style>
</head>
<body>
  <main class="export-page">
    ${reportContentHtml(report)}
  </main>
</body>
</html>`;
  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `${safeFileName(report.idea_summary || report.idea || "军师团报告")}.html`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  setStatus("报告已导出为 HTML", "ok");
}

function safeFileName(value) {
  return String(value || "report").trim().replace(/[\\/:*?"<>|]+/g, "-").replace(/\s+/g, "-").slice(0, 80) || "report";
}

function exportReportCss() {
  return `
    :root { color-scheme: light; --bg: #f8fafc; --panel: #ffffff; --ink: #0f172a; --muted: #64748b; --line: #e2e8f0; --accent: #2563eb; }
    * { box-sizing: border-box; }
    body { margin: 0; background: linear-gradient(180deg, #f8fafc 0%, #eef6ff 100%); color: var(--ink); font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; }
    .export-page { width: min(980px, calc(100% - 32px)); margin: 0 auto; padding: 36px 0 64px; }
    .export-report-body { background: linear-gradient(180deg, #ffffff 0%, #f8fbff 100%); border: 1px solid var(--line); border-radius: 20px; box-shadow: 0 18px 50px rgba(15, 23, 42, 0.06); padding: 24px; }
    .export-cover { border-bottom: 1px solid var(--line); margin-bottom: 20px; padding-bottom: 18px; }
    .eyebrow { color: var(--accent); font-size: 12px; font-weight: 800; letter-spacing: 0.16em; margin: 0 0 8px; text-transform: uppercase; }
    .export-cover h2 { font-size: clamp(24px, 4vw, 36px); letter-spacing: -0.03em; line-height: 1.15; margin: 0 0 10px; }
    .export-meta, .hint { color: var(--muted); margin: 0; }
    .export-section { margin: 20px 0; }
    .export-section h3 { color: #1e3a8a; font-size: 18px; margin: 0 0 10px; }
    .export-section p, .export-section li, .full-record p, .meeting-record li { line-height: 1.8; }
    .preline { white-space: pre-wrap; }
    .meeting-record, .meeting-record-raw { background: #ffffff; border: 1px solid #dbeafe; border-radius: 16px; color: #1f2937; margin-top: 4px; padding: 28px min(36px, 5vw); }
    .meeting-record-raw { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; line-height: 1.8; overflow: auto; white-space: pre-wrap; }
    .llm-formatted-record { font-family: "Times New Roman", "Noto Serif CJK SC", "Songti SC", SimSun, serif; line-height: 1.9; max-width: 860px; }
    .llm-formatted-record article, .llm-formatted-record section { margin: 18px 0; }
    .paper-title { color: #0f172a; font-size: 26px; font-weight: 800; line-height: 1.35; margin: 6px 0 22px; text-align: center; }
    .paper-abstract, .paper-keywords { background: #f8fafc; border-left: 4px solid #94a3b8; color: #334155; line-height: 1.9; margin: 12px 0; padding: 10px 14px; }
    .llm-formatted-record h2 { border-bottom: 2px solid #1e3a8a; color: #0f172a; font-size: 20px; font-weight: 800; margin: 30px 0 14px; padding-bottom: 8px; }
    .llm-formatted-record h3 { color: #1e3a8a; font-size: 17px; font-weight: 800; margin: 22px 0 10px; }
    .llm-formatted-record h4 { color: #334155; font-size: 15px; font-weight: 800; margin: 16px 0 8px; }
    .llm-formatted-record p, .llm-formatted-record li { line-height: 1.9; text-align: justify; }
    .llm-formatted-record p { margin: 9px 0; text-indent: 2em; }
    .llm-formatted-record ul, .llm-formatted-record ol { margin: 10px 0 12px 2em; padding-left: 22px; }
    .llm-formatted-record blockquote { border-left: 4px solid #94a3b8; color: #475569; margin: 12px 0; padding: 8px 0 8px 14px; }
    .llm-formatted-record hr { border: 0; border-top: 1px solid var(--line); margin: 22px 0; }
    .advisor-tags { display: flex; flex-wrap: wrap; gap: 8px; }
    .advisor-tags span { background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 999px; color: #1e3a8a; font-weight: 700; padding: 6px 10px; }
    .swot { display: grid; gap: 16px; grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .swot-card { background: #ffffff; border: 1px solid var(--line); border-radius: 18px; padding: 18px; }
    .swot-card h3 { color: var(--ink); margin: 0 0 10px; }
    .swot-card ul { line-height: 1.75; margin-bottom: 0; padding-left: 20px; }
    .strengths { border-top: 4px solid #059669; }
    .weaknesses { border-top: 4px solid #ea580c; }
    .opportunities { border-top: 4px solid #2563eb; }
    .threats { border-top: 4px solid #dc2626; }
    .full-record { background: #ffffff; border: 1px solid var(--line); border-radius: 18px; margin: 20px 0; padding: 16px; }
    .full-record summary { cursor: pointer; font-weight: 800; }
    @media (max-width: 760px) { .export-page { width: min(100% - 20px, 980px); padding-top: 20px; } .export-report-body { padding: 18px; } .swot { grid-template-columns: 1fr; } }
  `;
}

async function deleteReport(reportId) {
  if (!reportId || !confirm("确定删除这份报告吗？")) {
    return;
  }
  await requestJson(`/api/reports/${encodeURIComponent(reportId)}`, { method: "DELETE" });
  await loadReports();
  setStatus("报告已删除", "ok");
}

function bindEvents() {
  $("toggleConfig").addEventListener("click", () => $("configPanel").classList.toggle("hidden"));
  $("saveConfig").addEventListener("click", () => saveConfig().catch((e) => setStatus(e.message, "error")));
  $("testLlm").addEventListener("click", () => testLlm().catch((e) => setStatus(e.message, "error")));
  $("browseReportsDir").addEventListener("click", () => openPathBrowser("reportsDir", "directory").catch((e) => setStatus(e.message, "error")));
  $("generateAdvisor").addEventListener("click", () => generateAdvisor());
  $("closePathBrowser").addEventListener("click", () => $("pathBrowser").classList.add("hidden"));
  $("chooseCurrentDir").addEventListener("click", chooseCurrentDirectory);
  $("runMeeting").addEventListener("click", runMeeting);
  $("cancelMeeting").addEventListener("click", () => cancelMeeting());
  $("saveMeetingSelection").addEventListener("click", () => saveMeetingSelection());
}

bindEvents();
Promise.all([loadConfig(), loadReports()]).catch((error) => setStatus(error.message, "error"));
