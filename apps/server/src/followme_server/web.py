"""Single-page console served at `/`.

No build step, no CDN, no framework: a 2-core instance with 1 Mbit bandwidth
must be able to render this instantly, and the page has to work even when the
only thing that is reachable is this process.
"""

INDEX_HTML = """<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FollowMe 云端服务</title>
<style>
  :root {
    --ink: #14181f; --muted: #5b6472; --line: #e3e7ee; --card: #ffffff;
    --accent: #2f5bea; --accent-soft: #eef2ff; --ok: #16794a; --warn: #a8571b;
    --bg: #f5f7fb;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0; background: var(--bg); color: var(--ink);
    font: 15px/1.6 "Segoe UI", "Microsoft YaHei", system-ui, sans-serif;
  }
  header {
    display: flex; align-items: center; justify-content: space-between;
    gap: 16px; padding: 18px 28px; background: var(--card);
    border-bottom: 1px solid var(--line);
  }
  header h1 { margin: 0; font-size: 17px; letter-spacing: .2px; }
  header h1 span { color: var(--muted); font-weight: 500; margin-left: 8px; font-size: 13px; }
  .pill {
    display: inline-flex; align-items: center; gap: 7px; padding: 5px 12px;
    border-radius: 999px; background: var(--accent-soft); color: var(--accent);
    font-size: 13px; font-weight: 600;
  }
  .dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
  .pill.warn { background: #fdf1e3; color: var(--warn); }
  .pill.bad { background: #fdeaea; color: #b3261e; }
  main {
    display: grid; gap: 18px; grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
    padding: 22px 28px 40px; max-width: 1240px; margin: 0 auto;
  }
  @media (max-width: 900px) { main { grid-template-columns: 1fr; } }
  .card {
    background: var(--card); border: 1px solid var(--line); border-radius: 12px;
    padding: 18px 20px; display: flex; flex-direction: column; gap: 12px;
  }
  .card h2 { margin: 0; font-size: 14px; letter-spacing: .3px; color: var(--muted); font-weight: 600; }
  textarea, input[type=text] {
    width: 100%; border: 1px solid var(--line); border-radius: 9px; padding: 10px 12px;
    font: inherit; color: inherit; background: #fbfcfe; resize: vertical;
  }
  textarea:focus, input[type=text]:focus { outline: 2px solid var(--accent-soft); border-color: var(--accent); }
  button {
    border: 0; border-radius: 9px; padding: 9px 18px; font: inherit; font-weight: 600;
    background: var(--accent); color: #fff; cursor: pointer;
  }
  button:disabled { opacity: .55; cursor: default; }
  button.ghost { background: #eef1f6; color: var(--ink); font-weight: 500; padding: 5px 12px; }
  .row { display: flex; gap: 10px; align-items: center; }
  .row.end { justify-content: flex-end; }
  .out {
    background: #fbfcfe; border: 1px solid var(--line); border-radius: 9px;
    padding: 12px; min-height: 96px; white-space: pre-wrap; word-break: break-word;
  }
  .meta { display: flex; flex-wrap: wrap; gap: 16px; color: var(--muted); font-size: 13px; }
  .task { display: flex; gap: 10px; align-items: flex-start; padding: 9px 0; border-top: 1px solid var(--line); }
  .task:first-of-type { border-top: 0; }
  .task p { margin: 0; flex: 1; word-break: break-word; }
  .task small { color: var(--muted); display: block; font-size: 12px; }
  .empty { color: var(--muted); font-size: 13px; }
  footer { padding: 0 28px 28px; color: var(--muted); font-size: 12px; text-align: center; }
  code { background: #eef1f6; border-radius: 5px; padding: 1px 6px; font-size: 12px; }
</style>
</head>
<body>
<header>
  <h1>FollowMe 云端服务<span>华为云部署实例</span></h1>
  <div class="pill" id="status"><span class="dot"></span><span id="status-text">正在检测…</span></div>
</header>
<main>
  <section class="card">
    <h2>云端对话</h2>
    <textarea id="prompt" rows="3" placeholder="例如：帮我把这张月度销售表的空行补齐，并说明每一处改动依据。"></textarea>
    <div class="row end">
      <span class="meta" id="quota"></span>
      <button id="send">发送</button>
    </div>
    <div class="out" id="reply">等待第一条消息。</div>
    <div class="meta">
      <span id="model">模型：—</span>
      <span id="latency">耗时：—</span>
      <span id="session">会话：—</span>
    </div>
  </section>
  <section class="card">
    <h2>跟进任务</h2>
    <div class="row">
      <input type="text" id="task-title" placeholder="新增一条跟进任务，例如：核对 3 月运费差异">
      <button id="add">添加</button>
    </div>
    <div id="tasks"><p class="empty">暂无任务。</p></div>
    <div class="meta" id="stats"></div>
  </section>
</main>
<footer>
  健康检查 <code>/healthz</code> · 接口概览 <code>/api/overview</code> · 版本 <span id="version">—</span>
</footer>
<script>
const $ = (id) => document.getElementById(id);
let sessionId = null;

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
  if (!stats) return;
  $("stats").textContent = `会话 ${stats.sessions} · 消息 ${stats.messages} · 待办 ${stats.tasks_open}`;
  $("quota").textContent = counters ? `请求 ${counters.requests}` : "";
}

async function send() {
  const message = $("prompt").value.trim();
  if (!message) return;
  const button = $("send");
  button.disabled = true;
  $("reply").textContent = "正在请求模型…";
  try {
    const body = { message };
    if (sessionId) body.session_id = sessionId;
    const data = await getJSON("/api/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    sessionId = data.session_id;
    $("reply").textContent = data.reply;
    $("model").textContent = "模型：" + data.model;
    $("latency").textContent = "耗时：" + data.latency_ms + " ms";
    $("session").textContent = "会话：" + sessionId.slice(0, 8);
    const usage = data.usage || {};
    if (usage.total_tokens) {
      $("quota").textContent = "本次 tokens " + usage.total_tokens;
    }
    loadOverview();
  } catch (error) {
    $("reply").textContent = "请求失败：" + error.message;
  } finally {
    button.disabled = false;
  }
}

async function loadTasks() {
  try {
    const data = await getJSON("/api/tasks?status=open");
    const box = $("tasks");
    if (!data.tasks.length) {
      box.innerHTML = '<p class="empty">暂无任务。</p>';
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
