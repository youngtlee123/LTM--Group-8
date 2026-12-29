"use strict";

const $ = (selector) => document.querySelector(selector);
let token = null;   // chỉ giữ trong bộ nhớ: tải lại trang là phải đăng nhập lại
let socket = null;
let watching = null;   // id đợt đang xem
const ERROR_MS = 10000;   // dòng báo lỗi tự ẩn sau 10 s
const REFRESH_MS = 10000;   // chu kỳ cập nhật trạng thái máy chủ mẫu và danh sách đợt
const STATUS_TEXT = { running: "đang chạy", done: "xong", error: "lỗi", cancelled: "đã hủy", timeout: "quá 5 phút" };
let points = { latency: [], rate: [] };

function showError(element, message) {
  element.textContent = message;
  clearTimeout(element.timer);
  if (message) element.timer = setTimeout(() => showError(element, ""), ERROR_MS);
}

function clearErrors() {
  document.querySelectorAll(".error").forEach((element) => showError(element, ""));
}

// Token hết hạn: quên token, đóng WebSocket và hiện lại ô đăng nhập (đợt đang chạy vẫn chạy trên máy chủ)
function endSession() {
  token = null;
  closeSocket();
  clearErrors();
  $("#app").hidden = true;
  $("#cancel").hidden = true;
  $("#login").hidden = false;
  $("#login .error").textContent = "Phiên đã hết hạn, hãy đăng nhập lại.";
}

function closeSocket() {
  if (socket) { socket.onmessage = socket.onclose = null; socket.close(); socket = null; }
}

async function api(path, body) {
  const headers = {};
  const used = token;
  if (used) headers.Authorization = `Bearer ${used}`;
  if (body) headers["Content-Type"] = "application/json";
  const res = await fetch(path, { method: body ? "POST" : "GET", headers, body: body && JSON.stringify(body) });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && used && used === token) endSession();
  if (!res.ok) {
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
    throw new Error(detail || `Lỗi HTTP ${res.status}`);
  }
  return data;
}

async function showHealth() {
  try {
    const h = await api("/api/health");
    $("#health").textContent =
      `Máy chủ mẫu: ${h.target_alive ? "đang chạy" : "không phản hồi"}. AI: ${h.ai === "llm" ? "Gemini" : "dự phòng"}.`;
  } catch {
    $("#health").textContent = "Không hỏi được trạng thái dashboard.";
  }
}

// ---------- biểu đồ ----------
function draw(canvas, rows, xLabel) {
  const ratio = window.devicePixelRatio || 1;
  const width = canvas.clientWidth, height = 220;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const g = canvas.getContext("2d");
  g.scale(ratio, ratio);
  const css = getComputedStyle(document.documentElement);
  const color = (name) => css.getPropertyValue(name).trim();
  g.font = "12px system-ui, sans-serif";
  g.fillStyle = color("--muted");
  if (!rows.length) {
    g.fillText("Chưa có số liệu", 8, 20);
    return;
  }
  const max = Math.max(1e-3, ...rows.flatMap((r) => [r.a, r.b]).filter((v) => v != null)) * 1.1;
  const first = rows[0].x, span = rows[rows.length - 1].x - first || 1;
  const px = (x) => 48 + ((x - first) / span) * (width - 60);
  const py = (y) => height - 24 - (y / max) * (height - 36);
  g.strokeStyle = color("--line");
  for (let i = 0; i <= 4; i++) {
    const value = (max * i) / 4;
    g.beginPath(); g.moveTo(48, py(value)); g.lineTo(width - 12, py(value)); g.stroke();
    g.fillText(value >= 100 ? value.toFixed(0) : value.toFixed(1), 4, py(value) + 4);
  }
  g.fillText(`${first} ${xLabel}`, 48, height - 6);
  g.textAlign = "right";
  g.fillText(`${rows[rows.length - 1].x} ${xLabel}`, width - 12, height - 6);
  for (const [key, name] of [["a", "--a"], ["b", "--b"]]) {
    g.strokeStyle = g.fillStyle = color(name);
    g.lineWidth = 2;
    g.beginPath();
    let drawing = false;
    for (const row of rows) {
      if (row[key] == null) { drawing = false; continue; }
      g[drawing ? "lineTo" : "moveTo"](px(row.x), py(row[key]));
      drawing = true;
    }
    g.stroke();
    for (const row of rows) {
      if (row[key] != null) g.fillRect(px(row.x) - 2, py(row[key]) - 2, 4, 4);
    }
  }
}

let xLabel = "s";
function redraw() {
  draw($("#latency"), points.latency, xLabel);
  draw($("#rate"), points.rate, xLabel);
}

function setupCharts(kind) {
  points = { latency: [], rate: [] };
  xLabel = kind === "ramp" ? "kết nối" : "s";
  $("#charts").hidden = kind === "fuzz";
  if (kind === "fuzz") {
    $("#result").replaceChildren();
    return;
  }
  const titles = {
    load: ["Độ trễ phát tán (ms)", "Thông lượng (mỗi giây)", "tin được ACK", "tin được phát tán"],
    udp: ["RTT (ms)", "Thông lượng (gói mỗi giây)", "gói gửi", "gói nhận"],
    ramp: ["Bắt tay TLS (ms)", "CPU máy chủ (%, 100 = một lõi)", "trung bình", "đỉnh"],
  }[kind];
  ["#latency-title", "#rate-title", "#rate-a", "#rate-b"].forEach((id, i) => { $(id).textContent = titles[i]; });
  $("#result").replaceChildren();
  redraw();
}

function addRow(cells, tag = "td") {
  const tr = $("#result").insertRow();
  for (const value of cells) {
    const cell = document.createElement(tag);
    cell.textContent = value;
    tr.append(cell);
  }
}

// ---------- sự kiện của một đợt ----------
function onSample(kind, s) {
  const [a, b] = kind === "udp" ? ["sent_per_s", "received_per_s"] : ["acked_per_s", "delivered_per_s"];
  points.latency.push({ x: s.t, a: s.p50, b: s.p95 });
  points.rate.push({ x: s.t, a: s[a], b: s[b] });
  redraw();
}

function onStep(s) {
  const server = s.server || {};
  points.latency.push({ x: s.connections, a: s.connect_ms.p50, b: s.connect_ms.p95 });
  points.rate.push({ x: s.connections, a: server.cpu_avg_percent ?? null, b: server.cpu_peak_percent ?? null });
  redraw();
  if (!$("#result").rows.length) {
    addRow(["Kết nối", "Thành công", "p95 bắt tay (ms)", "CPU TB (%)", "RAM đỉnh (MB)"], "th");
  }
  addRow([s.connections, `${(s.success_rate * 100).toFixed(1)}%`, s.connect_ms.p95,
          server.cpu_avg_percent ?? "không đo", server.rss_max_mb ?? "không đo"]);
}

function onCase(c) {
  if (!$("#result").rows.length) addRow(["Ca", "Nhóm", "Kỳ vọng", "Phản ứng", "Đánh giá"], "th");
  addRow([c.name, c.group, c.expected, c.reaction, c.ok ? "Đạt" : "LỖI"]);
  if (!c.ok) $("#result").rows[$("#result").rows.length - 1].className = "fail";
}

const SOURCES = { fixed: "bộ ca cố định", llm: "AI (Gemini)", fallback: "ca dự phòng (không gọi được AI)" };

const RESULT_FIELDS = {
  fuzz: (r) => [["Số ca", r.cases], ["Số lỗi", r.bugs], ["Nguồn ca", SOURCES[r.source]]],
  load: (r) => [["Kết nối", r.connected], ["Tin được ACK", `${r.acked}/${r.sent}`],
    ["Tỷ lệ giao tin", `${(r.delivery_rate * 100).toFixed(2)}%`], ["Tin/s", r.throughput_msgs_per_s],
    ["p50 / p95 / p99 (ms)", [r.broadcast_latency_ms.p50, r.broadcast_latency_ms.p95, r.broadcast_latency_ms.p99].join(" / ")],
    ["Lỗi kết nối", JSON.stringify(r.connect_failures)], ["Lỗi máy chủ", JSON.stringify(r.server_errors)]],
  udp: (r) => [["Gói nhận", `${r.received}/${r.sent}`], ["Mất gói", `${(r.loss_rate * 100).toFixed(2)}%`],
    ["Gói trùng", r.duplicates], ["Sai thứ tự", r.out_of_order], ["Gói/s", r.throughput_pkts_per_s],
    ["p50 / p95 / p99 (ms)", [r.rtt_ms.p50, r.rtt_ms.p95, r.rtt_ms.p99].join(" / ")]],
  ramp: (r) => [["Tối đa ổn định", r.max_ok_connections], ["Dừng ở", r.stopped_at ?? "không chạm ngưỡng"],
    ["Lý do", r.limit_reason || "không có"]],
};

function watch(id, kind) {
  closeSocket();
  setupCharts(kind);
  watching = id;
  $("#cancel").hidden = true;
  showError($("#cancel-error"), "");
  $("#status").textContent = `Đợt ${id} (${kind}): đang chạy…`;
  socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/runs/${id}`);
  let finished = false;
  socket.onopen = () => socket.send(JSON.stringify({ token }));   // token không nằm trên URL
  socket.onmessage = (message) => {
    const event = JSON.parse(message.data);
    if (event.type === "progress") $("#status").textContent = `Đợt ${id}: ${event.message}`;
    else if (event.type === "sample") onSample(kind, event);
    else if (event.type === "step") onStep(event);
    else if (event.type === "case") onCase(event);
    else if (event.type === "done") {
      finished = true;
      $("#cancel").hidden = true;
      $("#status").textContent = event.status === "error" ? `Đợt ${id} lỗi: ${event.error}`
        : `Đợt ${id} (${kind}): ${STATUS_TEXT[event.status]}.`;
      if (event.result) RESULT_FIELDS[kind](event.result).forEach((row) => addRow(row));
      showHistory();
    }
  };
  socket.onclose = (closed) => {
    if (closed.code === 4401) return endSession();
    if (!finished) $("#status").textContent = `Mất kết nối tới đợt ${id}. Bấm vào đợt đó để xem lại.`;
  };
}

async function showHistory() {
  const runs = await api("/api/runs");
  const current = runs.find((run) => run.id === watching);
  $("#cancel").hidden = !current || current.status !== "running";
  $("#history").replaceChildren(...runs.map((run) => {
    const li = document.createElement("li"), button = document.createElement("button");
    button.type = "button";
    button.textContent = `Đợt ${run.id}: ${run.kind}, ${STATUS_TEXT[run.status]}`;
    button.onclick = () => watch(run.id, run.kind);
    li.append(button);
    return li;
  }));
}

// ---------- biểu mẫu ----------
function showFields() {
  const kind = $("#run").elements.kind.value;
  document.querySelectorAll("[data-for]").forEach((label) => {
    const visible = label.dataset.for.split(" ").includes(kind);
    label.hidden = !visible;
    label.querySelector("input").disabled = !visible;
  });
}

function onSubmit(selector, action) {
  const form = $(selector);
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button"), error = form.querySelector(".error");
    button.disabled = true;
    showError(error, "");
    try {
      await action(form.elements);
    } catch (problem) {
      showError(error, problem.message);
    }
    button.disabled = false;
  });
}

onSubmit("#login", async (f) => {
  token = (await api("/api/login", { username: f.username.value, password: f.password.value })).token;
  f.password.value = "";
  $("#login").hidden = true;
  $("#app").hidden = false;
  redraw();
  await showHistory();
});

onSubmit("#run", async (f) => {
  const kind = f.kind.value;
  const body = { kind };
  if (kind === "fuzz") {
    body.use_ai = f.use_ai.checked;
  } else if (kind === "ramp") {
    body.steps = f.steps.value.split(",").filter((s) => s.trim()).map(Number);
  } else {
    const names = kind === "load" ? ["clients", "rooms", "messages"] : ["clients", "packets"];
    names.forEach((name) => { body[name] = Number(f[name].value); });
    body.interval = Number(f[`${kind}_interval`].value);
  }
  const { id } = await api("/api/runs", body);
  watch(id, kind);
  await showHistory();
});

$("#cancel").addEventListener("click", async () => {
  const button = $("#cancel");
  button.disabled = true;
  try {
    await api(`/api/runs/${watching}/cancel`, {});
  } catch (problem) {
    if (token) showError($("#cancel-error"), problem.message);
  }
  button.disabled = false;
});

async function refresh() {
  if (!document.hidden) {
    await showHealth();
    // Gọi API cần đăng nhập nên cũng phát hiện được phiên hết hạn
    if (token) await showHistory().catch(() => {});
  }
  setTimeout(refresh, REFRESH_MS);   // hẹn lần sau khi lần này xong, không chồng yêu cầu
}

// Sửa biểu mẫu là xóa dòng lỗi cũ
document.querySelectorAll("form").forEach((form) => form.addEventListener("input", clearErrors));
$("#run").elements.kind.addEventListener("change", showFields);
window.addEventListener("resize", redraw);
showFields();
refresh();
