"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let sequence = 0, visible = true, busy = false, initialized = false;
let lastAttempt = 0, timer, forecast;
let locale = "en", creditSummary, creditBalance;

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("timeout"));
    }, 12000);
    pending.set(id, { resolve, reject, timeout });
    window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*");
  });
}

function applyTheme(theme) {
  document.documentElement.dataset.scheme = theme?.scheme === "light" ? "light" : "dark";
}

window.addEventListener("message", event => {
  const msg = event.data;
  if (event.source !== window.parent || msg?.jsonrpc !== "2.0") return;
  if (msg.method === "ui/themeChanged") applyTheme(msg.params);
  if (msg.method === "ui/visibilityChanged") {
    visible = msg.params?.visible !== false;
    schedule();
  }
  const call = pending.get(msg.id);
  if (msg.method || !call) return;
  pending.delete(msg.id);
  clearTimeout(call.timeout);
  if (msg.error) call.reject(new Error("bridge"));
  else call.resolve(msg.result);
});

const strings = {
  en: {
    refresh: "Refresh", interval: "Refresh interval", manual: "Manual", loading: "Checking usage…",
    updated: "Checked", remaining: "remaining", reset: "Resets in", due: "Reset time reached", stale: "Refresh to check available credits",
    unknown: "Not reported", noTime: "Reset time unavailable", primary: "Primary", secondary: "Secondary",
    credits: "Reset credits", available: "available", total: "Total", consumed: "Used", expired: "Expired",
    redeeming: "In progress", redeemed: "Redeemed", balance: "Credit balance", unlimited: "Unlimited",
    expires: "Expires", limits: "Additional limits", forecast: "Daily reset prediction",
    standby: "No daily forecast has been published yet.", estimate: "Estimated reset", cache: "Local forecast",
    missing: "Install the Codex CLI and check PATH, then refresh.",
    auth: "Sign in to Codex with a supported account, then refresh.",
    timeout: "Codex did not respond in time. Try refreshing.",
    invalid: "Codex returned an unreadable usage report.",
    unavailable: "Usage is unavailable. Try refreshing later."
  },
  "zh-CN": {
    refresh: "刷新", interval: "刷新间隔", manual: "手动", loading: "正在查询额度…",
    updated: "查询时间", remaining: "剩余", reset: "距重置", due: "已到重置时间", stale: "请刷新以确认可用次数",
    unknown: "未提供", noTime: "暂无重置时间", primary: "主要额度", secondary: "次要额度",
    credits: "重置次数", available: "可用", total: "总计", consumed: "已用", expired: "已过期",
    redeeming: "兑换中", redeemed: "已兑换", balance: "点数余额", unlimited: "不限",
    expires: "到期", limits: "其他额度", forecast: "每日重置预测",
    standby: "暂未发布每日预测。", estimate: "预计重置", cache: "本地预测",
    missing: "请安装 Codex CLI 并检查 PATH，然后刷新。", auth: "请使用支持的账号登录 Codex 后刷新。",
    timeout: "查询超时，请重新刷新。", invalid: "无法解析 Codex 额度数据。", unavailable: "暂时无法获取额度，请稍后刷新。"
  },
  "zh-TW": {
    refresh: "重新整理", interval: "更新間隔", manual: "手動", loading: "正在查詢額度…",
    updated: "查詢時間", remaining: "剩餘", reset: "距重設", due: "已到重設時間", stale: "請重新整理以確認可用次數",
    unknown: "未提供", noTime: "暫無重設時間", primary: "主要額度", secondary: "次要額度",
    credits: "重設次數", available: "可用", total: "總計", consumed: "已用", expired: "已過期",
    redeeming: "兌換中", redeemed: "已兌換", balance: "點數餘額", unlimited: "不限",
    expires: "到期", limits: "其他額度", forecast: "每日重設預測",
    standby: "尚未發布每日預測。", estimate: "預計重設", cache: "本機預測",
    missing: "請安裝 Codex CLI 並檢查 PATH，然後重新整理。", auth: "請使用支援的帳號登入 Codex 後重新整理。",
    timeout: "查詢逾時，請重新整理。", invalid: "無法解析 Codex 額度資料。", unavailable: "暫時無法取得額度，請稍後重新整理。"
  }
};
let t = strings.en;

function localize(lang) {
  locale = Object.hasOwn(strings, lang) ? lang : "en";
  document.documentElement.lang = locale;
  t = strings[locale];
  $("interval").setAttribute("aria-label", t.interval);
  $("interval").options[0].textContent = t.manual;
  $("refresh-label").textContent = t.refresh;
  $("credits-title").textContent = t.credits;
  $("buckets-title").textContent = t.limits;
  $("forecast-title").textContent = t.forecast;
}

function add(parent, tag, text = "", className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  parent.append(el);
  return el;
}

function timestamp(seconds) {
  return new Date(seconds * 1000).toLocaleString(locale, {
    month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"
  });
}

function duration(minutes, fallback) {
  if (!minutes) return fallback;
  const [size, unit] = minutes % 1440 === 0 ? [1440, "day"] :
    minutes % 60 === 0 ? [60, "hour"] : [1, "minute"];
  return new Intl.NumberFormat(locale, { style: "unit", unit, unitDisplay: "long" }).format(minutes / size);
}

function tick() {
  const now = Math.floor(Date.now() / 1000);
  for (const el of document.querySelectorAll("[data-reset]")) {
    const left = Number(el.dataset.reset) - now;
    if (left <= 0) {
      el.textContent = t.due;
      continue;
    }
    const clock = [Math.floor(left / 3600) % 24, Math.floor(left / 60) % 60, left % 60]
      .map(n => String(n).padStart(2, "0")).join(":");
    const days = left >= 86400 ? duration(Math.floor(left / 86400) * 1440) + " " : "";
    el.textContent = t.reset + " " + days + clock;
  }
  let changed = false;
  for (const row of creditSummary?.credits || []) {
    if (row.status === "available" && row.expiresAt != null && now >= row.expiresAt) {
      row.status = "expired";
      creditSummary.availableCount = creditSummary.expiredCount = null;
      creditSummary.stale = changed = true;
    }
  }
  if (changed) showCredits(creditSummary, creditBalance);
  if (forecast && (now >= forecast.predictedAt || now >= forecast.expiresAt)) {
    forecast = null;
    $("forecast").textContent = t.standby;
  }
}

function gauge(key, data) {
  const card = add($("windows"), "article");
  const label = duration(data?.windowDurationMins, t[key]);
  add(card, "h2", label);
  if (!data) {
    add(card, "p", t.unknown);
    return;
  }
  const value = data.remainingPercent;
  const reading = add(card, "div", "", "reading");
  add(reading, "strong", value + "%");
  add(reading, "span", t.remaining, "muted");
  const bar = add(card, "progress");
  bar.max = 100;
  bar.value = value;
  bar.setAttribute("aria-label", label + " · " + t.remaining);
  if (value <= 15) card.classList.add("low");
  if (data.resetsAt != null) {
    add(card, "div", "", "countdown").dataset.reset = data.resetsAt;
    add(card, "p", timestamp(data.resetsAt));
  } else add(card, "p", t.noTime);
}

function showCredits(summary, credits) {
  const box = $("credits");
  box.replaceChildren();
  $("available").textContent = summary?.stale ? t.stale : summary?.availableCount == null ? t.unknown :
    summary.availableCount + " " + t.available;
  const counts = ["total", "consumed", "expired"]
    .filter(k => summary?.[k + "Count"] != null)
    .map(k => t[k] + " " + summary[k + "Count"]);
  if (counts.length) add(box, "p", counts.join(" · "));
  for (const credit of summary?.credits || []) {
    const row = add(box, "div", "", "detail row");
    const type = credit.resetType === "codexRateLimits" ? "Codex · " : "";
    add(row, "span", type + (t[credit.status] || t.unknown));
    if (credit.expiresAt != null) add(row, "small", t.expires + " " + timestamp(credit.expiresAt));
  }
  const balance = credits?.unlimited ? t.unlimited : credits?.balance;
  if (balance != null) add(box, "p", t.balance + " · " + balance);
}

function showBuckets(buckets, main) {
  const box = $("breakdown");
  box.replaceChildren();
  for (const [name, bucket] of Object.entries(buckets || {})) {
    if (name === (main.limitId || "codex")) continue;
    const group = add(box, "div", "", "detail");
    add(group, "b", name);
    for (const key of ["primary", "secondary"]) {
      const data = bucket[key];
      if (!data) continue;
      const row = add(group, "div", "", "row");
      add(row, "span", duration(data.windowDurationMins, t[key]) + " · " + data.remainingPercent + "% " + t.remaining);
      if (data.resetsAt != null) {
        const time = add(row, "small");
        time.dataset.reset = data.resetsAt;
        time.title = timestamp(data.resetsAt);
      }
    }
    if (!bucket.primary && !bucket.secondary) add(group, "p", t.unknown);
  }
  $("buckets").hidden = !box.childElementCount;
}

function render(data) {
  forecast = data.forecast;
  $("forecast-panel").hidden = false;
  $("forecast").textContent = forecast ?
    [t.estimate + " " + timestamp(forecast.predictedAt), t.cache, t.updated + " " + timestamp(forecast.publishedAt)].join(" · ")
    : t.standby;
  const main = data.rateLimits;
  if (data.error || !main) {
    showError(data.error);
    return;
  }
  $("status").textContent = t.updated + " " + new Date(data.checkedAt * 1000).toLocaleTimeString(locale);
  $("plan").hidden = !main.planType;
  $("plan").textContent = (main.planType || "").replaceAll("_", " ");
  $("windows").replaceChildren();
  gauge("primary", main.primary);
  gauge("secondary", main.secondary);
  creditSummary = data.resetCredits;
  creditBalance = main.credits;
  showCredits(creditSummary, creditBalance);
  showBuckets(data.rateLimitsByLimitId, main);
  $("usage").hidden = false;
  tick();
}

function showError(code) {
  $("usage").hidden = $("plan").hidden = true;
  $("status").className = "error";
  $("status").textContent = t[code] || t.unavailable;
}

async function refresh() {
  if (busy || !visible || document.hidden) return;
  busy = $("refresh").disabled = true;
  lastAttempt = Date.now();
  $("status").className = "";
  $("status").textContent = t.loading;
  try {
    if (!initialized) {
      const init = await request("ui/initialize", { protocolVersion: 1 });
      applyTheme(init.theme);
      localize(init.locale);
      if ([0, 60, 300].includes(init.state?.interval)) $("interval").value = String(init.state.interval);
      initialized = true;
      if (document.hidden || !visible) {
        lastAttempt = 0;
        return;
      }
    }
    const result = await request("tools/call", { name: "codex_rate_limits", arguments: {} });
    render(result.structuredContent || JSON.parse(result.content[0].text));
  } catch {
    showError("unavailable");
  } finally {
    busy = $("refresh").disabled = false;
    schedule();
  }
}

function schedule() {
  clearTimeout(timer);
  if (!visible || document.hidden || busy) return;
  tick();
  const ms = Number($("interval").value) * 1000;
  if (!lastAttempt || (ms && Date.now() - lastAttempt >= ms)) refresh();
  else timer = setTimeout(schedule, 1000);
}

$("refresh").addEventListener("click", refresh);
$("interval").addEventListener("change", () => {
  if (initialized) request("ui/setState", { state: { interval: Number($("interval").value) } }).catch(() => {});
  schedule();
});
document.addEventListener("visibilitychange", schedule);
schedule();
