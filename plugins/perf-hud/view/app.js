// Floating Performance HUD talking to host workbench over JSON-RPC 2.0 postMessage.
const waiting = new Map();
let nextId = 1;

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    const timeout = setTimeout(() => {
      waiting.delete(id);
      reject(new Error("Request timed out"));
    }, 12000);
    waiting.set(id, { resolve, reject, timeout });
    window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*");
  });
}

window.addEventListener("message", event => {
  const message = event.data;
  if (event.source !== window.parent || !message || message.jsonrpc !== "2.0") return;
  if (message.method === "ui/themeChanged") applyTheme(message.params);
  if (message.method === "ui/visibilityChanged") {
    const next = !message.params || message.params.visible !== false;
    const woke = !visible && next;
    visible = next;
    if (woke) refresh(false);
  }
  const pending = waiting.get(message.id);
  if (!pending) return;
  clearTimeout(pending.timeout);
  waiting.delete(message.id);
  if (message.error) pending.reject(new Error(message.error.message || "request failed"));
  else pending.resolve(message.result);
});

const CPU_WARN_PCT = 80;
const MEM_AVAILABLE_WARN_PCT = 25;

const STRINGS = {
  "zh-CN": {
    loading: "正在采集性能数据…",
    expand: "展开指标", collapse: "收起指标", idle: "静止",
    refresh: "立即刷新", interval: "刷新间隔",
    resources: "资源压力", peaks: "当前 / 60 秒峰值", wait: "等待",
    rates: "读/写", free: "磁盘可用", frame: "最长帧",
    ioLevels: (now, peak) => `I/O 停顿 · 当前 ${now} / 60 秒峰值 ${peak}`,
    ioHot: (duration, ago) => `60s超线 ${duration} · ${ago ? ago + "前" : "正在越线"}`,
    ioQuiet: "60s无越线",
    ioTip: "近 60 秒内 I/O 停顿 ≥ 5% 或读写延迟 ≥ 20 ms 的累计时间，重叠只计一次。",
    flushTip: (peak, count) => `整盘同步刷盘的平均延迟，与普通读写延迟分开统计。近 60 秒峰值 ${peak}，共 ${count} 次。`,
    labels: ["I/O 停顿", "内存停顿", "CPU 等待", "最忙单核", "磁盘延迟", "换入 + 换出"],
    tips: [
      "所有活跃任务同时等待 I/O 的时间占比，达到 5% 时标黄",
      "有任务因内存压力停顿的时间占比，达到 2% 时标黄",
      "有任务等待 CPU 调度的时间占比，达到 10% 时标黄",
      "采样期间使用率最高的逻辑核，达到 90% 时标黄",
      "数据盘已完成读写请求的平均耗时，含排队。达到 20 ms 时标黄，无请求时显示短横线",
      "每秒换入与换出的内存总量，连续 2 秒达到 10 MiB/s 时标黄",
    ],
    appTip: "应用内有任务等待 I/O、内存或 CPU 的时间占比。多个进程组取各项最大值。等待时间不等于应用导致的阻塞。",
    p95Tip: "近 2 秒连续重绘的帧间隔第 95 百分位。超过目标帧间隔的两倍时标黄。静止、按需刷新或样本不足时不计。",
    frameTip: "近 60 秒采到的最长连续重绘帧间隔，排除静止时间",
    otherTip: "后台进程每 2 秒更新一次",
    appsTitle: "应用",
    otherTitle: "后台进程",
    noApps: "暂无运行中的桌面应用",
    noOther: "无明显后台负载",
    mem: "内存",
    cpuTip: `CPU 使用率达到 ${CPU_WARN_PCT}% 时标黄`,
    memTip: (size, pct) => `可用内存 ${size}（${pct}%），低于 ${MEM_AVAILABLE_WARN_PCT}% 时标黄`,
    loadTip: (minutes, cores) => `${minutes} 分钟平均负载，达到虚拟机核数（${cores}）时标黄`,
    cores: n => `${n} 核`,
    peak: p => `5s峰 ${p}`,
    fpsTip: {
      idle: "画面静止（按需重绘待机）",
      demand: "按需稀疏刷新（打字/流式输出等，非卡顿）",
      ok: "连续流畅渲染",
      warn: "高负载低帧率（真实掉帧）",
    },
    failed: msg => `采集失败：${msg}`,
    reloadHint: "提示：若刚复制插件，请在插件详情页「关闭再开启」本插件，或点击「重新加载插件」以启动后台服务。",
  },
  "zh-TW": {
    loading: "正在擷取效能資料…",
    expand: "展開指標", collapse: "收合指標", idle: "靜止",
    refresh: "立即重新整理", interval: "更新間隔",
    resources: "資源壓力", peaks: "目前 / 60 秒峰值", wait: "等待",
    rates: "讀/寫", free: "磁碟可用", frame: "最長幀",
    ioLevels: (now, peak) => `I/O 停頓 · 目前 ${now} / 60 秒峰值 ${peak}`,
    ioHot: (duration, ago) => `60s超線 ${duration} · ${ago ? ago + "前" : "正在越線"}`,
    ioQuiet: "60s無越線",
    ioTip: "近 60 秒內 I/O 停頓 ≥ 5% 或讀寫延遲 ≥ 20 ms 的累計時間，重疊只計一次。",
    flushTip: (peak, count) => `整顆磁碟同步寫入的平均延遲，與一般讀寫延遲分開統計。近 60 秒峰值 ${peak}，共 ${count} 次。`,
    labels: ["I/O 停頓", "記憶體停頓", "CPU 等待", "最忙單核", "磁碟延遲", "換入 + 換出"],
    tips: [
      "所有活躍工作同時等待 I/O 的時間佔比，達到 5% 時標黃",
      "有工作因記憶體壓力停頓的時間佔比，達到 2% 時標黃",
      "有工作等待 CPU 排程的時間佔比，達到 10% 時標黃",
      "取樣期間使用率最高的邏輯核心，達到 90% 時標黃",
      "資料磁碟已完成讀寫要求的平均耗時，含排隊。達到 20 ms 時標黃，無要求時顯示短橫線",
      "每秒換入與換出的記憶體總量，連續 2 秒達到 10 MiB/s 時標黃",
    ],
    appTip: "應用程式內有工作等待 I/O、記憶體或 CPU 的時間佔比。多個處理程序群組取各項最大值。",
    p95Tip: "近 2 秒連續重繪幀間隔的第 95 百分位。超過目標幀間隔兩倍時標黃。靜止、按需更新或樣本不足時不計。",
    frameTip: "近 60 秒取樣的最長連續重繪幀間隔，排除靜止時間",
    otherTip: "背景程序每 2 秒更新一次",
    appsTitle: "應用程式",
    otherTitle: "背景程序",
    noApps: "目前沒有執行中的桌面應用",
    noOther: "無明顯背景負載",
    mem: "記憶體",
    cpuTip: `CPU 使用率達到 ${CPU_WARN_PCT}% 時標黃`,
    memTip: (size, pct) => `可用記憶體 ${size}（${pct}%），低於 ${MEM_AVAILABLE_WARN_PCT}% 時標黃`,
    loadTip: (minutes, cores) => `${minutes} 分鐘平均負載，達到虛擬機核心數（${cores}）時標黃`,
    cores: n => `${n} 核`,
    peak: p => `5s峰 ${p}`,
    fpsTip: {
      idle: "畫面靜止（按需重繪待機）",
      demand: "按需稀疏更新（打字/串流輸出等，非卡頓）",
      ok: "連續流暢渲染",
      warn: "高負載低幀率（真實掉幀）",
    },
    failed: msg => `擷取失敗：${msg}`,
    reloadHint: "提示：若剛複製外掛，請在外掛詳情頁「關閉再開啟」本外掛，或點擊「重新載入外掛」以啟動背景服務。",
  },
  en: {
    loading: "Collecting telemetry…",
    expand: "Expand metrics", collapse: "Collapse metrics", idle: "Idle",
    refresh: "Refresh now", interval: "Refresh interval",
    resources: "Resource pressure", peaks: "Now / 60s peak", wait: "Wait",
    rates: "R/W", free: "Free", frame: "Max gap",
    ioLevels: (now, peak) => `I/O stall · Now ${now} / 60s peak ${peak}`,
    ioHot: (duration, ago) => `Hot ${duration}/60s · ${ago ? ago + " ago" : "now"}`,
    ioQuiet: "No spikes in 60s",
    ioTip: "Time in the last 60s with I/O stall ≥ 5% or read/write latency ≥ 20 ms. Overlap counts once.",
    flushTip: (peak, count) => `Mean whole-disk sync flush latency, separate from read/write latency. 60s peak ${peak} · ${count} ${count === 1 ? "flush" : "flushes"}.`,
    labels: ["I/O stall", "Memory stall", "CPU wait", "Busiest core", "Disk latency", "Swap in + out"],
    tips: [
      "All active tasks stalled on I/O. Yellow at 5% of the sample interval.",
      "At least one task stalled on memory. Yellow at 2%.",
      "At least one runnable task waiting for CPU time. Yellow at 10%.",
      "Highest utilization of a logical CPU. Yellow at 90%.",
      "Mean completed disk request latency including queue time. Yellow at 20 ms. A dash means no data.",
      "Combined swap traffic. Yellow after 2 seconds at 10 MiB/s or higher.",
    ],
    appTip: "Time with a task in this app waiting for I/O, memory or CPU. Maximum across its groups. This measures stalls experienced by the app.",
    p95Tip: "95th percentile of active repaint gaps over 2 seconds. Yellow above twice the target interval. Excludes idle, sparse or insufficient samples.",
    frameTip: "Longest sampled active repaint interval in the last 60 seconds, excluding idle gaps.",
    otherTip: "Background processes refresh every 2 seconds.",
    appsTitle: "Apps",
    otherTitle: "Background Processes",
    noApps: "No active desktop apps",
    noOther: "Low background activity",
    mem: "Mem",
    cpuTip: `Yellow at ${CPU_WARN_PCT}% CPU usage or higher`,
    memTip: (size, pct) => `Available memory ${size} (${pct}%). Yellow below ${MEM_AVAILABLE_WARN_PCT}%.`,
    loadTip: (minutes, cores) => `${minutes}-minute load average. Yellow at or above the VM's ${cores} logical CPUs.`,
    cores: n => `${n}C`,
    peak: p => `5s peak ${p}`,
    fpsTip: {
      idle: "Static screen (idle)",
      demand: "On-demand sparse updates (typing/streaming, not lag)",
      ok: "Smooth continuous rendering",
      warn: "Low FPS under heavy render load",
    },
    failed: msg => `Telemetry error: ${msg}`,
    reloadHint: "Tip: Toggle this plugin off and back on (or click Reload plugins) to start its background service.",
  },
};

let visible = true;
let isFloating = true;
let density = "compact";
let intervalMs = 1000;
let pollTimer = null;
let inFlight = false;
let lastHeight = 0;
let text = STRINGS["zh-CN"];
const cpuHistory = [];
const MAX_SAMPLES = 28;

const el = id => document.getElementById(id);

function pickStrings(locale) {
  const code = String(locale || "").toLowerCase();
  if (code === "zh-tw" || code === "zh-hk" || code === "zh-hant") return STRINGS["zh-TW"];
  if (code.startsWith("zh")) return STRINGS["zh-CN"];
  return STRINGS.en;
}

function labelButton(button, label) {
  button.title = label;
  button.setAttribute("aria-label", label);
}

function applyLocale(locale) {
  text = pickStrings(locale);
  el("resource-grid").replaceChildren();
  cells = null;
  labelButton(el("refresh-btn"), text.refresh);
  el("rate-group").setAttribute("aria-label", text.interval);
  put(el("c-mem-label"), text.mem);
  el("mem-label").textContent = text.mem;
  el("label-apps").textContent = text.appsTitle;
  el("label-other").textContent = text.otherTitle;
  el("label-other").title = text.otherTip;
  el("resource-label").textContent = text.resources;
  el("peak-label").textContent = text.peaks;
  el("free-label").textContent = text.free;
  el("frame-label").textContent = text.frame;
  el("io-recency").title = text.ioTip;
}

function applyTheme(theme) {
  document.documentElement.dataset.scheme = theme && theme.scheme === "dark" ? "dark" : "light";
}

function barTone(pct) {
  if (pct >= CPU_WARN_PCT) return "high";
  if (pct >= 50) return "warn";
  return "ok";
}

function fpsTone(fps, fpsActive, targetHz, fpsState) {
  if (fpsState === "idle" || fpsState === "demand" || fpsState === "ok" || fpsState === "warn") {
    return fpsState;
  }
  if (!fpsActive || fps === null || fps <= 0) return "idle";
  if (targetHz >= 60 && fps < 30) return "warn";
  return "ok";
}

function formatFps(fps, fpsActive, hz) {
  const val = fpsActive && fps !== null ? String(fps) : "-";
  return hz > 0 ? `${val}/${hz}` : val;
}

function fmtBytes(bytes) {
  const b = Math.max(0, Number(bytes) || 0);
  if (b >= 1073741824) return (b / 1073741824).toFixed(b >= 10737418240 ? 1 : 2) + "G";
  return Math.round(b / 1048576) + "M";
}

function syncHeight() {
  if (!isFloating) return;
  requestAnimationFrame(() => {
    const h = Math.ceil(el("hud").getBoundingClientRect().height);
    if (h > 50 && Math.abs(h - lastHeight) >= 2) {
      lastHeight = h;
      request("ui/resize", { height: Math.min(720, Math.max(100, h)) }).catch(() => {});
    }
  });
}

function saveState() {
  request("ui/setState", { state: { showDetails: density === "full", intervalMs } }).catch(() => {});
}

function setDensity(next, persist) {
  density = next === "compact" ? "compact" : "full";
  document.documentElement.dataset.density = density;
  el("full-view").hidden = density === "compact";
  el("compact-view").hidden = density !== "compact";
  const toggle = el("density-btn");
  toggle.setAttribute("aria-expanded", String(density === "full"));
  labelButton(toggle, density === "full" ? text.collapse : text.expand);
  syncHeight();
  if (currentData) renderDetails(currentData);
  if (persist) saveState();
}

function setIntervalMs(ms, persist) {
  intervalMs = [500, 1000, 2000].includes(ms) ? ms : 1000;
  document.querySelectorAll(".rate-btn").forEach(btn => {
    btn.setAttribute("aria-pressed", String(Number(btn.dataset.ms) === intervalMs));
  });
  if (pollTimer) clearInterval(pollTimer);
  pollTimer = setInterval(() => refresh(false), intervalMs);
  if (persist) saveState();
}

function renderSparkline(samples, tone) {
  const wrap = el("spark").parentElement;
  wrap.dataset.tone = tone;
  const w = 112;
  const h = 42;
  const padTop = 4;
  const padBottom = 3;
  const usable = h - padTop - padBottom;
  const pts = samples.length >= 2 ? samples : [samples[0] || 0, samples[0] || 0];
  const step = w / (MAX_SAMPLES - 1);
  const startX = w - (pts.length - 1) * step;
  const coords = pts.map((v, i) => [
    startX + i * step,
    padTop + usable * (1 - Math.max(0, Math.min(100, v)) / 100),
  ]);
  let d = `M${coords[0][0].toFixed(1)},${coords[0][1].toFixed(1)}`;
  for (let i = 1; i < coords.length; i++) {
    d += ` L${coords[i][0].toFixed(1)},${coords[i][1].toFixed(1)}`;
  }
  const last = coords[coords.length - 1];
  el("spark-line").setAttribute("d", d);
  el("spark-area").setAttribute("d", `${d} L${last[0].toFixed(1)},${h} L${coords[0][0].toFixed(1)},${h} Z`);
  el("spark-dot").setAttribute("cx", last[0].toFixed(1));
  el("spark-dot").setAttribute("cy", last[1].toFixed(1));
}

function setReading(id, value, warn, tip) {
  const node = typeof id === "string" ? el(id) : id;
  if (node.textContent !== value) node.textContent = value;
  node.classList.toggle("metric-warn", warn);
  if (node.title !== tip) node.title = tip;
}

// Don't round a value just below the threshold up to the threshold.
function formatPercent(value, digits, threshold) {
  const rounded = value.toFixed(digits);
  return value < threshold && Number(rounded) === threshold ? `<${threshold}` : rounded;
}

function renderSystem(data) {
  const cpu = data.cpu_percent;
  const validCpu = Number.isFinite(cpu) && cpu >= 0 && cpu <= 100;
  const cpuWarn = validCpu && cpu >= CPU_WARN_PCT;
  const cpuText = validCpu ? `${formatPercent(cpu, 0, CPU_WARN_PCT)}%` : "--";
  const tone = cpuWarn ? "warn" : "ok";
  for (const id of ["cpu-pct", "c-cpu"]) {
    setReading(id, cpuText, cpuWarn, text.cpuTip);
  }
  el("cpu-dot").dataset.tone = tone;
  cpuHistory.push(validCpu ? cpu : 0);
  if (cpuHistory.length > MAX_SAMPLES) cpuHistory.shift();
  if (density === "full") renderSparkline(cpuHistory, tone);

  // Linux MemAvailable includes reclaimable cache. A real zero is a warning.
  const mem = data.memory || {};
  const total = mem.total_bytes;
  const available = mem.available_bytes ?? (Number.isFinite(mem.used_bytes) ? total - mem.used_bytes : NaN);
  const validTotal = Number.isFinite(total) && total > 0;
  const validMem = validTotal && Number.isFinite(available) && available >= 0 && available <= total;
  const availablePct = validMem ? 100 * available / total : null;
  const memWarn = validMem && availablePct < MEM_AVAILABLE_WARN_PCT;
  const memTip = validMem
    ? text.memTip(fmtBytes(available), formatPercent(availablePct, 1, MEM_AVAILABLE_WARN_PCT))
    : "";
  const usedText = validMem ? fmtBytes(total - available) : "--";
  el("mem-total").textContent = validTotal ? fmtBytes(total) : "--";
  setReading("mem-used", usedText, memWarn, memTip);
  const usedPct = validMem ? Math.round(100 - availablePct) : null;
  const compactMem = memWarn && usedPct === 75 ? ">75%" : usedPct + "%";
  setReading("c-mem", validMem ? compactMem : "--", memWarn,
    validMem ? `${usedText} / ${fmtBytes(total)} · ${memTip}` : "");
  const ioNow = metricReading(data.resources, 0);
  const levels = text.ioLevels(ioNow, metricReading(data.peaks_60s, 0));
  setReading("c-io", ioNow, metricHot(data.resources, 0),
    `${levels}\n${text.tips[0]}\n${ioRecency(data.io_window_60s)} · ${text.ioTip}`);

  const cores = data.processors;
  const validCores = Number.isInteger(cores) && cores > 0;
  el("cpu-cores").textContent = validCores ? text.cores(cores) : "--";
  for (const [id, minutes] of [["load-1m", 1], ["load-5m", 5]]) {
    const load = data.load?.[`${minutes}m`];
    const valid = Number.isFinite(load) && load >= 0;
    setReading(id, valid ? load.toFixed(2) : "--", valid && validCores && load >= cores,
      validCores ? text.loadTip(minutes, cores) : "");
  }
}

// System I/O is PSI "full". Per-app I/O, CPU and memory use "some".
const METRICS = [
  ["io_pct", 5, "%"], ["memory_pct", 2, "%"], ["cpu_pct", 10, "%"],
  ["core_pct", 90, "%"], ["await_ms", 20, "ms"], ["swap_mib_s", 10, "MiB/s"],
];
const measured = value => Number.isFinite(value) && value >= 0;

function shortNumber(value) {
  if (!measured(value)) return "—";
  if (value >= 100) return String(Math.round(value));
  return String(Number(value.toFixed(1)));
}

function reading(value, unit) {
  return measured(value) ? shortNumber(value) + unit : "—";
}

function metricHot(values, index) {
  const [key, threshold] = METRICS[index];
  return measured(values?.[key]) && (key === "swap_mib_s" ? values.swap_hot === true : values[key] >= threshold);
}

function metricReading(values, i) {
  const [key, threshold, unit] = METRICS[i];
  const value = values?.[key];
  if (!measured(value)) return "—";
  const rounded = shortNumber(value);
  const prefix = value < threshold && Number(rounded) === threshold ? "<" : "";
  return prefix + rounded + (unit === "%" ? unit : "");
}

function ioRecency(io) {
  if (!measured(io?.either_hot_s)) return "—";
  if (!io.current_hot && io.either_hot_s === 0) return text.ioQuiet;
  return text.ioHot(reading(io.either_hot_s, "s"), io.current_hot ? null : reading(io.last_hot_ago_s, "s"));
}

function put(node, value) {
  if (node.textContent !== value) node.textContent = value;
}

function add(parent, tag, css = "") {
  const node = document.createElement(tag);
  if (css) node.className = css;
  parent.append(node);
  return node;
}

function updateMetric(node, values, i, tip) {
  setReading(node, metricReading(values, i), metricHot(values, i), tip);
}

function createStalls(parent) {
  const labels = ["I/O", "MEM", "CPU"];
  const icon = el("wait-icon").content.firstElementChild.cloneNode(true);
  icon.setAttribute("aria-label", text.wait);
  parent.title = text.appTip;
  parent.append(icon);
  return labels.map(label => {
    const cell = add(parent, "span");
    cell.append(label + " ");
    return add(cell, "b");
  });
}

let currentData;
let cells;


function renderResources(data) {
  const values = data.resources;
  cells ??= METRICS.map((_, i) => {
    const cell = add(el("resource-grid"), "div");
    cell.title = text.tips[i];
    const unit = METRICS[i][2];
    put(add(cell, "span", "resource-label"), text.labels[i] + (unit === "%" ? "" : " · " + unit));
    return {now: add(cell, "span", "resource-value"), peak: add(cell, "span", "peak-value")};
  });
  cells.forEach((cell, i) => {
    updateMetric(cell.now, values, i, text.tips[i]);
    put(cell.peak, " / " + metricReading(data.peaks_60s, i));
    cell.peak.classList.toggle("peak-hot", metricHot(data.peaks_60s, i));
  });
  const disk = data.disk;
  const free = measured(disk?.free_bytes) && disk.total_bytes > 0 && disk.free_bytes <= disk.total_bytes
    ? disk.free_bytes * 100 / disk.total_bytes : null;
  setReading("disk-free", reading(free, "%"), free !== null && free < 15,
    free !== null ? text.free + " " + fmtBytes(disk.free_bytes) + " / " + fmtBytes(disk.total_bytes) + " · <15%" : "");
  put(el("rates"), text.rates + " " + shortNumber(values?.read_mib_s) + "/" + shortNumber(values?.write_mib_s) + " MiB/s");
  const io = data.io_window_60s;
  put(el("io-recency"), ioRecency(io));
  const flushPeak = reading(io?.flush_peak_ms ?? data.peaks_60s?.flush_ms, "ms");
  const count = measured(io?.flush_count_60s) ? io.flush_count_60s : "—";
  setReading("flush", "Flush " + reading(io?.flush_ms ?? values?.flush_ms, "ms"), false, text.flushTip(flushPeak, count));
  setReading("frame-max", reading(data.peaks_60s?.frame_ms, "ms"), false, text.frameTip);
  el("frame-max").classList.toggle("peak-hot", data.peaks_60s?.frame_hot === true);
}

function createApp(parent, compact) {
  const root = add(parent, compact ? "span" : "div", compact ? "c-app" : "app-row");
  if (compact) {
    return {root, name: add(root, "b"), fps: add(root, "span", "c-fps")};
  }
  const top = add(root, "div", "app-top");
  const ident = add(top, "div", "app-ident");
  const nums = add(top, "div", "app-nums");
  const bar = add(root, "div", "bar-row");
  const timing = add(root, "div", "pressure-row");
  const stalls = createStalls(timing);
  const gap = add(timing, "span");
  gap.append("P95 ");
  return {
    root, name: add(ident, "span", "app-name"), res: add(ident, "span", "app-res"),
    fps: add(nums, "span", "fps-badge"), cpu: add(nums, "span", "cpu-num"), mem: add(nums, "span", "mem-num"),
    fill: add(add(bar, "div", "bar"), "i"), split: add(bar, "span", "render-split"),
    peak: add(bar, "span", "peak-note"), stalls, gap: add(gap, "b"),
  };
}

function updateApp(row, app) {
  const active = app.fps_active ?? (Number(app.fps) > 0);
  const fps = active && app.fps != null ? Math.max(0, Math.round(Number(app.fps) || 0)) : null;
  const hz = Math.round(Number(app.target_hz) || 0);
  const cpu = Number(app.cpu_percent) || 0;
  const mem = fmtBytes(app.memory_bytes);
  const tone = fpsTone(fps, active, hz, app.fps_state);
  let tip = text.fpsTip[tone];
  if (tone === "warn" && (app.vnc_core_percent != null || app.gpu_core_percent != null)) {
    tip += ` (VNC ${Math.round(app.vnc_core_percent || 0)}% · GPU ${Math.round(app.gpu_core_percent || 0)}%)`;
  }
  put(row.name, app.name);
  const label = row.fill ? formatFps(fps, active, hz) : (fps === null ? text.idle : fps + " FPS");
  put(row.fps, label);
  if (row.fps.dataset.tone !== tone) row.fps.dataset.tone = tone;
  if (row.fps.title !== tip) row.fps.title = tip;
  if (!row.fill) return;
  put(row.res, app.width && app.height ? `${app.width}×${app.height}` : "");
  put(row.cpu, cpu.toFixed(1) + "%");
  put(row.mem, mem);
  row.fill.style.width = Math.max(1, Math.min(100, cpu)).toFixed(1) + "%";
  row.fill.dataset.tone = barTone(cpu);
  const gpu = Number(app.gpu_cpu_percent) || 0;
  const vnc = Number(app.vnc_cpu_percent) || 0;
  const split = [];
  if (app.has_gpu_proc || gpu >= 0.1) split.push("GPU " + gpu.toFixed(1) + "%");
  if (app.has_gpu_proc || vnc >= 0.1) split.push("VNC " + vnc.toFixed(1) + "%");
  const headless = Number(app.headless_gpu_cpu_percent) || 0;
  if (headless >= 0.1) split.push("Headless GPU " + headless.toFixed(1) + "%");
  put(row.split, split.join(" · "));
  row.split.hidden = !split.length;
  row.peak.hidden = !(app.peak_fps > 0);
  if (!row.peak.hidden) put(row.peak, text.peak(app.peak_fps));
  row.stalls.forEach((node, i) => updateMetric(node, app.pressure, i, text.appTip));
  const gap = app.frame_p95_ms;
  setReading(row.gap, reading(gap, "ms"), measured(gap) && hz > 10 && gap > 2000 / hz, text.p95Tip);
}

// Reuse nodes even when the server changes the order. Don't render hidden lists.
function syncRows(parent, items, emptyText, create, update) {
  if (!items.length && emptyText) {
    if (!parent.firstElementChild?.classList.contains("note")) {
      parent.replaceChildren();
      put(add(parent, "span", "note"), emptyText);
    }
    return;
  }
  if (parent.firstElementChild?.classList.contains("note")) parent.replaceChildren();
  while (parent.childElementCount > items.length) parent.lastElementChild.remove();
  items.forEach((item, i) => {
    let row = parent.children[i]?.hudRow;
    if (!row) {
      row = create(parent);
      row.root.hudRow = row;
    }
    update(row, item);
  });
}

function renderDetails(data) {
  const compact = density === "compact";
  const apps = Array.isArray(data.apps) ? data.apps : [];
  syncRows(el(compact ? "compact-apps" : "apps-list"), apps, text.noApps,
    parent => createApp(parent, compact), updateApp);
  if (compact) return;
  renderResources(data);
  const other = data.other || {};
  put(el("other-summary"), (Number(other.cpu_percent) || 0).toFixed(1) + "% · " + fmtBytes(other.memory_bytes));
  syncRows(el("other-list"), Array.isArray(other.top) ? other.top : [], text.noOther, parent => {
    const root = add(parent, "span", "other-pill");
    return {root, name: add(root, "b"), usage: add(root, "em")};
  }, (row, item) => {
    put(row.name, item.name);
    put(row.usage, Number(item.cpu_percent).toFixed(1) + "% · " + fmtBytes(item.memory_bytes));
  });
}

function render(data) {
  currentData = data;
  renderSystem(data);
  const gfx = data.graphics || {};
  const mode = gfx.mode === "gpu" ? "gpu" : "sw";
  const badge = el("render-badge");
  badge.hidden = !data.graphics;
  if (badge.dataset.mode !== mode) badge.dataset.mode = mode;
  put(badge, gfx.label || mode.toUpperCase());
  put(el("clock"), data.time || "");
  renderDetails(data);
  el("state-panel").hidden = true;
  el("content").hidden = false;
  syncHeight();
}

async function refresh(manual) {
  if ((!visible && !manual) || inFlight) return;
  inFlight = true;
  const detail = density === "full";
  const btn = el("refresh-btn");
  if (manual) btn.classList.add("spinning");
  try {
    const res = await request("tools/call", { name: "perf_telemetry", arguments: { detail } });
    if (res.isError) {
      throw new Error(res.content && res.content[0] ? res.content[0].text : "tool error");
    }
    const data = res.structuredContent || JSON.parse(res.content[0].text);
    el("note").classList.remove("error");
    render(data);
  } catch (err) {
    const note = el("note");
    note.classList.add("error");
    const msg = String(err && err.message || err || "");
    const needReload = /没有在运行|not running|可调用的服务/i.test(msg);
    note.textContent = needReload ? `${text.failed(msg)}\n${text.reloadHint}` : text.failed(msg);
    el("state-panel").hidden = false;
    el("content").hidden = true;
    syncHeight();
  } finally {
    inFlight = false;
    if (detail !== (density === "full")) refresh(false);
    if (manual) setTimeout(() => btn.classList.remove("spinning"), 260);
  }
}

el("density-btn").addEventListener("click", () => {
  setDensity(density === "compact" ? "full" : "compact", true);
  if (density === "full") refresh(false);
});
el("refresh-btn").addEventListener("click", () => refresh(true));
document.querySelectorAll(".rate-btn").forEach(btn => {
  btn.addEventListener("click", () => setIntervalMs(Number(btn.dataset.ms), true));
});

request("ui/initialize", { protocolVersion: 1 }).then(result => {
  isFloating = (result && result.presentation) === "floating";
  document.documentElement.dataset.presentation = isFloating ? "floating" : "page";
  applyTheme(result && result.theme);
  applyLocale(result && result.locale);
  el("note").textContent = text.loading;
  const st = (result && result.state) || {};
  setDensity(st.showDetails === true ? "full" : "compact", false);
  setIntervalMs(Number(st.intervalMs) || 1000, false);
  refresh(false);
}, err => {
  const note = el("note");
  note.classList.add("error");
  note.textContent = text.failed(err.message);
});
