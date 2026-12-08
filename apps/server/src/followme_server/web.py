"""Single-page console served at `/`.

No build step, no CDN, no framework: a 2-core instance with 2 Mbit bandwidth
renders this instantaneously, and the page works even when only this process
is reachable. Matches FollowMe v2 warm editorial visual language.
"""

INDEX_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FollowMe 云端服务</title>
<style>
  :root {
    --bg: #faf9f5;
    --card: #ffffff;
    --subtle: #f4f1ea;
    --ink: #1e1b18;
    --muted: #6e685f;
    --line: #e6e2d8;
    --accent: #c96442;
    --accent-hover: #b45535;
    --accent-soft: #fdf2ed;
    --ok: #157347;
    --ok-soft: #eaf7f0;
    --warn: #a8571b;
    --warn-soft: #fdf1e3;
    --bad: #b3261e;
    --bad-soft: #fdeaea;
    --mono: "Cascadia Code", Consolas, "Courier New", monospace;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    background: var(--bg);
    color: var(--ink);
    font: 15px/1.62 "Segoe UI", "Microsoft YaHei", system-ui, -apple-system, sans-serif;
    -webkit-font-smoothing: antialiased;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px 16px;
    padding: 15px 28px;
    background: var(--card);
    border-bottom: 1px solid var(--line);
  }
  .brand {
    display: flex;
    align-items: center;
    gap: 11px;
    min-width: 0;
  }
  .logo {
    width: 32px;
    height: 32px;
    border-radius: 9px;
    flex-shrink: 0;
    box-shadow: 0 2px 6px rgba(201, 100, 66, 0.22);
  }
  .brand-title {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 2px 10px;
  }
  header h1 {
    margin: 0;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: .1px;
    white-space: nowrap;
  }
  .brand-sub {
    color: var(--muted);
    font-size: 13px;
    font-weight: 500;
    white-space: nowrap;
  }
  .pill {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 5px 13px;
    border-radius: 999px;
    background: var(--ok-soft);
    color: var(--ok);
    font-size: 13px;
    font-weight: 600;
    white-space: nowrap;
    flex-shrink: 0;
  }
  .dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    background: currentColor;
    flex-shrink: 0;
  }
  .pill.warn { background: var(--warn-soft); color: var(--warn); }
  .pill.bad { background: var(--bad-soft); color: var(--bad); }

  .wrap {
    max-width: 1240px;
    margin: 0 auto;
    padding: 18px 28px 36px;
  }
  .strip {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 10px 18px;
    padding: 12px 16px;
    margin-bottom: 18px;
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 12px;
  }
  .pillars {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }
  .tag {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 10px;
    border-radius: 999px;
    background: var(--subtle);
    color: var(--ink);
    font-size: 12px;
    font-weight: 600;
    white-space: nowrap;
  }
  .tag.shield {
    background: var(--ok-soft);
    color: var(--ok);
  }
  .kpis {
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    color: var(--muted);
    font-size: 13px;
  }
  .kpis strong {
    color: var(--ink);
    font-weight: 700;
  }

  main {
    display: grid;
    gap: 18px;
    grid-template-columns: minmax(0, 1.55fr) minmax(0, 1fr);
    align-items: start;
  }
  @media (max-width: 900px) {
    header { padding: 14px 16px; }
    .wrap { padding: 14px 16px 32px; }
    main { grid-template-columns: 1fr; }
  }
  .card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: 14px;
    padding: 18px 20px;
    display: flex;
    flex-direction: column;
    gap: 12px;
    box-shadow: 0 1px 3px rgba(30, 27, 24, 0.04);
  }
  .card-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
  }
  .card h2 {
    margin: 0;
    font-size: 14px;
    letter-spacing: .3px;
    color: var(--muted);
    font-weight: 700;
  }

  .presets {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
  }

  textarea, input[type=text] {
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 10px 12px;
    font: inherit;
    color: inherit;
    background: #fdfcf9;
  }
  textarea {
    width: 100%;
    resize: vertical;
    min-height: 78px;
  }
  .row {
    display: flex;
    gap: 10px;
    align-items: center;
  }
  .row input[type=text] {
    flex: 1;
    min-width: 0;
    width: auto;
  }
  .row.between { justify-content: space-between; flex-wrap: wrap; }
  textarea:focus, input[type=text]:focus {
    outline: 2px solid var(--accent-soft);
    border-color: var(--accent);
    background: #ffffff;
  }
  button {
    border: 0;
    border-radius: 10px;
    padding: 9px 18px;
    font: inherit;
    font-weight: 600;
    background: var(--accent);
    color: #fff;
    cursor: pointer;
    white-space: nowrap;
    flex-shrink: 0;
    transition: background .15s, opacity .15s;
  }
  button:hover:not(:disabled) { background: var(--accent-hover); }
  button:disabled { opacity: .55; cursor: default; }
  button.chip {
    border: 1px solid var(--line);
    background: var(--bg);
    color: var(--ink);
    border-radius: 999px;
    padding: 5px 12px;
    font-size: 12.5px;
    font-weight: 500;
  }
  button.chip:hover:not(:disabled) {
    border-color: var(--accent);
    background: var(--accent-soft);
    color: var(--accent);
  }
  button.ghost {
    background: var(--subtle);
    color: var(--ink);
    font-weight: 600;
    font-size: 13px;
    padding: 5px 12px;
  }
  button.ghost:hover:not(:disabled) { background: #eae5da; }

  .privacy-box {
    display: none;
    padding: 10px 13px;
    border-radius: 10px;
    background: var(--ok-soft);
    border: 1px solid #bce4ce;
    color: #115737;
    font-size: 13px;
    line-height: 1.55;
  }
  .privacy-box.show { display: block; }
  .privacy-title { font-weight: 700; margin-bottom: 4px; }
  .privacy-preview {
    font-family: var(--mono);
    font-size: 12px;
    background: rgba(255, 255, 255, 0.78);
    border: 1px solid #cdebd9;
    border-radius: 7px;
    padding: 6px 9px;
    word-break: break-word;
    color: var(--ink);
  }
  .ptok {
    display: inline-block;
    background: #d7f2e3;
    color: #0e5936;
    border-radius: 4px;
    padding: 0 5px;
    font-weight: 700;
  }

  .thread {
    display: flex;
    flex-direction: column;
    gap: 10px;
    max-height: 460px;
    overflow-y: auto;
    padding: 12px;
    background: #fdfcf9;
    border: 1px solid var(--line);
    border-radius: 10px;
    min-height: 126px;
  }
  .msg {
    padding: 10px 13px;
    border-radius: 10px;
    word-break: break-word;
  }
  .msg.user {
    align-self: flex-end;
    max-width: 90%;
    background: var(--accent-soft);
    border: 1px solid #f0d2c7;
    color: var(--ink);
  }
  .msg.assistant {
    align-self: stretch;
    background: #ffffff;
    border: 1px solid var(--line);
  }
  .msg.error {
    background: var(--bad-soft);
    border: 1px solid #f2c4c1;
    color: var(--bad);
  }
  .msg-role {
    font-size: 11.5px;
    font-weight: 700;
    color: var(--muted);
    margin-bottom: 4px;
  }
  .md p { margin: 0 0 8px; }
  .md p:last-child { margin-bottom: 0; }
  .md h3, .md h4 { margin: 8px 0 4px; font-size: 14.5px; }
  .md ul, .md ol { margin: 4px 0 8px; padding-left: 20px; }
  .md li { margin: 2px 0; }
  .md pre {
    margin: 6px 0 8px;
    padding: 9px 11px;
    border-radius: 8px;
    background: #23201d;
    color: #f8f5ef;
    overflow-x: auto;
    font: 13px/1.5 var(--mono);
  }
  .md pre code {
    background: transparent;
    color: inherit;
    padding: 0;
    font-size: inherit;
  }
  .md code {
    background: var(--subtle);
    color: #8c3d22;
    border-radius: 5px;
    padding: 1px 6px;
    font: 13px/1.4 var(--mono);
  }

  .meta {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 16px;
    color: var(--muted);
    font-size: 12.5px;
  }
  .task {
    display: flex;
    gap: 10px;
    align-items: center;
    padding: 9px 0;
    border-top: 1px solid var(--line);
  }
  .task:first-of-type { border-top: 0; }
  .task p { margin: 0; flex: 1; min-width: 0; word-break: break-word; }
  .task small { color: var(--muted); display: block; font-size: 12px; }
  .empty { color: var(--muted); font-size: 13.5px; margin: 4px 0; }
  .hint { color: var(--muted); font-size: 12px; }
  .note-box {
    padding: 10px 12px;
    border-radius: 10px;
    background: var(--subtle);
    color: var(--muted);
    font-size: 12.5px;
    line-height: 1.55;
  }
  footer {
    padding: 0 28px 28px;
    color: var(--muted);
    font-size: 12.5px;
    text-align: center;
  }
  footer a {
    color: var(--accent);
    text-decoration: none;
    font-family: var(--mono);
    background: var(--accent-soft);
    border-radius: 5px;
    padding: 1px 6px;
  }
  footer a:hover { text-decoration: underline; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <svg class="logo" viewBox="0 0 64 64" aria-hidden="true">
      <defs>
        <linearGradient id="fmbg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0%" stop-color="#d87551"/>
          <stop offset="100%" stop-color="#b24e2d"/>
        </linearGradient>
      </defs>
      <rect width="64" height="64" rx="16" fill="url(#fmbg)"/>
      <path d="M20 18h26v8H29v7h14v8H29v11h-9V18z" fill="#fffaf5"/>
      <circle cx="45" cy="44" r="5" fill="#ffd9c7"/>
    </svg>
    <div class="brand-title">
      <h1>FollowMe 云端服务</h1>
      <span class="brand-sub">华为云 Flexus L · ModelArts MaaS 实例</span>
    </div>
  </div>
  <div class="pill" id="status"><span class="dot"></span><span id="status-text">正在检测…</span></div>
</header>

<div class="wrap">
  <section class="strip" aria-label="系统能力与实时指标">
    <div class="pillars">
      <span class="tag">只读引导 · 不改文件</span>
      <span class="tag shield">出域隐私脱敏网关</span>
      <span class="tag">华为云 ModelArts MaaS</span>
      <span class="tag">多轮会话持久化</span>
    </div>
    <div class="kpis" id="kpis">
      <span>请求 <strong id="kpi-req">—</strong></span>
      <span>模型调用 <strong id="kpi-calls">—</strong></span>
      <span>脱敏拦截 <strong id="kpi-mask">—</strong></span>
      <span>待办 <strong id="kpi-tasks">—</strong></span>
    </div>
  </section>

  <main>
    <section class="card">
      <div class="card-head">
        <h2>云端表格只读核查对话</h2>
        <button class="ghost" id="new-session" type="button">新会话</button>
      </div>
      <div class="presets" aria-label="一键演示示例">
        <button class="chip" type="button" data-prompt="帮我检查销售表：联系人张三 13800138000，B5 总额 ¥9,800，公式 =SUM(B2:B3) 漏算了 B4，应该怎么改？">隐私脱敏 + SUM 漏算纠错</button>
        <button class="chip" type="button" data-prompt="WPS 表格里 B2:B10 明明有数字，但 B11 用 =SUM(B2:B10) 结果是 0，怎么排查并修正？">WPS 文本数字求和为 0</button>
        <button class="chip" type="button" data-prompt="我在 Sheet2 用 =VLOOKUP(A2, Sheet1!A:D, 3, FALSE) 全部报 #N/A，请按优先级给排查步骤。">跨表 VLOOKUP #N/A 排错</button>
      </div>
      <textarea id="prompt" rows="3" placeholder="输入表格公式、对账或 WPS/Excel 核查问题（支持含合成姓名/手机号/金额测试隐私脱敏）…"></textarea>
      <div class="row between">
        <span class="hint" id="quota">快捷键 Ctrl + Enter 发送 · 同一会话自动记忆多轮上下文</span>
        <button id="send" type="button">发送</button>
      </div>
      <div class="privacy-box" id="privacy-box" role="status">
        <div class="privacy-title" id="privacy-title"></div>
        <div class="privacy-preview" id="privacy-preview"></div>
      </div>
      <div class="thread" id="reply">
        <p class="empty">点击上方示例按钮或输入问题，即可实测「隐私脱敏出域 → 华为云 ModelArts MaaS 推理 → 本地还原」。</p>
      </div>
      <div class="meta">
        <span id="model">模型：—</span>
        <span id="latency">耗时：—</span>
        <span id="tokens">Token：—</span>
        <span id="session">会话：—</span>
      </div>
    </section>

    <section class="card">
      <div class="card-head">
        <h2>跨设备跟进任务</h2>
        <span class="meta" id="stats"></span>
      </div>
      <div class="row">
        <input type="text" id="task-title" placeholder="新增一条核查待办，例如：复核 3 月运费差异">
        <button id="add" type="button">添加</button>
      </div>
      <div id="tasks"><p class="empty">暂无待办任务。</p></div>
      <div class="note-box">
        <strong>端云协同说明：</strong>本页面为 FollowMe 华为云端验证控制台，集中托管 MaaS 凭据、脱敏会话与跨设备待办；Excel/WPS 本地只读 COM 观测、L1/L2 混合感知与高 DPI 呼吸光环指引运行在 Windows 桌面端客户端。
      </div>
    </section>
  </main>
</div>

<footer>
  健康检查 <a href="/healthz" target="_blank" rel="noopener">/healthz</a>
  · 接口概览 <a href="/api/overview" target="_blank" rel="noopener">/api/overview</a>
  · 运行指标 <a href="/api/metrics" target="_blank" rel="noopener">/api/metrics</a>
  · 版本 <span id="version">—</span>
</footer>

<script>
const $ = (id) => document.getElementById(id);
let sessionId = null;
let turns = [];

function escapeHtml(text) {
  return String(text || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatInline(escaped) {
  let out = escaped.replace(/`([^`\n]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\[PRIVACY:[A-Z]+_\d+\]/g, '<span class="ptok">$&</span>');
  return out;
}

function renderMarkdown(raw) {
  const blocks = [];
  const withPlaceholders = String(raw || "").replace(/```[a-zA-Z0-9_-]*\n?([\s\S]*?)```/g, (_, code) => {
    const idx = blocks.length;
    blocks.push("<pre><code>" + escapeHtml(code.replace(/\n$/, "")) + "</code></pre>");
    return "@@CODEBLOCK_" + idx + "@@";
  });

  const lines = withPlaceholders.split(/\r?\n/);
  const html = [];
  let inUl = false;
  let inOl = false;
  const closeLists = () => {
    if (inUl) { html.push("</ul>"); inUl = false; }
    if (inOl) { html.push("</ol>"); inOl = false; }
  };

  for (const line of lines) {
    const trimmed = line.trim();
    if (!trimmed) {
      closeLists();
      continue;
    }
    const blockMatch = trimmed.match(/^@@CODEBLOCK_(\d+)@@$/);
    if (blockMatch) {
      closeLists();
      html.push(blocks[Number(blockMatch[1])]);
      continue;
    }
    const heading = trimmed.match(/^#{1,4}\s+(.+)$/);
    if (heading) {
      closeLists();
      html.push("<h4>" + formatInline(escapeHtml(heading[1])) + "</h4>");
      continue;
    }
    const ulItem = trimmed.match(/^[-*•]\s+(.+)$/);
    if (ulItem) {
      if (inOl) { html.push("</ol>"); inOl = false; }
      if (!inUl) { html.push("<ul>"); inUl = true; }
      html.push("<li>" + formatInline(escapeHtml(ulItem[1])) + "</li>");
      continue;
    }
    const olItem = trimmed.match(/^\d+[.)、]\s+(.+)$/);
    if (olItem) {
      if (inUl) { html.push("</ul>"); inUl = false; }
      if (!inOl) { html.push("<ol>"); inOl = true; }
      html.push("<li>" + formatInline(escapeHtml(olItem[1])) + "</li>");
      continue;
    }
    closeLists();
    html.push("<p>" + formatInline(escapeHtml(trimmed)) + "</p>");
  }
  closeLists();
  return html.join("");
}

function renderThread() {
  const box = $("reply");
  if (!turns.length) {
    box.innerHTML = '<p class="empty">点击上方示例按钮或输入问题，即可实测「隐私脱敏出域 → 华为云 ModelArts MaaS 推理 → 本地还原」。</p>';
    return;
  }
  box.innerHTML = "";
  for (const turn of turns) {
    const el = document.createElement("div");
    el.className = "msg " + turn.kind;
    const role = document.createElement("div");
    role.className = "msg-role";
    role.textContent = turn.label;
    const body = document.createElement("div");
    body.className = "md";
    if (turn.kind === "assistant") {
      body.innerHTML = renderMarkdown(turn.text);
    } else {
      body.innerHTML = "<p>" + escapeHtml(turn.text).replace(/\n/g, "<br>") + "</p>";
    }
    el.append(role, body);
    box.appendChild(el);
  }
  box.scrollTop = box.scrollHeight;
}

function showPrivacy(privacy) {
  const box = $("privacy-box");
  if (!privacy || !privacy.masked_count) {
    box.classList.remove("show");
    return;
  }
  const cats = [...new Set((privacy.items || []).map((i) => i.category))].join(" / ");
  const restoredNote = privacy.restored_count > 0 ? " · 已在下方回复中本地还原" : " · 原始敏感词未出域、未落库";
  $("privacy-title").textContent =
    `隐私网关已拦截 ${privacy.masked_count} 处敏感信息（${cats}）${restoredNote}`;
  const preview = escapeHtml(privacy.masked_preview || "").replace(
    /\[PRIVACY:[A-Z]+_\d+\]/g,
    '<span class="ptok">$&</span>'
  );
  $("privacy-preview").innerHTML = "发往华为云 MaaS 的脱敏原文：" + preview;
  box.classList.add("show");
}

function setStatus(ok, text) {
  const pill = $("status");
  pill.className = "pill" + (ok ? "" : " bad");
  $("status-text").textContent = text;
}

async function getJSON(url, options) {
  const response = await fetch(url, options);
  const text = await response.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch (error) { data = { error: { message: text } }; }
  if (!response.ok) {
    const message = (data.error && data.error.message) || ("HTTP " + response.status);
    throw new Error(message);
  }
  return data;
}

async function loadOverview() {
  try {
    const data = await getJSON("/api/overview");
    $("model").textContent = "模型：" + (data.model || "—");
    $("version").textContent = data.version || "—";
    if (!data.model_ready) {
      setStatus(false, "服务在线 · 模型未配置");
    } else {
      setStatus(true, "服务在线 · 模型就绪");
    }
    renderStats(data.stats, data.counters);
  } catch (error) {
    setStatus(false, "无法连接服务");
  }
}

function renderStats(stats, counters) {
  if (stats) {
    $("stats").textContent = `会话 ${stats.sessions} · 消息 ${stats.messages}`;
    $("kpi-tasks").textContent = String(stats.tasks_open ?? 0);
  }
  if (counters) {
    $("kpi-req").textContent = String(counters.requests ?? 0);
    $("kpi-calls").textContent = String(counters.model_calls ?? 0);
    $("kpi-mask").textContent = String(counters.privacy_masked ?? 0);
  }
}

async function send() {
  const message = $("prompt").value.trim();
  if (!message) return;
  const button = $("send");
  button.disabled = true;
  turns.push({ kind: "user", label: "你", text: message });
  turns.push({ kind: "assistant", label: "FollowMe 云端助手", text: "正在经隐私脱敏网关请求华为云 MaaS…" });
  renderThread();
  try {
    const body = { message };
    if (sessionId) body.session_id = sessionId;
    const data = await getJSON("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    sessionId = data.session_id;
    turns[turns.length - 1] = {
      kind: "assistant",
      label: `FollowMe 云端助手 · ${data.model}`,
      text: data.reply,
    };
    renderThread();
    showPrivacy(data.privacy);
    $("prompt").value = "";
    $("model").textContent = "模型：" + data.model;
    $("latency").textContent = "耗时：" + data.latency_ms + " ms";
    $("session").textContent = "会话：" + sessionId.slice(0, 8);
    const usage = data.usage || {};
    $("tokens").textContent = usage.total_tokens ? ("Token：" + usage.total_tokens) : "Token：—";
    loadOverview();
  } catch (error) {
    turns[turns.length - 1] = {
      kind: "error",
      label: "请求异常",
      text: "请求失败：" + error.message,
    };
    renderThread();
  } finally {
    button.disabled = false;
  }
}

async function loadTasks() {
  try {
    const data = await getJSON("/api/tasks?status=open");
    const box = $("tasks");
    if (!data.tasks.length) {
      box.innerHTML = '<p class="empty">暂无待办任务。</p>';
      return;
    }
    box.innerHTML = "";
    for (const task of data.tasks) {
      const item = document.createElement("div");
      item.className = "task";
      const text = document.createElement("p");
      text.textContent = task.title;
      const small = document.createElement("small");
      small.textContent = task.detail || task.created_at;
      text.appendChild(small);
      const done = document.createElement("button");
      done.className = "ghost";
      done.type = "button";
      done.textContent = "完成";
      done.onclick = async () => {
        try {
          await getJSON("/api/tasks/" + task.id + "/done", { method: "POST" });
          loadTasks(); loadOverview();
        } catch (error) { alert("操作失败：" + error.message); }
      };
      item.append(text, done);
      box.appendChild(item);
    }
  } catch (error) {
    $("tasks").innerHTML = '<p class="empty">任务加载失败。</p>';
  }
}

async function addTask() {
  const title = $("task-title").value.trim();
  if (!title) return;
  try {
    await getJSON("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ title }),
    });
    $("task-title").value = "";
    loadTasks(); loadOverview();
  } catch (error) { alert("添加失败：" + error.message); }
}

$("send").onclick = send;
$("add").onclick = addTask;
$("new-session").onclick = () => {
  sessionId = null;
  turns = [];
  $("session").textContent = "会话：—";
  $("latency").textContent = "耗时：—";
  $("tokens").textContent = "Token：—";
  $("privacy-box").classList.remove("show");
  renderThread();
};
document.querySelectorAll(".chip[data-prompt]").forEach((btn) => {
  btn.onclick = () => {
    $("prompt").value = btn.getAttribute("data-prompt") || "";
    $("prompt").focus();
  };
});
$("task-title").addEventListener("keydown", (event) => { if (event.key === "Enter") addTask(); });
$("prompt").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) send();
});
loadOverview();
loadTasks();
</script>
</body>
</html>
"""
