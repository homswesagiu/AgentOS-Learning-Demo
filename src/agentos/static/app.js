const $ = (id) => document.getElementById(id);

const state = {
  samples: [],
  view: null,
  selectedStep: null,
};

const artifactOrder = [
  ["raw_exception", "原始异常输入"],
  ["validated_exception", "校验后的 ProcurementException"],
  ["inventory", "InventorySnapshot"],
  ["contract", "ContractSnapshot"],
  ["budget", "BudgetSnapshot"],
  ["evidence", "证据 EvidenceRef[]"],
  ["model_request", "给 AI 的 ModelRequest"],
  ["model_response", "模型响应 ModelResponse"],
  ["suggestion", "最终建议 PurchaseSuggestion"],
  ["audit_events", "业务 AuditEvent[]"],
];

function make(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = text;
  return node;
}

function formatJson(value) {
  if (value === undefined || value === null) return "null";
  try {
    return JSON.stringify(value, null, 2);
  } catch (error) {
    return String(value);
  }
}

async function readJson(response) {
  const payload = await response.json();
  if (!response.ok) {
    const detail = payload && payload.detail ? payload.detail : payload;
    throw new Error(
      typeof detail === "string" ? detail : formatJson(detail)
    );
  }
  return payload;
}

function setRunStatus(message, isError = false) {
  const node = $("run-status");
  node.textContent = message;
  node.style.color = isError ? "#b91c1c" : "#64748b";
}

function renderSamples() {
  const list = $("sample-list");
  list.replaceChildren();
  state.samples.forEach((sample) => {
    const button = make("button", "sample-button", sample.id);
    button.type = "button";
    button.title = sample.title;
    button.addEventListener("click", () => fillSample(sample));
    list.appendChild(button);
  });
}

function defaultNaturalLanguage(sample) {
  const exception = sample.exception || {};
  const description = exception.description || "";
  const extras = [];
  if (exception.quantity !== null && exception.quantity !== undefined) {
    extras.push(`申请采购 ${exception.quantity} 件`);
  }
  if (exception.occurred_at) {
    extras.push(`发生时间 ${exception.occurred_at}`);
  }
  const prefix = exception.requested_by ? `${exception.requested_by}反馈：` : "";
  const suffix = extras.length ? ` ${extras.join("，")}。` : "";
  return `${prefix}${description}${suffix}`;
}

function fillSample(sample) {
  $("raw_text").value = defaultNaturalLanguage(sample);
  $("extraction-notes").textContent = "";
  $("narrative").textContent = "未生成。";
  $("exception_id").value = sample.exception.exception_id || "";
  $("material_id").value = sample.exception.material_id || "";
  $("exception_type").value = sample.exception.exception_type || "";
  $("quantity").value = sample.exception.quantity ?? "";
  $("requested_by").value = sample.exception.requested_by || "";
  $("occurred_at").value = sample.exception.occurred_at || "";
  $("description").value = sample.exception.description || "";
  $("roles").value = (sample.roles || []).join(",");
  const expected = sample.expected || {};
  const expectedBits = [];
  if (expected.status) expectedBits.push(`预期状态：${expected.status}`);
  if (expected.error_codes) {
    expectedBits.push(`预期错误：${expected.error_codes.join(", ")}`);
  }
  if (expected.side_effects !== undefined) {
    expectedBits.push(`业务写入：${expected.side_effects}`);
  }
  $("sample-description").textContent =
    `${sample.title} — ${sample.description}` +
    (expectedBits.length ? `（${expectedBits.join("；")}）` : "");
  setRunStatus("");
  updateModelCapabilities();
}

function updateModelCapabilities() {
  const backend = $("model_backend").value;
  const unsupported = backend === "fake";
  const extractButton = $("extract-button");
  const narrativeCheckbox = $("narrative_checkbox");
  extractButton.disabled = unsupported;
  extractButton.title = unsupported
    ? "FakeModel 不支持自然语言解析，请选择 Higress"
    : "调用 Higress 解析自然语言";
  narrativeCheckbox.disabled = unsupported;
  narrativeCheckbox.title = unsupported
    ? "FakeModel 不支持自然语言摘要，请选择 Higress"
    : "分析后调用 Higress 生成自然语言摘要";
  if (unsupported) {
    narrativeCheckbox.checked = false;
    if (!$("extraction-notes").textContent.trim()) {
      $("extraction-notes").textContent =
        "FakeModel 不解析自然语言；请把模型切换到 Higress 后再使用 AI 解析。";
    }
  } else if (
    $("extraction-notes").textContent.includes("FakeModel 不解析自然语言")
  ) {
    $("extraction-notes").textContent = "";
  }
}

async function extractFields() {
  const text = $("raw_text").value.trim();
  if (!text) {
    setRunStatus("请先输入一段自然语言描述。", true);
    return;
  }
  const backend = $("model_backend").value;
  const button = $("extract-button");
  button.disabled = true;
  $("extraction-notes").textContent = "正在调用模型解析……";
  try {
    const payload = {
      text,
      model_backend: backend === "" ? null : backend,
    };
    const response = await fetch("/api/input-extractions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await readJson(response);
    const draft = result.draft || {};
    $("exception_id").value = result.exception_id || "";
    $("material_id").value = draft.material_id || "";
    $("exception_type").value = draft.exception_type || "";
    $("quantity").value = draft.quantity ?? "";
    $("requested_by").value = draft.requested_by || "";
    $("occurred_at").value = draft.occurred_at || "";
    $("description").value = draft.description || text;
    const notes = [];
    if (result.missing_fields && result.missing_fields.length) {
      notes.push(`缺少字段：${result.missing_fields.join("、")}`);
    }
    if (
      result.clarifying_questions &&
      result.clarifying_questions.length
    ) {
      notes.push(`需要确认：${result.clarifying_questions.join("；")}`);
    }
    notes.push(`解析模型：${result.model || "未知"}`);
    notes.push("已填入下方结构化表单，请确认后再运行分析。");
    $("extraction-notes").textContent = notes.join("\n");
    setRunStatus("自然语言已解析为结构化草稿。");
  } catch (error) {
    $("extraction-notes").textContent = `解析失败：${error.message}`;
    setRunStatus("自然语言解析失败。", true);
  } finally {
    updateModelCapabilities();
  }
}

function buildException() {
  const exception = {};
  const textFields = [
    "exception_id",
    "material_id",
    "exception_type",
    "requested_by",
    "occurred_at",
    "description",
  ];
  textFields.forEach((name) => {
    const value = $(name).value;
    if (value !== "") exception[name] = value;
  });
  const quantity = $("quantity").value;
  if (quantity !== "") exception.quantity = Number(quantity);
  return exception;
}

async function runAnalysis(event) {
  event.preventDefault();
  const button = $("run-button");
  button.disabled = true;
  setRunStatus("运行中……");
  try {
    const roles = $("roles")
      .value.split(",")
      .map((item) => item.trim())
      .filter(Boolean);
    const backend = $("model_backend").value;
    const payload = {
      exception: buildException(),
      roles,
      model_backend: backend === "" ? null : backend,
      include_content: $("include_content").checked,
    };
    const response = await fetch("/api/analysis-runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const view = await readJson(response);
    state.view = view;
    renderView(view);
    $("narrative").textContent = "未生成。";
    if ($("narrative_checkbox").checked) {
      await renderNarrative(view, backend);
    }
    setRunStatus(`任务 ${view.task_id} 完成，状态：${view.status}`);
  } catch (error) {
    setRunStatus(`运行失败：${error.message}`, true);
  } finally {
    button.disabled = false;
  }
}

async function renderNarrative(view, backend) {
  const target = $("narrative");
  if (view.status !== "completed") {
    target.textContent = "任务未完成，不生成自然语言摘要。";
    return;
  }
  target.textContent = "正在生成自然语言摘要……";
  try {
    const response = await fetch(
      `/api/analysis-runs/${encodeURIComponent(view.task_id)}/narrative`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          model_backend: backend === "" ? null : backend,
        }),
      }
    );
    const result = await readJson(response);
    target.textContent = result.narrative;
  } catch (error) {
    target.textContent = `自然语言摘要生成失败：${error.message}`;
  }
}

function statusClass(status) {
  if (status === "completed") return "completed";
  if (status === "failed") return "failed";
  if (status === "skipped") return "skipped";
  return "unknown";
}

function renderView(view) {
  const statusBadge = $("result-status");
  statusBadge.className = `status-badge ${statusClass(view.status)}`;
  statusBadge.textContent = view.status;

  $("task-meta").textContent = `task_id: ${view.task_id} · trace_id: ${view.trace_id}`;

  const trace = $("trace-line");
  trace.replaceChildren();
  if (view.trace_url) {
    const link = make("a", "", "在 Langfuse 查看完整 trace");
    link.href = view.trace_url;
    link.target = "_blank";
    link.rel = "noreferrer";
    trace.appendChild(link);
  }
  if (view.timeline_source === "audit_events") {
    trace.appendChild(
      make(
        "span",
        "note",
        "刷新后的基础时间线来自 AuditEvent；完整 Prompt/模型响应只在当前运行中保留。"
      )
    );
  }

  const timeline = $("timeline");
  timeline.replaceChildren();
  view.steps.forEach((step, index) => {
    const button = make("button", `step ${statusClass(step.status)}`);
    button.type = "button";
    button.appendChild(make("span", "step-index", String(index + 1)));
    const body = make("span", "step-body");
    body.appendChild(make("span", "step-label", step.label));
    body.appendChild(make("span", "step-function", step.function));
    button.appendChild(body);
    const side = make("span", "step-side");
    side.textContent =
      step.status +
      (step.duration_ms !== null && step.duration_ms !== undefined
        ? ` · ${step.duration_ms}ms`
        : "");
    button.appendChild(side);
    button.addEventListener("click", () => selectStep(step.step));
    timeline.appendChild(button);
  });

  renderArtifacts(view.artifacts || {});

  const failed = view.steps.find((step) => step.status === "failed");
  const completed = view.steps.find((step) => step.status === "completed");
  const selected = failed || completed;
  if (selected) {
    selectStep(selected.step);
  } else {
    $("step-detail").textContent = "没有可展示的步骤。";
  }
}

function selectStep(stepId) {
  if (!state.view) return;
  state.selectedStep = stepId;
  document.querySelectorAll(".step").forEach((node) => {
    node.classList.remove("selected");
  });
  const buttons = Array.from(document.querySelectorAll(".step"));
  const selectedIndex = state.view.steps.findIndex((step) => step.step === stepId);
  if (selectedIndex >= 0 && buttons[selectedIndex]) {
    buttons[selectedIndex].classList.add("selected");
  }

  const step = state.view.steps.find((item) => item.step === stepId);
  const detail = $("step-detail");
  detail.replaceChildren();
  if (!step) {
    detail.textContent = "没有找到该步骤。";
    return;
  }

  detail.classList.remove("empty");
  detail.appendChild(make("h4", "", `${step.label}（${step.status}）`));
  detail.appendChild(make("p", "note", `函数：${step.function}`));
  if (step.duration_ms !== null && step.duration_ms !== undefined) {
    detail.appendChild(make("p", "note", `耗时：${step.duration_ms} ms`));
  }
  if (step.at) {
    detail.appendChild(make("p", "note", `时间：${step.at}`));
  }

  const blocks = [
    ["输入", step.input],
    ["输出", step.output],
    ["错误", step.error],
  ];
  blocks.forEach(([label, value]) => {
    if (value === null || value === undefined) return;
    const block = make("div", "detail-block");
    block.appendChild(make("h4", "", label));
    const pre = make("pre", "", formatJson(value));
    if (label === "错误") pre.classList.add("error-box");
    block.appendChild(pre);
    detail.appendChild(block);
  });
}

function renderArtifacts(artifacts) {
  const container = $("artifacts");
  container.replaceChildren();
  if (!artifacts || Object.keys(artifacts).length === 0) {
    container.textContent = "暂无结构化数据。";
    return;
  }
  artifactOrder.forEach(([key, label]) => {
    const value = artifacts[key];
    if (value === null || value === undefined) return;
    const details = make("details", "artifact");
    details.appendChild(make("summary", "", label));
    details.appendChild(make("pre", "", formatJson(value)));
    container.appendChild(details);
  });
}

async function loadSamples() {
  try {
    const response = await fetch("/api/samples");
    state.samples = await readJson(response);
    renderSamples();
    if (state.samples.length > 0) {
      fillSample(state.samples[0]);
    }
  } catch (error) {
    setRunStatus(`加载示例失败：${error.message}`, true);
  }
}

$("run-form").addEventListener("submit", runAnalysis);
$("extract-button").addEventListener("click", extractFields);
$("model_backend").addEventListener("change", updateModelCapabilities);
updateModelCapabilities();
loadSamples();
