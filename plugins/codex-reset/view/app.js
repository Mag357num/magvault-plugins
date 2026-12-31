"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let sequence = 0, visible = true, busy = false, initialized = false;
let lastAttempt = 0, timer, parentOrigin;
const excludedProviders = new Set(), excludedAccounts = new Set();
let dashboard = {}, nextChange = Infinity, selectedDay = "", currentDay = "";
let scheduleData, editor;
let locale = "en", creditSummary, creditBalance;

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("timeout"));
    }, 20000);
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

const vendors = {openai: "Codex", google: "Antigravity", anthropic: "Claude"};
const drivers = {codex: "openai", antigravity: "google", claudeAgent: "anthropic"};
const sources = {
  openai: {host: "status.openai.com", people: [
    ["Tibo", "@thsottiaux"], ["Andrew", "@ajambrosino"], ["OpenAI Developers", "@OpenAIDevs"]]},
  google: {host: "status.cloud.google.com", people: [["Varun", "@_mohansolo"], ["Google AI", "@GoogleAI"]]},
  anthropic: {host: "status.claude.com", people: [
    ["ClaudeDevs", "@claudedevs"], ["Anthropic", "@AnthropicAI"], ["Claude", "@claudeai"]]}
};
const types = ["direct_reset", "reset_credit", "promo_boost", "incident_compensation"];
const strings = {
  "en": {
    title: "Bonus Reset Forecast",
    natural: "Recurring reset", expiry: "Subscription expiry",
    verified: "Official", trial: "Trial", noteDate: "Local note", edit: "Edit", clear: "Clear",
    addDate: "+ Add expiry date", save: "Save", cancel: "Cancel", invalidDate: "Enter a valid date",
    saveFailed: "Couldn’t save changes. Try again.", daysLeft: "{n} days left", today: "Expires today",
    daysPast: "Expired {n} days ago", created: "Started {date} · Expiry not returned", noExpiry: "Expiry not provided",
    idle: "Full · Starts on first use", session: "5h session", weekly: "7-day cycle", week: "7d",
    unauthenticated: "Sign-in required", unsupported: "Usage not supported", error: "Usage unavailable",
    others: "Other enabled instances (metered or no recurring reset) · ",
    subtitle: "Official announcements and account dates in one calendar",
    confirmed: "Confirmed reset", announced: "Reset forecast", noConfirmed: "No confirmed resets yet",
    stats: "Last 90 days", automatic: "Automatic resets", issued: "Reset credits issued",
    median: "Median reset interval", last: "Last automatic reset", times: "{n}", entries: "{n}",
    calendar: "Reset calendar", dayToday: "Today", empty: "No records for this day", latest: "Latest confirmed reset",
    nearest: "Next recurring reset", accounts: "Accounts", manage: "Account notes & missing dates",
    original: "Chinese summary", post: "View post", onX: "View on X ↗", sources: "Sources & status",
    operational: "Operational", degraded: "Degraded", outage: "Outage", offline: "Unavailable",
    shortReset: "Reset", shortCredit: "Credit", shortForecast: "Forecast", shortNatural: "Recurring", shortExpiry: "Expiry",
    help: "How to read this calendar", explanation: "Automatic bonus resets restore quota. Reset credits can be used separately. Only confirmed public events count toward the metrics. Recurring windows and expiry dates belong to individual accounts. Official dates take priority over local notes.",
    prev: "Previous month",
    next: "Next month",
    watch: "Quota and capacity incidents",
    personal: "Local Codex usage and reset credits",
    none: "No new official bonus reset forecast",
    noIncidents: "No related incidents reported",
    local: "Local estimate",
    source: "View source ↗",
    openFailed: "Couldn’t open · Retry",
    all: "All",
    auto: "Automatic reset",
    reset_credit: "Reset credit",
    cards: "Reset credits",
    promo_boost: "Temporary boost",
    incident_compensation: "Outage compensation",
    rolling_out: "Rolling out",
    official_exact: "Official time",
    official_window: "Official window",
    historical_estimate: "Historical estimate",
    scopeUnknown: "Scope to be confirmed",
    starts: "Starts in",
    ends: "Window ends in",
    provider: "Provider",
    bonus: "Local Codex account · {n} reset credits available",
    missing: "No local usage data",
    localError: "Local usage unavailable",
    resolved: "Resolved",
    active: "Ongoing",
    refresh: "Refresh", interval: "Refresh interval", manual: "Manual", minutes: "min", loading: "Checking for updates…",
    updated: "Updated", unavailable: "Couldn’t refresh. Try again.", offlineFeed: "Cloud news unavailable",
    remaining: "remaining", reset: "Resets in", due: "Reset time reached", stale: "Refresh to check available credits",
    unknown: "Not reported", noTime: "Reset time unavailable", primary: "Primary", secondary: "Secondary",
    credits: "Reset credits", available: "available", total: "Total", consumed: "Used", expired: "Expired",
    redeeming: "In progress", redeemed: "Redeemed", balance: "Credit balance", unlimited: "Unlimited",
    expires: "Expires", limits: "Additional limits"
  },
  "zh-CN": {
    title: "额外重置预告",
    natural: "自然重置", expiry: "订阅到期",
    verified: "官方", trial: "试用", noteDate: "本机备注", edit: "修改", clear: "清除",
    addDate: "+ 补录到期日", save: "保存", cancel: "取消", invalidDate: "请输入有效日期",
    saveFailed: "保存失败，请重试。", daysLeft: "剩 {n} 天", today: "今日到期", daysPast: "已过期 {n} 天",
    created: "起订 {date} · 上游未返回到期日", noExpiry: "上游未提供到期日",
    idle: "满额 · 待使用触发", session: "5h 短期", weekly: "7天 周期", week: "7天",
    unauthenticated: "需要登录", unsupported: "暂不支持用量查询", error: "用量暂不可用",
    others: "其他已启用实例（按量/无周期重置）：",
    subtitle: "汇总官方额外重置、账号自然重置和订阅到期日",
    confirmed: "已确认重置", announced: "重置预告", noConfirmed: "暂无已确认记录",
    stats: "近 90 天", automatic: "自动重置", issued: "发放重置卡", median: "自动重置间隔中位数",
    last: "上次自动重置", times: "{n} 次", entries: "{n} 项",
    calendar: "重置日历", dayToday: "今天", empty: "这一天没有记录", latest: "上次确认重置",
    nearest: "最近自然重置", accounts: "账号", manage: "补录到期日与账号状态",
    original: "英文原文", post: "查看原帖", onX: "在 X 查看 ↗", sources: "信源与状态",
    operational: "正常", degraded: "部分异常", outage: "故障", offline: "状态未知",
    shortReset: "重置", shortCredit: "重置卡", shortForecast: "预告", shortNatural: "自然重置", shortExpiry: "订阅到期",
    help: "怎样看重置记录？", explanation: "自动重置会直接恢复额度，重置卡可另行使用。近 90 天只统计已确认的官方记录。自然重置按账号和额度周期显示，订阅到期日优先采用官方日期，缺失时可在日历旁补录。",
    prev: "上个月",
    next: "下个月",
    watch: "上游限额与容量故障观察",
    personal: "本机 Codex 常规额度与重置卡（辅助）",
    none: "当前暂无新的官方额外重置预告",
    noIncidents: "暂无相关故障记录",
    local: "本地推算",
    source: "查看原帖 ↗",
    openFailed: "打开失败，重试",
    all: "全部",
    auto: "自动重置",
    reset_credit: "额外重置卡",
    cards: "重置卡",
    promo_boost: "限时加赠",
    incident_compensation: "故障补偿",
    rolling_out: "发放中",
    official_exact: "官方精确",
    official_window: "官方区间",
    historical_estimate: "历史推算",
    scopeUnknown: "范围待明确",
    starts: "距开始",
    ends: "距区间结束",
    provider: "服务商",
    bonus: "本机 Codex 账号检测到 {n} 张可用额外重置卡",
    missing: "暂无本机用量数据",
    localError: "本机用量暂不可用",
    resolved: "已恢复",
    active: "处理中",
    refresh: "刷新", interval: "刷新间隔", manual: "手动", minutes: "分钟", loading: "正在获取动态…",
    updated: "更新于", unavailable: "刷新失败，请稍后重试。", offlineFeed: "云端动态暂不可用",
    remaining: "剩余", reset: "距重置", due: "已到重置时间", stale: "请刷新以确认可用次数",
    unknown: "未提供", noTime: "暂无重置时间", primary: "主要额度", secondary: "次要额度",
    credits: "重置次数", available: "可用", total: "总计", consumed: "已用", expired: "已过期",
    redeeming: "兑换中", redeemed: "已兑换", balance: "点数余额", unlimited: "不限",
    expires: "到期", limits: "其他额度"
  },
  "zh-TW": {
    title: "額外重設預告",
    natural: "例行重設", expiry: "訂閱到期",
    verified: "官方", trial: "試用", noteDate: "本機備註", edit: "修改", clear: "清除",
    addDate: "+ 補登到期日", save: "儲存", cancel: "取消", invalidDate: "請輸入有效日期",
    saveFailed: "儲存失敗，請再試一次。", daysLeft: "剩 {n} 天", today: "今日到期", daysPast: "已過期 {n} 天",
    created: "起訂 {date} · 上游未回傳到期日", noExpiry: "上游未提供到期日",
    idle: "滿額 · 使用後開始計時", session: "5h 短期", weekly: "7天 週期", week: "7天",
    unauthenticated: "需要登入", unsupported: "暫不支援用量查詢", error: "用量暫時無法取得",
    others: "其他已啟用執行個體（按量/無週期重設）：",
    subtitle: "彙整官方額外重設、帳號例行重設和訂閱到期日",
    confirmed: "已確認重設", announced: "重設預告", noConfirmed: "暫無已確認紀錄",
    stats: "近 90 天", automatic: "自動重設", issued: "發放重設卡", median: "自動重設間隔中位數",
    last: "上次自動重設", times: "{n} 次", entries: "{n} 項",
    calendar: "重設日曆", dayToday: "今天", empty: "這天沒有紀錄", latest: "上次確認重設",
    nearest: "最近例行重設", accounts: "帳號", manage: "補登到期日與帳號狀態",
    original: "英文原文", post: "查看原文", onX: "在 X 查看 ↗", sources: "來源與狀態",
    operational: "正常", degraded: "部分異常", outage: "故障", offline: "狀態未知",
    shortReset: "重設", shortCredit: "重設卡", shortForecast: "預告", shortNatural: "例行重設", shortExpiry: "訂閱到期",
    help: "如何閱讀重設紀錄？", explanation: "自動重設會直接恢復額度，重設卡可另行使用。近 90 天只統計已確認的官方紀錄。例行重設依帳號和額度週期顯示，訂閱到期日優先採用官方日期，缺少時可在日曆旁補登。",
    prev: "上個月",
    next: "下個月",
    watch: "上游限額與容量異常觀察",
    personal: "本機 Codex 一般額度與重設卡（輔助）",
    none: "目前沒有新的官方額外重設預告",
    noIncidents: "暫無相關異常紀錄",
    local: "本機推估",
    source: "查看原文 ↗",
    openFailed: "開啟失敗，重試",
    all: "全部",
    auto: "自動重設",
    reset_credit: "額外重設卡",
    cards: "重設卡",
    promo_boost: "限時加贈",
    incident_compensation: "故障補償",
    rolling_out: "發放中",
    official_exact: "官方精確",
    official_window: "官方區間",
    historical_estimate: "歷史推估",
    scopeUnknown: "適用範圍待確認",
    starts: "距開始",
    ends: "距區間結束",
    provider: "服務商",
    bonus: "本機 Codex 帳號偵測到 {n} 張可用額外重設卡",
    missing: "暫無本機用量資料",
    localError: "本機用量暫時無法使用",
    resolved: "已恢復",
    active: "處理中",
    refresh: "重新整理", interval: "更新間隔", manual: "手動", minutes: "分鐘", loading: "正在取得動態…",
    updated: "更新於", unavailable: "更新失敗，請稍後再試。", offlineFeed: "雲端動態暫時無法使用",
    remaining: "剩餘", reset: "距重設", due: "已到重設時間", stale: "請重新整理以確認可用次數",
    unknown: "未提供", noTime: "暫無重設時間", primary: "主要額度", secondary: "次要額度",
    credits: "重設次數", available: "可用", total: "總計", consumed: "已用", expired: "已過期",
    redeeming: "兌換中", redeemed: "已兌換", balance: "點數餘額", unlimited: "不限",
    expires: "到期", limits: "其他額度"
  },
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
  $("subtitle").textContent = t.subtitle;
  $("zone").textContent = Intl.DateTimeFormat().resolvedOptions().timeZone;
  for (const key of ["personal", "watch", "stats", "calendar", "manage", "help"]) $(key + "-title").textContent = t[key];
  for (const key of ["prev", "next"]) $(key).setAttribute("aria-label", t[key]);
  $("today").textContent = t.dayToday;
  $("filters").setAttribute("aria-label", t.provider);
  $("account-filters").setAttribute("aria-label", t.accounts);
  $("help-text").textContent = t.explanation;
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
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"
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
  if (now >= nextChange) updateCalendar(now);
  for (const el of document.querySelectorAll("[data-reset]")) {
    const left = Number(el.dataset.reset) - now;
    if (left <= 0) {
      el.textContent = t.due;
      continue;
    }
    const clock = [Math.floor(left / 3600) % 24, Math.floor(left / 60) % 60, left % 60]
      .map(n => String(n).padStart(2, "0")).join(":");
    const days = left >= 86400 ? duration(Math.floor(left / 86400) * 1440) + " " : "";
    el.textContent = (el.dataset.prefix || t.reset) + " " + days + clock;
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
  $("bonus").hidden = !(dashboard.localCodex?.available && !summary?.stale && summary?.availableCount > 0);
  $("bonus").textContent = $("bonus").hidden ? "" : t.bonus.replace("{n}", summary.availableCount);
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

function dateKey(date) {
  return [String(date.getFullYear()).padStart(4, "0"), date.getMonth() + 1, date.getDate()].map(n => String(n).padStart(2, "0")).join("-");
}

const accountKey = key => typeof key === "string" && /^[a-f0-9]{16}$/.test(key);
const manualExpiry = Object.create(null);
const pad = n => String(n).padStart(2, "0");
const localDay = seconds => dateKey(new Date(seconds * 1000));

function shortTime(seconds) {
  const date = new Date(seconds * 1000);
  return pad(date.getMonth() + 1) + "/" + pad(date.getDate()) + " " + pad(date.getHours()) + ":" + pad(date.getMinutes());
}

function validDate(value) {
  if (typeof value !== "string" || !/^(?!0000)\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(value + "T00:00:00Z");
  return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value;
}

function savePreferences() {
  if (!initialized) return;
  const state = {interval: Number($("interval").value), excludedProviders: [...excludedProviders],
    excludedAccounts: [...excludedAccounts], manualExpiry: {...manualExpiry}};
  $("state-error").hidden = true;
  request("ui/setState", {state}).catch(() => {
    $("state-error").textContent = t.saveFailed;
    $("state-error").hidden = false;
  });
}

function expiryInfo(account, today) {
  const sub = account.subscription || {};
  const official = ["official", "official_trial"].includes(sub.status) && Number.isFinite(sub.expiresAt);
  const date = official ? localDay(sub.expiresAt) : manualExpiry[account.accountKey];
  if (!date) return null;
  // Compare calendar dates without the DST offset between two local midnights.
  const days = (Date.parse(date) - Date.parse(today)) / 86400000;
  const relative = (days === 0 ? t.today : days < 0 ? t.daysPast : t.daysLeft).replace("{n}", Math.abs(days));
  return {date, official, relative, urgency: days < 0 ? "overdue" : days <= 7 ? "soon" : "",
    tag: official ? sub.status === "official_trial" ? t.trial : t.verified : t.noteDate};
}

function action(row, label, handler, style = "link") {
  const button = add(row, "button", label, style);
  button.type = "button";
  button.addEventListener("click", handler);
}

function showExpiry(row, account, info) {
  const key = account.accountKey, sub = account.subscription || {};
  function change(value) {
    if (value) manualExpiry[key] = value;
    else delete manualExpiry[key];
    savePreferences();
    editor = null;
    if (value) selectedDay = value;
    updateCalendar();
    tick();
  }
  row.replaceChildren();
  if (info) {
    add(row, "b", t.expires + " " + info.date);
    add(row, "span", info.relative, "badge " + info.urgency);
    add(row, "small", info.tag, "badge");
  } else {
    add(row, "small", sub.status === "created_only" && sub.startedAt != null ?
      t.created.replace("{date}", localDay(sub.startedAt)) : t.noExpiry);
  }
  if (info?.official || !accountKey(key)) return;
  function editDate() {
    row.replaceChildren();
    const input = add(row, "input");
    input.type = "date";
    input.min = "0001-01-01";
    input.max = "9999-12-31";
    input.value = editor.value;
    input.addEventListener("input", () => { editor.value = input.value; });
    input.setAttribute("aria-label", account.label + " · " + t.expiry);
    action(row, t.save, () => {
      if (validDate(input.value)) return change(input.value);
      error.hidden = false;
      input.setAttribute("aria-invalid", "true");
      input.focus?.();
    }, "save");
    action(row, t.cancel, () => { editor = null; showExpiry(row, account, info); });
    const error = add(row, "small", t.invalidDate, "invalid-date");
    error.hidden = true;
    input.focus?.();
  }
  if (editor?.key === key) return editDate();
  action(row, info ? t.edit : t.addDate, () => {
    editor = {key, value: info?.date || ""};
    renderDay();
    renderDrawer();
    tick();
  });
  if (info) action(row, t.clear, () => change(""));
}

function windowName(w) {
  if (w.group === "model") return w.label + " · " + duration(w.windowDurationMins, w.kind === "weekly" ? t.week : "5h");
  if (["3p", "gemini"].includes(w.group)) {
    const group = w.group === "3p" ? "Claude/GPT" : "Gemini";
    return group + " " + (w.kind === "weekly" ? t.week : w.kind === "session" ? "5h" : w.label);
  }
  if (w.id?.startsWith("seven_day_") || w.kind === "weekly_scoped") return w.label + " · " + t.week;
  return w.kind === "weekly" ? t.weekly : w.kind === "session" ? t.session : w.label;
}

const enabled = key => Object.hasOwn(vendors, key) && !excludedProviders.has(key);
const byTime = (a, b) => a.at - b.at;
const dayDate = key => new Date(key + "T12:00:00");
const shortDay = date => date.toLocaleDateString(locale, {month: "short", day: "numeric"});
const providerFor = account => drivers[account.driver];

function filterButton(box, label, key, provider, excluded) {
  const all = key === "all";
  const button = add(box, "button", label, "chip " + provider);
  button.dataset.filter = key;
  button.setAttribute("aria-pressed", String(all ? !excluded.size : !excluded.has(key)));
  button.addEventListener("click", () => {
    if (all) excluded.clear();
    else if (!excluded.delete(key)) excluded.add(key);
    editor = null;
    savePreferences();
    updateCalendar();
    tick();
    Array.from(box.children).find(node => node.dataset.filter === key)?.focus?.();
  });
  return button;
}

function renderFilters(accounts) {
  const providers = $("filters"), group = $("account-filters");
  providers.replaceChildren();
  group.replaceChildren();
  filterButton(providers, t.all, "all", "all", excludedProviders);
  for (const [key, name] of Object.entries(vendors)) filterButton(providers, name, key, key, excludedProviders);
  group.hidden = !accounts.length;
  group.dataset.label = t.accounts;
  for (const account of accounts) {
    const provider = providerFor(account);
    const chip = filterButton(group, account.label, account.accountKey, provider, excludedAccounts);
    chip.disabled = !enabled(provider);
    chip.title = vendors[provider] + " · " + account.label;
    chip.setAttribute("aria-label", chip.title);
  }
}

// Only dated events enter this list. Keep all-day notes in local calendar time.
function collectEvents(accounts, now) {
  const entries = [];
  for (const item of [...dashboard.events || [], ...dashboard.forecasts || dashboard.dailyForecast || []]) {
    if (!enabled(item.provider) || !types.includes(item.resetType) || item.kind === "scheduled_reset") continue;
    const confirmed = item.phase === "confirmed" || item.status === "completed";
    const start = item.windowStartAt ?? item.expectedAt;
    const at = confirmed ? item.occurredAt : start ?? item.occurredAt;
    if (!Number.isFinite(at)) continue;
    const end = Math.min(item.expiresAt ?? Infinity, item.windowEndAt ?? start ?? Infinity);
    const expired = !confirmed && (item.expired || item.phase === "expired" || end <= now);
    const estimate = item.origin === "file" || item.estimateBasis === "historical_estimate";
    if (expired && item.origin === "file") continue;
    const upcoming = !confirmed && !expired && Number.isFinite(start) && ["announced", "rolling_out"].includes(item.phase);
    if (upcoming) nextChange = Math.min(nextChange, start > now ? start : end, end);
    if (confirmed && at > now) nextChange = Math.min(nextChange, at);
    const kind = expired ? "expired" : !confirmed || estimate || at > now ? "announced" :
      item.resetType === "direct_reset" ? "confirmed" : item.resetType;
    entries.push({at, day: localDay(at), provider: item.provider, kind, item, start, end,
      estimate, upcoming, confirmed: confirmed && !estimate && at <= now});
  }
  for (const account of accounts) {
    const provider = providerFor(account);
    const info = expiryInfo(account, currentDay);
    if (info) {
      const at = info.official ? account.subscription.expiresAt : dayDate(info.date).setHours(0, 0, 0, 0) / 1000;
      entries.push({at, day: info.date, kind: "expiry", provider, account, info});
    }
    for (const w of account.windows || []) {
      if (w.idle || !Number.isFinite(w.resetsAt)) continue;
      const at = w.resetsAt;
      if (at > now) nextChange = Math.min(nextChange, at);
      entries.push({at, day: localDay(at), kind: "natural", provider, account, w});
    }
    for (const credit of account.resetCredits?.credits || []) {
      if (credit.status === "available" && credit.expiresAt > now) nextChange = Math.min(nextChange, credit.expiresAt);
    }
  }
  return entries.sort(byTime);
}

function updateCalendar(now = Math.floor(Date.now() / 1000)) {
  if (!selectedDay || selectedDay === currentDay) selectedDay = localDay(now);
  currentDay = localDay(now);
  const tomorrow = new Date(now * 1000);
  nextChange = tomorrow.setHours(24, 0, 0, 0) / 1000;
  const all = (dashboard.accounts || []).filter(a => accountKey(a.accountKey) && Object.hasOwn(drivers, a.driver));
  renderFilters(all);
  const accounts = all.filter(a => enabled(providerFor(a)) && !excludedAccounts.has(a.accountKey));
  const entries = collectEvents(accounts, now);
  const confirmed = entries.filter(e => e.confirmed);
  const byDay = new Map();
  for (const entry of entries) {
    if (!byDay.has(entry.day)) byDay.set(entry.day, []);
    byDay.get(entry.day).push(entry);
  }
  scheduleData = {now, accounts, entries, byDay, latest: confirmed.at(-1),
    nearest: entries.find(e => e.w && e.at > now),
    forecast: entries.find(e => e.upcoming && !e.estimate)};
  renderSummary($("confirmed"), "confirmed", scheduleData.latest);
  renderSummary($("forecast"), "announced", scheduleData.forecast);
  renderStats(confirmed, now);
  renderMonth();
  renderDay();
  renderSources();
  renderDrawer();
  renderIncidents();
  const primary = all.find(a => a.primaryAccount && a.driver === "codex");
  $("personal").hidden = !enabled("openai") || excludedAccounts.has(primary?.accountKey);
  $("windows").hidden = Boolean(primary);
}

function selectDay(day) {
  if (!validDate(day)) return;
  editor = null;
  selectedDay = day;
  renderMonth();
  renderDay();
  renderDrawer();
  $("timeline").scrollTop = 0;
  tick();
}

for (const [id, step] of [["prev", -1], ["next", 1], ["today", 0]]) {
  $(id).addEventListener("click", () => {
    if (!scheduleData) return;
    const date = dayDate(selectedDay);
    date.setMonth(date.getMonth() + step, 1);
    selectDay(step ? dateKey(date) : currentDay);
  });
}

function quote(parent, item) {
  const handle = item.authorHandle;
  const people = sources[item.provider].people;
  const name = people.find(([, id]) => id.toLowerCase() === handle?.toLowerCase())?.[0] ||
    (item.sourceLabel !== handle && item.sourceLabel) || vendors[item.provider];
  const box = add(parent, "div", "", "quote");
  const author = add(box, "div", "", "line");
  add(author, "b", name);
  if (handle) add(author, "small", handle);
  const summary = localized(item, "summary") || item.summaryZh;
  if (summary) add(box, "p", summary);
  if (item.summary && item.summaryZh && item.summary !== item.summaryZh) {
    const details = add(box, "details");
    add(details, "summary", t.original);
    add(details, "p", locale === "en" ? item.summaryZh : item.summary);
  }
  const footer = add(box, "div", "", "row");
  add(footer, "small", timestamp(item.occurredAt));
  openSource(footer, item.sourceUrl, /^https:\/\/(x|twitter)\.com\//.test(item.sourceUrl) ? t.onX : t.source);
}

function timeWindow(entry) {
  let when = timestamp(entry.start ?? entry.at);
  const end = entry.item.windowEndAt;
  if (end && entry.start !== end) when += " – " + timestamp(end);
  return when;
}

function countdown(parent, entry) {
  const clock = add(parent, "strong", "", "countdown");
  const waiting = entry.start > scheduleData.now;
  clock.dataset.reset = waiting ? entry.start : entry.end;
  clock.dataset.prefix = waiting ? t.starts : t.ends;
}

function renderSummary(box, kind, entry) {
  box.replaceChildren();
  const heading = add(box, "h2", t[kind], "signal " + kind + (kind === "announced" && entry ? " cr-dot-live" : ""));
  if (!entry) {
    add(box, "strong", dashboard.cloudAvailable === false ? t.offlineFeed :
      kind === "confirmed" ? t.noConfirmed : t.none, "headline");
    const next = scheduleData.nearest;
    if (kind === "announced" && next) {
      action(box, t.nearest + " · " + next.account.label + " · " + shortTime(next.at), () => selectDay(next.day), "footnote");
    }
    return;
  }
  const {item, provider, day} = entry;
  add(heading, "span", vendors[provider], "badge " + provider);
  if (item.resetType !== "direct_reset") add(heading, "span", t[item.resetType], "badge " + item.resetType);
  action(box, shortDay(dayDate(day)) + " · " + localized(item, "title"), () => selectDay(day), "headline");
  if (entry.upcoming) {
    add(box, "p", timeWindow(entry));
    countdown(box, entry);
  }
  const note = localized(item, "receiptNote");
  if (note) add(box, "p", note, "note");
  if (item.sourceUrl || item.summary || item.summaryZh) {
    const post = add(box, "details");
    add(post, "summary", t.post);
    quote(post, item);
  }
}

function renderStats(confirmed, now) {
  const recent = confirmed.filter(e => e.at >= now - 90 * 86400);
  const automatic = recent.filter(e => e.item.resetType === "direct_reset");
  const gaps = automatic.slice(1).map((e, i) => (e.at - automatic[i].at) / 86400).sort((a, b) => a - b);
  const center = Math.floor(gaps.length / 2);
  const median = gaps.length ? (gaps[center] + gaps[Math.floor((gaps.length - 1) / 2)]) / 2 : null;
  const days = new Intl.NumberFormat(locale, {style: "unit", unit: "day", maximumFractionDigits: 2});
  const credits = recent.filter(e => e.item.resetType === "reset_credit").length;
  const stats = dashboard.stats;
  // The feed caps individual records. Its aggregate counts cover all providers only.
  const totals = !excludedProviders.size && dashboard.events?.length >= 100 && stats?.total > recent.length;
  const values = [[t.automatic, t.times.replace("{n}", totals ? stats.directReset : automatic.length)],
    [t.issued, t.times.replace("{n}", totals ? stats.resetCredit : credits)],
    [t.median, median == null ? "—" : days.format(median)],
    [t.last, automatic.length ? shortDay(dayDate(automatic.at(-1).day)) : "—"]];
  const box = $("stats");
  box.replaceChildren();
  for (const [label, value] of values) {
    const cell = add(box, "div");
    add(cell, "small", label);
    add(cell, "strong", dashboard.cloudAvailable === false ? "—" : value);
  }
}

function pillLabel(e) {
  if (e.account) return e.w ? t.shortNatural : t.shortExpiry;
  const type = {confirmed: t.shortReset, announced: t.shortForecast, reset_credit: t.shortCredit};
  return vendors[e.provider] + " " + (e.estimate ? t.local : type[e.kind] || t[e.kind]);
}

function renderMonth() {
  const date = dayDate(selectedDay);
  date.setDate(1);
  const prefix = selectedDay.slice(0, 7);
  $("month").textContent = date.toLocaleDateString(locale, {year: "numeric", month: "long"});
  const month = scheduleData.entries.filter(e => e.day.startsWith(prefix));
  const counts = [[t.automatic, "confirmed"], [t.issued, "reset_credit"], [t.natural, "natural"], [t.expiry, "expiry"]];
  $("month-summary").textContent = counts.map(([label, kind], i) => {
    const n = month.filter(e => e.kind === kind && (e.account || e.confirmed)).length;
    return label + " " + (i < 2 ? t.times : t.entries).replace("{n}", n);
  }).join(" · ");
  const box = $("calendar");
  box.replaceChildren();
  const offset = (date.getDay() + 6) % 7;
  const end = dayDate(selectedDay);
  end.setMonth(end.getMonth() + 1, 0);
  const length = Math.ceil((offset + end.getDate()) / 7) * 7;
  date.setDate(1 - offset);
  for (let i = 0; i < 7; i++) {
    add(box, "small", new Date(2024, 0, i + 1).toLocaleDateString(locale, {weekday: "short"}));
  }
  for (let i = 0; i < length; i++, date.setDate(date.getDate() + 1)) {
    const key = dateKey(date), events = scheduleData.byDay.get(key) || [];
    // Surface distinct kinds before repeating a busy account's windows.
    const distinct = [...new Set(events.map(e => e.kind))].map(kind => events.find(e => e.kind === kind));
    const visible = [...distinct, ...events.filter(e => !distinct.includes(e))].slice(0, 3);
    const cell = add(box, "button", "", "day " + (visible[0]?.kind || "plain") + (key.startsWith(prefix) ? "" : " outside"));
    cell.dataset.day = key;
    cell.disabled = !validDate(key);
    if (key === currentDay) cell.setAttribute("aria-current", "date");
    cell.setAttribute("aria-pressed", String(key === selectedDay));
    const number = add(cell, "span", String(date.getDate()), "number");
    if (events.length > visible.length) add(number, "small", "+" + (events.length - visible.length));
    for (const event of visible) {
      const label = pillLabel(event);
      const pill = add(cell, "span", label, "pill " + event.kind);
      pill.dataset.compact = label.replace("Antigravity ", "AG ");
    }
    cell.title = [key, ...events.map(e => pillLabel(e) + (e.account ? " · " + e.account.label : ""))].join(" · ");
    cell.setAttribute("aria-label", cell.title);
    cell.addEventListener("click", () => {
      selectDay(key);
      Array.from(box.children).find(n => n.dataset.day === key)?.focus?.({preventScroll: true});
    });
  }
  const legend = $("legend");
  legend.replaceChildren();
  for (const [kind, label] of [["confirmed", t.auto], ["announced", t.announced], ["reset_credit", t.cards],
    ["natural", t.natural], ["expiry", t.expiry], ["promo_boost", t.promo_boost], ["incident_compensation", t.incident_compensation]]) {
    add(legend, "small", label, "signal " + kind);
  }
}

function eventCard(e) {
  const card = add($("timeline"), "article", "", "entry");
  const head = add(card, "div", "", "line");
  const label = e.estimate ? t.local : e.kind === "reset_credit" ? t.cards : t[e.kind];
  add(head, "span", label, "badge signal " + e.kind + (e.upcoming ? " cr-dot-live" : ""));
  add(head, "span", vendors[e.provider], "badge " + e.provider);
  if (e.account) renderAccount(card, head, e);
  else renderPublic(card, head, e);
}

function renderPublic(card, head, e) {
  const {item} = e;
  if (e.kind !== item.resetType && item.resetType !== "direct_reset") add(head, "span", t[item.resetType], "badge " + item.resetType);
  if (item.phase === "rolling_out" && e.upcoming) add(head, "small", t.rolling_out);
  if (item.origin !== "file") {
    add(card, "h3", localized(item, "title"));
    add(card, "small", [item.authorHandle || item.sourceLabel, timestamp(item.occurredAt)].filter(Boolean).join(" · "));
  }
  const note = localized(item, "receiptNote");
  if (e.start != null || !note) add(card, "p", timeWindow(e));
  if (e.upcoming) countdown(card, e);
  const scope = item.scopeKnown ? localized(item, "scope") : t.scopeUnknown;
  const basis = [t[item.estimateBasis], scope].filter(Boolean).join(" · ");
  if (basis) add(card, "small", basis);
  if (note) add(card, "p", note, "note");
  if (item.origin !== "file") quote(card, item);
}

function renderAccount(card, head, e) {
  const {account, info, w} = e;
  add(head, "b", account.label);
  const plan = account.subscription?.planType || account.planType;
  if (plan && plan !== "unknown") {
    const title = {prolite: "Pro Lite", promax: "Pro Max", self_serve_business_prolite: "Business Pro Lite"}[plan];
    add(head, "span", title || plan.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()), "badge plan");
  }
  if (info) {
    showExpiry(add(card, "div", "", "line expiry-row"), account, info);
    return;
  }
  const credits = account.resetCredits;
  const stale = credits?.stale || credits?.credits?.some(c =>
    c.status === "available" && c.expiresAt != null && c.expiresAt <= scheduleData.now);
  if (credits?.availableCount > 0 && !stale) add(head, "span", t.cards + " × " + credits.availableCount, "badge reset_credit");
  const heading = add(card, "div", "", "row");
  const title = windowName(w);
  add(heading, "b", title);
  add(heading, "b", w.remainingPercent + "% " + t.remaining);
  const bar = add(card, "progress", "", w.remainingPercent <= 15 ? "low" : "");
  bar.max = 100;
  bar.value = w.remainingPercent;
  bar.setAttribute("aria-label", title + " · " + t.remaining);
  const row = add(card, "div", "", "row");
  add(row, "small", new Date(w.resetsAt * 1000).toLocaleTimeString(locale, {hour12: false}));
  add(row, "strong", "", "countdown").dataset.reset = w.resetsAt;
}

function renderDay() {
  const heading = $("day-heading"), date = dayDate(selectedDay);
  heading.replaceChildren();
  add(heading, "h2", shortDay(date));
  if (selectedDay === currentDay) add(heading, "span", t.dayToday, "badge natural");
  add(heading, "small", String(date.getFullYear()));
  const box = $("timeline");
  box.replaceChildren();
  const {byDay, latest, nearest} = scheduleData;
  for (const event of byDay.get(selectedDay) || []) eventCard(event);
  if (!box.children.length) {
    const empty = add(box, "div", "", "empty");
    add(empty, "p", t.empty);
    if (latest) action(empty, t.latest, () => selectDay(latest.day));
    if (nearest) action(empty, t.nearest, () => selectDay(nearest.day));
  }
}

function renderSources() {
  const box = $("sources");
  box.replaceChildren();
  box.hidden = !Object.keys(vendors).some(enabled);
  if (box.hidden) return;
  add(box, "h3", t.sources);
  for (const [provider, {host, people}] of Object.entries(sources)) {
    if (!enabled(provider)) continue;
    const row = add(box, "div", "", "line");
    add(row, "b", vendors[provider], provider);
    const state = dashboard.providers?.[provider]?.status;
    const status = ["operational", "degraded", "outage"].includes(state) ? state : "offline";
    add(row, "small", t[status], "signal " + status);
    openSource(row, "https://" + host + "/", host);
    const links = add(box, "div", "", "line handles");
    for (const [name, handle] of people) openSource(links, "https://x.com/" + handle.slice(1), name + " " + handle);
  }
}

function renderDrawer() {
  const box = $("unscheduled");
  box.replaceChildren();
  for (const account of scheduleData.accounts) {
    const info = expiryInfo(account, currentDay);
    const idle = (account.windows || []).filter(w => w.idle || w.resetsAt == null);
    const problem = ["unauthenticated", "unsupported", "error"].includes(account.status);
    if (info?.official && !idle.length && !problem) continue;
    const row = add(box, "div", "", "detail");
    add(row, "b", vendors[providerFor(account)] + " · " + account.label);
    if (problem) add(row, "p", t[account.status]);
    for (const w of idle) add(row, "p", windowName(w) + " · " + (w.idle ? t.idle : t.noTime));
    if (!info) showExpiry(add(row, "div", "", "line expiry-row"), account, null);
    else if (!info.official) action(row, t.noteDate + " · " + info.date, () => selectDay(info.date));
  }
  const other = dashboard.otherInstances || [];
  if (other.length && !excludedProviders.size) add(box, "p", t.others + other.map(a => a.label).join(" · "));
  $("manage").hidden = !box.children.length;
}

function renderIncidents() {
  const incidents = $("incidents");
  incidents.replaceChildren();
  for (const item of dashboard.incidents || []) {
    if (!enabled(item.provider)) continue;
    const row = add(incidents, "div", "", "detail");
    const info = add(row, "div", "", "line");
    add(info, "b", vendors[item.provider]);
    add(info, "small", timestamp(item.occurredAt));
    add(info, "small", ["resolved", "postmortem"].includes(item.status) ? t.resolved : t.active);
    openSource(info, item.sourceUrl);
    add(row, "h3", item.title);
    if (item.summary) add(row, "p", item.summary);
  }
  if (!incidents.children.length) add(incidents, "p", t.noIncidents, "detail");
}

function render(data) {
  dashboard = data;
  const stamp = data.checkedAt ? t.updated + " " + timestamp(data.checkedAt) : t.unavailable;
  $("status").textContent = stamp + (data.cloudAvailable === false ? " · " + t.offlineFeed : "");
  updateCalendar();
  $("bonus").hidden = true;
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
    if (!$("windows").hidden) {
      gauge("primary", main.primary);
      gauge("secondary", main.secondary);
    }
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

      if ([0, 300, 900, 1800].includes(init.state?.interval)) $("interval").value = String(init.state.interval);
      const {excludedProviders: providers, excludedAccounts: accounts} = init.state || {};
      if (Array.isArray(providers)) for (const key of providers) {
        if (typeof key === "string" && Object.hasOwn(vendors, key)) excludedProviders.add(key);
      }
      if (Array.isArray(accounts)) for (const key of accounts) {
        if (accountKey(key)) excludedAccounts.add(key);
      }
      for (const [key, date] of Object.entries(init.state?.manualExpiry || {})) {
        if (accountKey(key) && validDate(date)) manualExpiry[key] = date;
      }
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
    if (!dashboard.checkedAt) {
      dashboard.cloudAvailable = false;
      updateCalendar();
    }
  } finally {
    busy = $("refresh").disabled = false;
    schedule();
  }
}

function schedule() {
  clearTimeout(timer);
  if (!visible || document.hidden) return;
  tick();
  const ms = Number($("interval").value) * 1000;
  if (!busy && (!lastAttempt || (ms && Date.now() - lastAttempt >= ms))) refresh();
  timer = setTimeout(schedule, 1000);
}

localize(document.documentElement.lang || globalThis.navigator?.language || "en");
$("refresh").addEventListener("click", () => refresh(true));
$("interval").addEventListener("change", () => {
  savePreferences();
  schedule();
});
document.addEventListener("visibilitychange", schedule);
schedule();
