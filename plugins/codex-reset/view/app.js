"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let sequence = 0, visible = true, busy = false, initialized = false;
let lastAttempt = 0, timer, parentOrigin;
const filters = {filters: "all", types: "all"};
let dashboard = {}, nextChange = Infinity, historyItems = [], upcoming = [], selectedDay = "";
let month = new Date(Date.now());
month = new Date(month.getFullYear(), month.getMonth(), 1);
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

const vendors = {openai: "OpenAI", anthropic: "Anthropic", google: "Google"};
const types = ["direct_reset", "reset_credit", "promo_boost", "incident_compensation"];
const strings = {
  "en": {
    title: "Bonus Reset Forecast",
    t3Accounts: "T3 accounts · Recurring resets and subscription expiry",
    localAccounts: "Local accounts · Recurring resets and subscription expiry",
    accountCount: "{n} accounts", singleAccount: "1 account", nextReset: "Next reset", nextExpiry: "Expiry",
    natural: "Recurring reset", expiry: "Subscription expiry", accountDates: "+ Account dates",
    verified: "Official", trial: "Trial", noteDate: "Local note", edit: "Edit", clear: "Clear",
    addDate: "+ Add expiry date", save: "Save", cancel: "Cancel", invalidDate: "Enter a valid date",
    saveFailed: "Couldn’t save changes. Try again.", daysLeft: "{n} days left", today: "Expires today",
    daysPast: "Expired {n} days ago", created: "Started {date} · Expiry not returned", noExpiry: "Expiry not provided",
    idle: "Full · Starts on first use", session: "5h session", weekly: "7-day cycle", week: "7d",
    unauthenticated: "Sign-in required", unsupported: "Usage not supported", error: "Usage unavailable",
    others: "Other enabled instances (metered or no recurring reset) · ",
    subtitle: "Bonus resets / Reset credits / Temporary boosts / Outage compensation",
    forecast: "Upcoming and active bonus resets",
    events: "Bonus reset history",
    stats: "Confirmed in the last 90 days",
    calendar: "Reset calendar",
    prev: "Previous month",
    next: "Next month",
    watch: "Quota and capacity incidents",
    personal: "Local Codex usage and reset credits",
    none: "No new official bonus reset forecast",
    official: "Official announcements",
    noHistory: "No matching bonus resets",
    noIncidents: "No related incidents reported",
    local: "Local estimate",
    source: "View source ↗",
    openFailed: "Couldn’t open · Retry",
    all: "All",
    direct_reset: "Automatic reset",
    auto: "Automatic reset",
    reset_credit: "Reset credit",
    cards: "Reset credits",
    promo_boost: "Temporary boost",
    incident_compensation: "Outage compensation",
    announced: "Announced",
    rolling_out: "Rolling out",
    confirmed: "Delivery confirmed",
    official_exact: "Official time",
    official_window: "Official window",
    historical_estimate: "Historical estimate",
    scopeUnknown: "Scope to be confirmed",
    starts: "Starts in",
    ends: "Window ends in",
    provider: "Provider",
    type: "Reset type",
    recent: "Total confirmed",
    automatic: "Automatic bonus resets",
    median: "Median interval",
    since: "Since last reset",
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
    t3Accounts: "T3 已登录账号 · 自然重置与订阅到期", localAccounts: "本机账号 · 自然重置与订阅到期",
    accountCount: "{n} 个账号", nextReset: "最近重置", nextExpiry: "最近到期",
    natural: "自然重置", expiry: "订阅到期", accountDates: "+ 账号日程",
    verified: "官方", trial: "试用", noteDate: "本机备注", edit: "修改", clear: "清除",
    addDate: "+ 补录到期日", save: "保存", cancel: "取消", invalidDate: "请输入有效日期",
    saveFailed: "保存失败，请重试。", daysLeft: "剩 {n} 天", today: "今日到期", daysPast: "已过期 {n} 天",
    created: "起订 {date} · 上游未返回到期日", noExpiry: "上游未提供到期日",
    idle: "满额 · 待使用触发", session: "5h 短期", weekly: "7天 周期", week: "7天",
    unauthenticated: "需要登录", unsupported: "暂不支持用量查询", error: "用量暂不可用",
    others: "其他已启用实例（按量/无周期重置）：",
    subtitle: "非自然额外重置 / 重置卡 / 限时加赠 / 故障补偿",
    forecast: "未来与进行中的额外重置预告",
    events: "历史非自然重置时间线",
    stats: "近 90 天非自然重置统计",
    calendar: "月度重置日历",
    prev: "上个月",
    next: "下个月",
    watch: "上游限额与容量故障观察",
    personal: "本机 Codex 常规额度与重置卡（辅助）",
    none: "当前暂无新的官方额外重置预告",
    official: "官方公告",
    noHistory: "暂无符合条件的额外重置记录",
    noIncidents: "暂无相关故障记录",
    local: "本地推算",
    source: "查看原帖 ↗",
    openFailed: "打开失败，重试",
    all: "全部",
    direct_reset: "全员自动重置",
    auto: "自动重置",
    reset_credit: "额外重置卡",
    cards: "重置卡",
    promo_boost: "限时加赠",
    incident_compensation: "故障补偿",
    announced: "预告中",
    rolling_out: "发放中",
    confirmed: "已确认到账",
    official_exact: "官方精确",
    official_window: "官方区间",
    historical_estimate: "历史推算",
    scopeUnknown: "范围待明确",
    starts: "距开始",
    ends: "距区间结束",
    provider: "服务商",
    type: "重置类型",
    recent: "近 90 天总计",
    automatic: "自动额外重置",
    median: "历史间隔中位数",
    since: "距上次",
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
    t3Accounts: "T3 已登入帳號 · 例行重設與訂閱到期", localAccounts: "本機帳號 · 例行重設與訂閱到期",
    accountCount: "{n} 個帳號", nextReset: "最近重設", nextExpiry: "最近到期",
    natural: "例行重設", expiry: "訂閱到期", accountDates: "+ 帳號行程",
    verified: "官方", trial: "試用", noteDate: "本機備註", edit: "修改", clear: "清除",
    addDate: "+ 補登到期日", save: "儲存", cancel: "取消", invalidDate: "請輸入有效日期",
    saveFailed: "儲存失敗，請再試一次。", daysLeft: "剩 {n} 天", today: "今日到期", daysPast: "已過期 {n} 天",
    created: "起訂 {date} · 上游未回傳到期日", noExpiry: "上游未提供到期日",
    idle: "滿額 · 使用後開始計時", session: "5h 短期", weekly: "7天 週期", week: "7天",
    unauthenticated: "需要登入", unsupported: "暫不支援用量查詢", error: "用量暫時無法取得",
    others: "其他已啟用執行個體（按量/無週期重設）：",
    subtitle: "非例行額外重設 / 重設卡 / 限時加贈 / 故障補償",
    forecast: "即將開始與進行中的額外重設預告",
    events: "額外重設時間軸",
    stats: "近 90 天額外重設統計",
    calendar: "每月重設日曆",
    prev: "上個月",
    next: "下個月",
    watch: "上游限額與容量異常觀察",
    personal: "本機 Codex 一般額度與重設卡（輔助）",
    none: "目前沒有新的官方額外重設預告",
    official: "官方公告",
    noHistory: "沒有符合條件的額外重設紀錄",
    noIncidents: "暫無相關異常紀錄",
    local: "本機推估",
    source: "查看原文 ↗",
    openFailed: "開啟失敗，重試",
    all: "全部",
    direct_reset: "全員自動重設",
    auto: "自動重設",
    reset_credit: "額外重設卡",
    cards: "重設卡",
    promo_boost: "限時加贈",
    incident_compensation: "故障補償",
    announced: "已預告",
    rolling_out: "發放中",
    confirmed: "已確認入帳",
    official_exact: "官方精確",
    official_window: "官方區間",
    historical_estimate: "歷史推估",
    scopeUnknown: "適用範圍待確認",
    starts: "距開始",
    ends: "距區間結束",
    provider: "服務商",
    type: "重設類型",
    recent: "近 90 天總計",
    automatic: "自動額外重設",
    median: "歷史間隔中位數",
    since: "距上次",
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
  $("forecast-title").textContent = t.forecast;
  $("events-title").textContent = t.events;
  $("personal-title").textContent = t.personal;
  $("subtitle").textContent = Object.values(vendors).join(" · ") + "  ·  " + t.subtitle;
  $("zone").textContent = Intl.DateTimeFormat().resolvedOptions().timeZone;
  for (const key of ["watch", "stats", "calendar"]) $(key + "-title").textContent = t[key];
  for (const key of ["prev", "next"]) $(key).setAttribute("aria-label", t[key]);
  const short = {direct_reset: t.auto, reset_credit: t.cards};
  for (const group of ["filters", "types"]) {
    const box = $(group);
    box.setAttribute("aria-label", group === "filters" ? t.provider : t.type);
    box.replaceChildren();
    for (const key of ["all", ...(group === "filters" ? Object.keys(vendors) : types)]) {
      const chip = add(box, "button", vendors[key] || short[key] || t[key]);
      chip.dataset.filter = key;
      chip.addEventListener("click", () => {
        filters[group] = key;
        timeline();
      });
    }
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
  if (now >= nextAccountChange) showAccounts();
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

function itemTime(item) {
  return item.phase === "confirmed" ? item.occurredAt : item.windowStartAt || item.expectedAt || item.occurredAt;
}

function dateKey(date) {
  return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(n => String(n).padStart(2, "0")).join("-");
}

function itemDay(item) {
  return dateKey(new Date(itemTime(item) * 1000));
}

function showItem(box, item, now) {
  const card = add(box, "article", "", now ? "hero" : "entry");
  const head = add(card, "div", "", "row");
  const tags = add(head, "div", "", "line");
  add(tags, "b", vendors[item.provider]);
  const scope = localized(item, "scope");
  const label = item.resetType === "direct_reset" && (!scope || !item.scopeKnown) ? t.auto : t[item.resetType];
  add(tags, "span", label, "badge " + item.resetType);
  add(tags, "span", t[item.phase], "badge " + item.phase);
  const start = item.windowStartAt || item.expectedAt;
  if (now) {
    const clock = add(head, "strong", "", "countdown");
    clock.dataset.reset = start > now ? start : item.windowEndAt;
    clock.dataset.prefix = start > now ? t.starts : t.ends;
  }
  add(card, "h3", item.origin === "file" ? t.local : localized(item, "title"));
  const meta = add(card, "div", "", "line");
  let when = timestamp(start || item.occurredAt);
  if (item.windowEndAt && item.windowEndAt !== start) when += " – " + timestamp(item.windowEndAt);
  add(meta, "span", when);
  if (start && t[item.estimateBasis]) add(meta, "small", t[item.estimateBasis], "basis");
  add(meta, "small", item.scopeKnown && scope ? scope : t.scopeUnknown);
  const summary = localized(item, "summary");
  if (summary) add(card, "p", summary);
  const note = localized(item, "receiptNote");
  if (note) add(card, "p", note, "note");
  const byline = add(card, "div", "", "line byline");
  const author = item.authorHandle;
  const name = item.sourceLabel || (author === "@thsottiaux" ? "Tibo" : "");
  if (author || name) add(byline, "small", name && author && author !== name ? name + " (" + author + ")" : author || name);
  openSource(byline, item.sourceUrl);
}

function timeline() {
  const box = $("timeline");
  box.replaceChildren();
  for (const group of Object.keys(filters)) {
    for (const chip of $(group).children) chip.setAttribute("aria-pressed", String(chip.dataset.filter === filters[group]));
  }
  $("date-filter").hidden = !selectedDay;
  $("date-filter").textContent = selectedDay + " ×";
  const items = selectedDay ? [...upcoming, ...historyItems] : historyItems;
  for (const item of items) {
    if (selectedDay && selectedDay !== itemDay(item)) continue;
    if (filters.filters !== "all" && filters.filters !== item.provider) continue;
    if (filters.types !== "all" && filters.types !== item.resetType) continue;
    showItem(box, item);
  }
  if (!box.children.length) add(box, "p", t.noHistory, "empty");
}

const providers = {codex: "OpenAI Codex", antigravity: "Google Antigravity", claudeAgent: "Anthropic Claude"};
const accountKey = key => typeof key === "string" && /^[a-f0-9]{16}$/.test(key);
const manualExpiry = Object.create(null);
let showAccountDates = true, accountDays = new Map(), nextAccountChange = Infinity;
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
  const state = {interval: Number($("interval").value), showAccountDates, manualExpiry: {...manualExpiry}};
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
    showAccounts();
    calendar();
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
  action(row, info ? t.edit : t.addDate, () => {
    row.replaceChildren();
    const input = add(row, "input");
    input.type = "date";
    input.value = info?.date || "";
    input.setAttribute("aria-label", account.label + " · " + t.expiry);
    action(row, t.save, () => {
      if (validDate(input.value)) return change(input.value);
      error.hidden = false;
      input.setAttribute("aria-invalid", "true");
      input.focus?.();
    }, "save");
    action(row, t.cancel, () => showExpiry(row, account, info));
    const error = add(row, "small", t.invalidDate, "invalid-date");
    error.hidden = true;
    input.focus?.();
  });
  if (info) action(row, t.clear, () => change(""));
}

function windowName(w) {
  if (["3p", "gemini"].includes(w.group)) {
    const group = w.group === "3p" ? "Claude/GPT" : "Gemini";
    return group + " " + (w.kind === "weekly" ? t.week : w.kind === "session" ? "5h" : w.label);
  }
  if (w.id?.startsWith("seven_day_") || w.kind === "weekly_scoped") return w.label + " · " + t.week;
  return w.kind === "weekly" ? t.weekly : w.kind === "session" ? t.session : w.label;
}

function showAccountWindow(card, w, label) {
  const box = add(card, "div", "", "account-window detail" + (w.remainingPercent <= 15 ? " low" : ""));
  const heading = add(box, "div", "", "row");
  add(heading, "b", label);
  add(heading, "b", w.remainingPercent + "% " + t.remaining);
  const bar = add(box, "progress");
  bar.max = 100;
  bar.value = w.remainingPercent;
  bar.setAttribute("aria-label", label + " · " + t.remaining);
  if (w.idle || (w.resetsAt == null && w.remainingPercent === 100)) {
    add(box, "small", t.idle);
  } else if (w.resetsAt != null) {
    const row = add(box, "div", "", "row");
    add(row, "small", shortTime(w.resetsAt));
    add(row, "small", "", "countdown").dataset.reset = w.resetsAt;
  } else add(box, "small", t.noTime);
}

function showAccounts() {
  const accounts = dashboard.accounts || [], other = dashboard.otherInstances || [];
  const grid = $("accounts"), summary = $("account-summary");
  grid.replaceChildren();
  summary.replaceChildren();
  accountDays = new Map();
  $("accounts-panel").hidden = !accounts.length && !other.length;
  $("accounts-title").textContent = dashboard.accountsSource === "t3" ? t.t3Accounts : t.localAccounts;
  $("other-instances").hidden = !other.length;
  $("other-instances").textContent = other.length ? t.others + other.map(a => a.label).join(" · ") : "";
  const now = Math.floor(Date.now() / 1000), today = localDay(now);
  const tomorrow = new Date(Date.now());
  tomorrow.setHours(24, 0, 0, 0);
  nextAccountChange = tomorrow.getTime() / 1000;
  let nearest = Infinity, expiry;
  function mark(day, type, text) {
    if (!accountDays.has(day)) accountDays.set(day, []);
    accountDays.get(day).push({type, text});
  }
  for (const account of accounts) {
    const card = add(grid, "article", "", "account-card");
    const head = add(card, "div", "", "line");
    add(head, "span", providers[account.driver], "badge provider");
    add(head, "h3", account.label);
    const plan = account.subscription?.planType || account.planType;
    if (plan && plan !== "unknown") {
      const title = {prolite: "Pro Lite", promax: "Pro Max", self_serve_business_prolite: "Business Pro Lite"}[plan];
      add(head, "span", title || plan.replaceAll("_", " ").replace(/\b\w/g, c => c.toUpperCase()), "badge plan");
    }
    if (["unauthenticated", "unsupported", "error"].includes(account.status)) {
      add(head, "span", t[account.status], "badge soon");
    }
    const count = account.resetCredits?.availableCount;
    if (count > 0 && !account.resetCredits.stale) add(head, "span", t.cards + " × " + count, "badge reset_credit");
    const info = expiryInfo(account, today);
    showExpiry(add(card, "div", "", "line expiry-row"), account, info);
    if (info) {
      if (!expiry || info.date < expiry.date) expiry = info;
      mark(info.date, "expiry", account.label + " · " + t.expiry + " · " + info.tag);
    }
    for (const w of account.windows || []) {
      const label = windowName(w);
      showAccountWindow(card, w, label);
      if (w.resetsAt != null && !w.idle) {
        if (w.resetsAt > now) nearest = Math.min(nearest, w.resetsAt);
        mark(localDay(w.resetsAt), "natural", account.label + " · " + label + " · " + t.natural + " " + shortTime(w.resetsAt).slice(-5));
      }
    }
  }
  add(summary, "span", accounts.length === 1 && t.singleAccount || t.accountCount.replace("{n}", accounts.length), "badge");
  if (Number.isFinite(nearest)) {
    nextAccountChange = Math.min(nextAccountChange, nearest);
    add(summary, "span", t.nextReset + " " + shortTime(nearest), "badge natural");
  }
  if (expiry) add(summary, "span", t.nextExpiry + " " + expiry.date + " · " + expiry.relative, "badge " + expiry.urgency);
}

function dayDetail() {
  const strip = $("day-detail");
  strip.replaceChildren();
  const entries = showAccountDates && accountDays.get(selectedDay);
  strip.hidden = !entries?.length;
  for (const entry of entries || []) add(strip, "div", entry.text, "key " + entry.type);
}

$("account-dates").addEventListener("click", () => {
  showAccountDates = !showAccountDates;
  savePreferences();
  calendar();
});

function calendar() {
  const box = $("calendar");
  box.replaceChildren();
  const year = month.getFullYear(), index = month.getMonth();
  $("month").textContent = month.toLocaleDateString(locale, {year: "numeric", month: "long"});
  const toggle = $("account-dates");
  toggle.hidden = !dashboard.accounts?.length;
  toggle.textContent = t.accountDates;
  toggle.setAttribute("aria-pressed", String(showAccountDates));
  const overlay = showAccountDates && !toggle.hidden;
  const short = {direct_reset: t.auto, reset_credit: t.cards};
  $("legend").replaceChildren();
  for (const type of overlay ? [...types, "natural", "expiry"] : types) {
    add($("legend"), "small", short[type] || t[type], "key " + type);
  }
  dayDetail();
  const marks = new Map();
  if (overlay) {
    for (const [day, entries] of accountDays) marks.set(day, new Set(entries.map(e => e.type)));
  }
  for (const item of [...upcoming, ...historyItems]) {
    const key = itemDay(item);
    if (!marks.has(key)) marks.set(key, new Set());
    marks.get(key).add(item.resetType);
  }
  for (let i = 0; i < 7; i++) {
    const weekday = new Date(2024, 0, 1 + i);
    add(box, "small", weekday.toLocaleDateString(locale, {weekday: "short"}));
  }
  for (let i = 0; i < (month.getDay() + 6) % 7; i++) add(box, "span");
  const today = dateKey(new Date(Date.now()));
  for (let d = 1; d <= new Date(year, index + 1, 0).getDate(); d++) {
    const key = dateKey(new Date(year, index, d));
    const button = add(box, "button", String(d));
    button.dataset.day = key;
    if (key === today) button.setAttribute("aria-current", "date");
    button.setAttribute("aria-pressed", String(key === selectedDay));
    const dots = add(button, "span", "", "dots");
    const kinds = [...(marks.get(key) || [])];
    for (const type of kinds) add(dots, "i", "", type);
    button.setAttribute("aria-label", [key, ...kinds.map(type => t[type])].join(" · "));
    button.addEventListener("click", () => {
      selectedDay = selectedDay === key ? "" : key;
      for (const node of box.children) {
        if (node.dataset.day) node.setAttribute("aria-pressed", String(node.dataset.day === selectedDay));
      }
      dayDetail();
      timeline();
    });
  }
}

for (const [id, step] of [["prev", -1], ["next", 1], ["date-filter", 0]]) {
  $(id).addEventListener("click", () => {
    selectedDay = "";
    month = new Date(month.getFullYear(), month.getMonth() + step, 1);
    calendar();
    timeline();
  });
}

function showStats() {
  const stats = dashboard.stats || {};
  const box = $("stats");
  box.replaceChildren();
  const days = value => value == null ? "—" : new Intl.NumberFormat(locale,
    {style: "unit", unit: "day", maximumFractionDigits: 2}).format(value);
  const median = stats.total >= 3 && stats.medianIntervalDays != null;
  const since = days(stats.daysSinceLast);
  const values = [[t.recent, stats.total], [t.automatic, stats.directReset], [t.reset_credit, stats.resetCredit],
    median ? [t.median, days(stats.medianIntervalDays)] : [t.since, since]];
  for (const [label, value] of values) {
    const cell = add(box, "div");
    add(cell, "small", label);
    add(cell, "strong", dashboard.cloudAvailable === false ? "—" : value ?? "—");
  }
  $("last").textContent = median ? t.since + " · " + since : "";
}

function showPublic(now) {
  const box = $("forecast");
  box.replaceChildren();
  upcoming = [];
  historyItems = (dashboard.events || []).filter(item => types.includes(item.resetType));
  const tomorrow = new Date(now * 1000);
  tomorrow.setHours(24, 0, 0, 0);
  nextChange = tomorrow.getTime() / 1000;
  for (const item of dashboard.forecasts || dashboard.dailyForecast || []) {
    if (!types.includes(item.resetType) || item.kind === "scheduled_reset") continue;
    const start = item.windowStartAt || item.expectedAt;
    const deadline = Math.min(item.expiresAt ?? Infinity, item.windowEndAt || start);
    if (item.phase === "confirmed" || item.status === "completed") {
      historyItems.push({...item, phase: "confirmed"});
    } else if (deadline <= now || item.expired || item.phase === "expired") {
      if (item.origin !== "file") historyItems.push({...item, phase: "expired"});
    } else if (start && ["announced", "rolling_out"].includes(item.phase)) {
      nextChange = Math.min(nextChange, start > now ? start : deadline, deadline);
      upcoming.push(item);
      showItem(box, item, now);
    }
  }
  if (!upcoming.length) {
    const empty = add(box, "div", "", "empty");
    add(empty, "b", dashboard.cloudAvailable === false ? t.offlineFeed : t.none);
    add(empty, "p", "@thsottiaux · @ajambrosino · " + t.official);
  }
  historyItems.sort((a, b) => itemTime(b) - itemTime(a));
  showStats();
  calendar();
  timeline();
  const incidents = $("incidents");
  incidents.replaceChildren();
  for (const item of dashboard.incidents || []) {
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
  showAccounts();
  showPublic(Math.floor(Date.now() / 1000));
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

      if ([0, 300, 900, 1800].includes(init.state?.interval)) $("interval").value = String(init.state.interval);
      showAccountDates = init.state?.showAccountDates !== false;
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
    if (!dashboard.checkedAt) $("forecast").textContent = t.offlineFeed;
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
