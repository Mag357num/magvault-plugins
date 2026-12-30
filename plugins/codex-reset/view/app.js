"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let sequence = 0, visible = true, busy = false, initialized = false;
let lastAttempt = 0, timer, parentOrigin;
let selected = "all", dashboard = {}, nextChange = 0;
let locale = "en", creditSummary, creditBalance;

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("timeout"));
    }, 12000);
    pending.set(id, { resolve, reject, timeout });
    window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, parentOrigin || "*");
  });
}

function applyTheme(theme) {
  const root = document.documentElement;
  root.dataset.scheme = theme?.scheme || "";
  for (const key of ["chrome", "ink", "paper", "line", "strong", "muted", "button", "button-ink", "focus", "success"]) {
    root.style.setProperty("--" + key, theme?.tokens?.[key] || "");
  }
}

window.addEventListener("message", event => {
  const msg = event.data;
  if (event.source !== window.parent || msg?.jsonrpc !== "2.0") return;
  if (parentOrigin && event.origin !== parentOrigin) return;
  if (msg.method === "ui/themeChanged") applyTheme(msg.params);
  if (msg.method === "ui/visibilityChanged") {
    visible = msg.params?.visible !== false;
    schedule();
  }
  const call = pending.get(msg.id);
  if (msg.method || !call) return;
  if (/^https?:/.test(event.origin)) parentOrigin = event.origin;
  pending.delete(msg.id);
  clearTimeout(call.timeout);
  if (msg.error) call.reject(new Error("bridge"));
  else call.resolve(msg.result);
});

const vendors = {anthropic: "Anthropic", openai: "OpenAI", google: "Google"};
const products = {anthropic: "Claude / Claude Code", openai: "Codex / ChatGPT", google: "Gemini / AI Studio / Antigravity"};
const strings = {
  en: {
    title: "AI Quota Reset", forecast: "Today’s reset forecast", events: "Quota news & incidents",
    refresh: "Refresh", interval: "Refresh interval", manual: "Manual", minutes: "min", loading: "Checking for updates…",
    updated: "Updated", unavailable: "Couldn’t refresh. Try again.", offlineFeed: "Cloud news unavailable",
    operational: "Operational", degraded: "Degraded", outage: "Disruption", offline: "Offline",
    anthropic: "Claude sessions can reset after 5 hours. Weekly limits follow your account schedule.",
    openai: "Codex may have 5-hour and weekly limits. ChatGPT limits vary by model and plan.",
    google: "Gemini API daily requests reset at midnight Pacific per project. Other products vary.",
    daily: "Gemini API · Daily at 00:00 PT", estimate: "Estimated", active: "Active", resolved: "Resolved",
    all: "All", global_reset: "Global reset", promo_boost: "Quota boost", incident_compensation: "Compensation",
    scheduled_reset: "Scheduled reset", official_status: "Service status", policy_update: "Policy update",
    empty: "No recent updates. See the reset schedules above.", source: "Source ↗", rules: "Reset rules ↗",
    openFailed: "Couldn’t open · Retry", personal: "Personal Codex usage", local: "Local forecast",
    missing: "No signed-in Codex CLI detected. Quota news for all three providers is still available.",
    localError: "Personal Codex usage is unavailable. You can still follow all three providers.",
    remaining: "remaining", reset: "Resets in", due: "Reset time reached", stale: "Refresh to check available credits",
    unknown: "Not reported", noTime: "Reset time unavailable", primary: "Primary", secondary: "Secondary",
    credits: "Reset credits", available: "available", total: "Total", consumed: "Used", expired: "Expired",
    redeeming: "In progress", redeemed: "Redeemed", balance: "Credit balance", unlimited: "Unlimited",
    expires: "Expires", limits: "Additional limits"
  },
  "zh-CN": {
    title: "AI 额度重置", forecast: "今日重置预告", events: "额度动态与服务事件",
    refresh: "刷新", interval: "刷新间隔", manual: "手动", minutes: "分钟", loading: "正在获取动态…",
    updated: "更新于", unavailable: "刷新失败，请稍后重试。", offlineFeed: "云端动态暂不可用",
    operational: "服务正常", degraded: "轻微波动", outage: "服务异常", offline: "离线缓存",
    anthropic: "Claude 部分方案从首条消息起算 5 小时，周额度按账号指定时间重置。",
    openai: "Codex 部分方案设有 5 小时和每周限额。ChatGPT 额度取决于模型和方案。",
    google: "Gemini API 各项目的每日请求数在太平洋时间零点重置，其他产品规则不同。",
    daily: "Gemini API · 每日 00:00 PT", estimate: "预测", active: "进行中", resolved: "已恢复",
    all: "全部", global_reset: "全员重置", promo_boost: "翻倍加赠", incident_compensation: "故障补偿",
    scheduled_reset: "周期重置", official_status: "官方状态", policy_update: "规则更新",
    empty: "近期暂无动态，可查看上方的重置周期。", source: "来源 ↗", rules: "重置规则 ↗",
    openFailed: "打开失败，重试", personal: "个人 Codex 额度", local: "本地预测",
    missing: "本机未检测到已登录的 Codex CLI，仍可正常查看三家全局额度重置动态。",
    localError: "个人 Codex 额度暂不可用，仍可正常查看三家全局额度重置动态。",
    remaining: "剩余", reset: "距重置", due: "已到重置时间", stale: "请刷新以确认可用次数",
    unknown: "未提供", noTime: "暂无重置时间", primary: "主要额度", secondary: "次要额度",
    credits: "重置次数", available: "可用", total: "总计", consumed: "已用", expired: "已过期",
    redeeming: "兑换中", redeemed: "已兑换", balance: "点数余额", unlimited: "不限",
    expires: "到期", limits: "其他额度"
  },
  "zh-TW": {
    title: "AI 額度重設", forecast: "今日重設預告", events: "額度動態與服務事件",
    refresh: "重新整理", interval: "更新間隔", manual: "手動", minutes: "分鐘", loading: "正在取得動態…",
    updated: "更新於", unavailable: "更新失敗，請稍後再試。", offlineFeed: "雲端動態暫時無法使用",
    operational: "服務正常", degraded: "輕微波動", outage: "服務異常", offline: "離線快取",
    anthropic: "Claude 部分方案從第一則訊息起算 5 小時，每週額度依帳號指定時間重設。",
    openai: "Codex 部分方案設有 5 小時和每週上限。ChatGPT 額度取決於模型和方案。",
    google: "Gemini API 各專案的每日請求數於太平洋時間午夜重設，其他產品規則不同。",
    daily: "Gemini API · 每日 00:00 PT", estimate: "預測", active: "進行中", resolved: "已恢復",
    all: "全部", global_reset: "全員重設", promo_boost: "加倍贈送", incident_compensation: "故障補償",
    scheduled_reset: "週期重設", official_status: "官方狀態", policy_update: "規則更新",
    empty: "近期暫無動態，可查看上方的重設週期。", source: "來源 ↗", rules: "重設規則 ↗",
    openFailed: "開啟失敗，重試", personal: "個人 Codex 額度", local: "本機預測",
    missing: "本機未偵測到已登入的 Codex CLI，仍可正常查看三家的整體額度重設動態。",
    localError: "個人 Codex 額度暫時無法使用，仍可查看三家的整體額度重設動態。",
    remaining: "剩餘", reset: "距重設", due: "已到重設時間", stale: "請重新整理以確認可用次數",
    unknown: "未提供", noTime: "暫無重設時間", primary: "主要額度", secondary: "次要額度",
    credits: "重設次數", available: "可用", total: "總計", consumed: "已用", expired: "已過期",
    redeeming: "兌換中", redeemed: "已兌換", balance: "點數餘額", unlimited: "不限",
    expires: "到期", limits: "其他額度"
  }
};
let t = strings.en;

function localize(lang) {
  locale = /^zh(-|$)/i.test(lang) ? (/tw|hk|mo|hant/i.test(lang) ? "zh-TW" : "zh-CN") : "en";
  document.documentElement.lang = locale;
  t = strings[locale];
  document.title = $("title").textContent = t.title;
  $("interval").setAttribute("aria-label", t.interval);
  Array.from($("interval").options).forEach((option, index) => {
    option.textContent = index ? [0, 5, 15, 30][index] + " " + t.minutes : t.manual;
  });
  $("refresh-label").textContent = t.refresh;
  $("credits-title").textContent = t.credits;
  $("buckets-title").textContent = t.limits;
  $("forecast-title").textContent = t.forecast;
  $("events-title").textContent = t.events;
  $("personal-title").textContent = t.personal;
  $("filters").setAttribute("aria-label", t.events);
  $("filters").replaceChildren();
  for (const [key, label] of Object.entries({all: t.all, ...vendors})) {
    const chip = add($("filters"), "button", label);
    chip.dataset.filter = key;
    chip.addEventListener("click", () => {
      selected = key;
      timeline();
    });
  }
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
  if (now >= nextChange) showPublic(now);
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

function openSource(parent, url, label = t.source) {
  // The workbench also checks this request against the manifest before opening it.
  if (typeof url !== "string" || !/^https:\/\/[a-z0-9.-]+\/[^\s\\]*$/i.test(url)) return;
  const button = add(parent, "button", label, "link");
  button.title = url;
  button.addEventListener("click", async () => {
    if (button.disabled) return;
    button.disabled = true;
    try {
      await request("ui/openUrl", {url});
      button.textContent = label;
    } catch {
      button.textContent = t.openFailed;
    } finally {
      button.disabled = false;
    }
  });
}

function localized(item, key) {
  return locale !== "en" && item[key + "Zh"] || item[key] || "";
}

function brand(box, key) {
  const label = add(box, "span", vendors[key], "brand");
  label.dataset.provider = key;
}

function timeline() {
  const box = $("timeline");
  box.replaceChildren();
  for (const chip of $("filters").children) {
    chip.setAttribute("aria-pressed", String(chip.dataset.filter === selected));
  }
  const events = dashboard.events || [];
  for (const item of events) {
    if (!Object.hasOwn(vendors, item.provider) || (selected !== "all" && selected !== item.provider)) continue;
    const row = add(box, "div", "", "detail");
    const meta = add(row, "div", "", "line");
    brand(meta, item.provider);
    add(meta, "span", t[item.kind], "badge");
    if (item.status === "resolved") add(meta, "small", t.resolved);
    add(meta, "small", timestamp(item.occurredAt));
    openSource(meta, item.sourceUrl);
    add(row, "h3", localized(item, "title"));
    const summary = localized(item, "summary");
    if (summary) add(row, "p", summary);
  }
  if (!box.children.length) add(box, "p", t.empty, "detail");
}

// Keep manual mode accurate even across a Pacific daylight-saving transition.
function nextMidnight(now) {
  const hour = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/Los_Angeles", hourCycle: "h23", hour: "2-digit"
  });
  let candidate = now - now % 86400 + 7 * 3600;
  while (true) {
    const at = hour.format(candidate * 1000) === "00" ? candidate : candidate + 3600;
    if (at > now) return at;
    candidate += 86400;
  }
}

function showPublic(now) {
  const {providers = {}, events = [], dailyForecast = []} = dashboard;
  const google = providers.google?.nextResetAt;
  const midnight = google > now ? google : nextMidnight(now);
  nextChange = midnight;
  const forecasts = dailyForecast.filter(item => item.origin !== "daily" && Object.hasOwn(vendors, item.provider));
  forecasts.push({origin: "daily", provider: "google", expectedAt: midnight, sourceUrl: providers.google?.sourceUrl});
  forecasts.sort((a, b) => (a.expectedAt || now) - (b.expectedAt || now));
  $("forecast").replaceChildren();
  for (const item of forecasts) {
    const at = item.expectedAt;
    if (item.expiresAt && item.expiresAt <= now) continue;
    if (at && at <= now && !(item.status === "active" && item.expiresAt)) continue;
    if (item.expiresAt) nextChange = Math.min(nextChange, item.expiresAt);
    const row = add($("forecast"), "div", "", "row");
    const info = add(row, "div", "", "line");
    brand(info, item.provider);
    let title = localized(item, "title");
    if (item.origin === "daily") title = t.daily;
    if (item.origin === "personal") title = "Codex · " + duration(item.windowDurationMins, t[item.window]);
    if (item.origin === "file") title = t.local;
    if (item.origin === "cloud") {
      const estimate = ["official", "scheduled"].includes(item.confidence) ? "" : " · " + t.estimate;
      add(info, "span", t[item.kind] + estimate, "badge");
    }
    add(info, "b", title);
    if (at > now) {
      nextChange = Math.min(nextChange, at);
      add(info, "small", timestamp(at));
      add(row, "span", "", "countdown").dataset.reset = at;
    } else add(row, "span", t.active, "badge");
    openSource(info, item.sourceUrl);
  }
  $("providers").replaceChildren();
  for (const key of Object.keys(vendors)) {
    const item = providers[key] || {};
    const card = add($("providers"), "article");
    card.dataset.provider = key;
    const head = add(card, "div", "", "row");
    brand(head, key);
    const state = item.status || "offline";
    add(head, "span", !dashboard.checkedAt && busy ? t.loading : t[state], "badge " + state);
    add(card, "p", products[key]);
    const cadence = locale === "en" ? item.resetCadence : locale === "zh-CN" ? item.resetCadenceZh : "";
    add(card, "div", cadence || t[key], "cadence");
    if (key === "google") add(card, "div", "", "countdown").dataset.reset = midnight;
    if (key === "openai" && dashboard.localCodex?.available) {
      for (const window of ["primary", "secondary"]) {
        const quota = dashboard.localCodex[window];
        if (!quota?.resetsAt) continue;
        const line = add(card, "div", "", "line");
        add(line, "small", duration(quota.windowDurationMins, t[window]));
        add(line, "small", "", "countdown").dataset.reset = quota.resetsAt;
      }
    }
    const headline = events.find(event => event.provider === key);
    if (headline) add(card, "p", localized(headline, "title"), "headline");
    const links = add(card, "div", "", "line");
    openSource(links, item.sourceUrl, t.rules);
    openSource(links, item.statusUrl, t.official_status + " ↗");
  }
}

function render(data) {
  dashboard = data;
  const stamp = data.checkedAt ? t.updated + " " + timestamp(data.checkedAt) : t.unavailable;
  $("status").textContent = stamp + (data.cloudAvailable === false ? " · " + t.offlineFeed : "");
  showPublic(Math.floor(Date.now() / 1000));
  timeline();
  const local = data.localCodex;
  const main = local ? (local.available ? local : null) : data.rateLimits;
  $("usage").hidden = !main;
  $("local-note").hidden = Boolean(main);
  $("local-note").textContent = ["missing", "auth"].includes(local?.errorCode) ? t.missing : t.localError;
  creditSummary = null;
  if (main) {
    $("plan").hidden = !main.planType;
    $("plan").textContent = (main.planType || "").replaceAll("_", " ");
    $("windows").replaceChildren();
    gauge("primary", main.primary);
    gauge("secondary", main.secondary);
    creditSummary = main.rateLimitResetCredits || data.resetCredits;
    creditBalance = main.credits;
    showCredits(creditSummary, creditBalance);
    showBuckets(data.rateLimitsByLimitId, main);
  }
  tick();
}

async function refresh(force = false) {
  if (busy || !visible || document.hidden) return;
  busy = $("refresh").disabled = true;
  lastAttempt = Date.now();
  $("status").className = "";
  $("status").textContent = t.loading;
  try {
    if (!initialized) {
      const init = await request("ui/initialize", { protocolVersion: 1 });
      applyTheme(init.theme);
      if (init.locale) localize(init.locale);
      $("status").textContent = t.loading;
      showPublic(Math.floor(Date.now() / 1000));
      tick();
      if ([0, 300, 900, 1800].includes(init.state?.interval)) $("interval").value = String(init.state.interval);
      initialized = true;
      if (document.hidden || !visible) {
        lastAttempt = 0;
        return;
      }
    }
    const result = await request("tools/call", { name: "codex_rate_limits", arguments: force ? {force: true} : {} });
    render(result.structuredContent || JSON.parse(result.content[0].text));
  } catch {
    $("status").textContent = t.unavailable;
    if (!dashboard.checkedAt) nextChange = 0;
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

localize(document.documentElement.lang || globalThis.navigator?.language || "en");
$("refresh").addEventListener("click", () => refresh(true));
$("interval").addEventListener("change", () => {
  if (initialized) request("ui/setState", { state: { interval: Number($("interval").value) } }).catch(() => {});
  schedule();
});
document.addEventListener("visibilitychange", schedule);
schedule();
