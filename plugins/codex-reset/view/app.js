"use strict";

const $ = id => document.getElementById(id);
const pending = new Map();
let sequence = 0, visible = true, busy = false, initialized = false;
let lastAttempt = 0, timer, parentOrigin;
const excludedProviders = new Set(), excludedAccounts = new Set();
let dashboard = {}, selectedDay = "", currentDay = "", entries = [], generation = 0;
let locale = "en", t;

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++sequence;
    const timeout = setTimeout(() => {
      pending.delete(id);
      reject(new Error("timeout"));
    }, params?.arguments?.scope === "accounts" ? 40000 : 20000);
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
function add(parent, tag, text = "", className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  parent.append(el);
  return el;
}

function openSource(parent, url, label) {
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
    savePreferences();
    render();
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

const words = {
  title: ["重置预告", "重設預告", "Reset Forecast"],
  subtitle: ["聚合 Codex · Antigravity · Claude 官方额度重置与本机账号重置日", "彙整 Codex · Antigravity · Claude 官方額度重設與本機帳號重設日", "Codex · Antigravity · Claude quota resets and local account dates"],
  zone: ["北京时间", "北京時間", "GMT+8"], interval: ["刷新间隔", "重新整理間隔", "Refresh interval"],
  minutes: ["分钟", "分鐘", "min"], manual: ["手动", "手動", "Manual"], refresh: ["刷新", "重新整理", "Refresh"],
  updated: ["更新于", "更新於", "Updated"], loading: ["正在更新…", "正在更新…", "Updating…"],
  pending: ["账号更新中…", "帳號更新中…", "Updating accounts…"], unavailable: ["暂不可用", "暫時無法使用", "Unavailable"],
  openFailed: ["打开失败", "開啟失敗", "Open failed"], saveFailed: ["偏好未保存", "偏好未儲存", "Preferences not saved"],
  all: ["全部", "全部", "All"], accounts: ["账号", "帳號", "Accounts"], provider: ["服务商", "服務商", "Provider"],
  confirmed: ["已确认重置", "已確認重設", "Confirmed reset"], announced: ["重置预告", "重設預告", "Forecast"],
  reset_credit: ["重置卡", "重設卡", "Credit"], promo_boost: ["限时加赠", "限時加贈", "Boost"],
  incident_compensation: ["故障补偿", "故障補償", "Compensation"], natural: ["自然重置", "例行重設", "Recurring"],
  expiry: ["订阅到期", "訂閱到期", "Expiry"], noHistory: ["暂无已确认记录", "尚無已確認紀錄", "No confirmed resets"],
  noForecast: ["下一轮暂无预告", "下一輪尚無預告", "No upcoming reset announced"],
  reset: ["重置", "重設", "Reset"], preview: ["预告", "預告", "Forecast"], originals: ["查看原帖", "查看原文", "View posts"],
  stats: ["近 90 天", "近 90 天", "Last 90 days"], direct: ["自动重置", "自動重設", "Automatic resets"],
  credit: ["发放重置卡", "發放重設卡", "Credit releases"], gap: ["自动重置间隔中位数", "自動重設間隔中位數", "Median reset interval"],
  last: ["上次自动重置", "上次自動重設", "Last automatic reset"], days: [" 天", " 天", " days"], times: [" 次", " 次", ""],
  items: [" 项", " 項", ""], calendar: ["重置日历", "重設日曆", "Reset calendar"], today: ["今天", "今天", "Today"],
  prev: ["上个月", "上個月", "Previous month"], next: ["下个月", "下個月", "Next month"],
  empty: ["这一天没有记录", "這一天沒有紀錄", "No records for this day"],
  nearest: ["最近一条相关帖子：", "最近一則相關貼文：", "Nearest post "],
  post: ["发帖", "發文", "posted"], reply: ["回复", "回覆", "Reply to"], quote: ["引用", "引用", "Quoting"],
  estimate: ["AIHOT 推算", "AIHOT 推算", "AIHOT estimate"],
  scope: ["适用：", "適用：", "For "], x: ["在 X 查看 ↗", "在 X 查看 ↗", "View on X ↗"],
  source: ["查看原帖 ↗", "查看原文 ↗", "View post ↗"], english: ["英文原文", "英文原文", "English original"],
  more: ["另有 ", "另有 ", "Another "], earliest: [" 条相关原帖，最早 ", " 則相關貼文，最早 ", " related post(s), earliest "],
  auto: ["自动重置", "自動重設", "automatic reset"], quota: ["额度重置", "額度重設", "quota reset"],
  issued: ["重置卡发放", "重設卡發放", "credit release"], session: ["5h 短期", "5h 短期", "5h session"],
  weekly: ["7 天周期", "7 天週期", "7d weekly"], until: ["距重置 ", "距重設 ", "Resets in "],
  ended: ["已过重置时间", "已過重設時間", "Reset time passed"], official: ["官方订阅到期", "官方訂閱到期", "Subscription expiry"],
  trial: ["官方试用到期", "官方試用到期", "Trial expiry"], left: ["剩 ", "剩 ", "In "],
  expired: ["已到期", "已到期", "Expired"], due: ["今日到期", "今日到期", "Due today"],
  data: ["公开重置数据来自 ", "公開重設資料來自 ", "Public reset data by "],
  verify: [" · 点击原帖核对官方原文", " · 點選原文核對官方貼文", " · Open a post to verify its source"]
};

function localize(lang) {
  locale = /^zh(-|$)/i.test(lang) ? (/tw|hk|mo|hant/i.test(lang) ? "zh-TW" : "zh-CN") : "en";
  document.documentElement.lang = locale;
  t = Object.fromEntries(Object.entries(words).map(([key, values]) => [key, values[["zh-CN","zh-TW","en"].indexOf(locale)]]));
  document.title = $("title").textContent = t.title;
  $("subtitle").textContent = t.subtitle;
  $("interval").setAttribute("aria-label", t.interval);
  Array.from($("interval").options).forEach((option, i) => {
    option.textContent = i ? [0,10,15,30][i] + " " + t.minutes : t.manual;
  });
  $("zone").textContent = t.zone;
  $("refresh-label").textContent = t.refresh;
  for (const key of ["stats", "calendar", "originals"]) $(key + "-title").textContent = t[key];
  for (const key of ["prev", "next"]) $(key).setAttribute("aria-label", t[key]);
  $("today").textContent = t.today;
  $("filters").setAttribute("aria-label", t.provider);
  $("account-filters").setAttribute("aria-label", t.accounts);
  const footer = $("footer");
  footer.replaceChildren();
  add(footer, "span", t.data);
  openSource(footer, "https://aihot.news/codex-reset", "AIHOT");
  add(footer, "span", t.verify);
}

function savePreferences() {
  const state = {interval: Number($("interval").value), excludedProviders: [...excludedProviders],
    excludedAccounts: [...excludedAccounts]};
  $("state-error").hidden = true;
  request("ui/setState", {state}).catch(() => {
    $("state-error").textContent = t.saveFailed;
    $("state-error").hidden = false;
  });
}

const pad = n => String(n).padStart(2, "0");
const accountKey = key => typeof key === "string" && /^[a-f0-9]{16}$/.test(key);
const clock = () => Math.floor(Date.now() / 1000);
const beijing = at => new Date((at + 28800) * 1000).toISOString();
const dateKey = at => beijing(at).slice(0, 10);
const timeOf = at => beijing(at).slice(11, 16);
const stamp = at => at == null ? "" : beijing(at).slice(5, 10).replace("-", "/") + " " + timeOf(at);
const toDay = date => date.toISOString().slice(0, 10);
const types = ["confirmed", "reset_credit", "announced", "natural", "expiry"];
const model = entry => vendors[entry.provider];
const ended = e => e.origin !== "aihot" && (e.windowEndAt ?? e.expiresAt ?? Infinity) <= clock();

function collectEvents(accounts) {
  const result = [];
  for (const event of [...(dashboard.events || []), ...(dashboard.forecasts || [])]) {
    if (!enabled(event.provider) || event.origin === "file" || event.expired || event.kind === "scheduled_reset") continue;
    const confirmed = event.phase === "confirmed";
    const at = confirmed ? event.occurredAt : event.windowStartAt ?? event.expectedAt ?? event.occurredAt;
    if (!Number.isFinite(at) || (!confirmed && ended(event))) continue;
    const kind = !confirmed ? "announced" : event.resetType === "direct_reset" ? "confirmed" : event.resetType;
    result.push({...event, at, kind, day: event.day || dateKey(at)});
  }
  for (const account of accounts) {
    const provider = providerFor(account);
    if (!enabled(provider) || excludedAccounts.has(account.accountKey)) continue;
    const sub = account.subscription;
    if (["official","official_trial"].includes(sub?.status) && Number.isFinite(sub.expiresAt)) {
      result.push({kind:"expiry", at:sub.expiresAt, day:dateKey(sub.expiresAt), provider, account});
    }
    for (const w of account.windows || []) {
      if (Number.isFinite(w.resetsAt)) result.push({kind:"natural", at:w.resetsAt, day:dateKey(w.resetsAt), provider, account, w});
    }
  }
  return result.sort(byTime);
}

function marker(parent, kind, label, live = false) {
  return add(parent, "span", label || t[kind], "signal " + kind + (live ? " live" : ""));
}

function heading(box, kind, entry) {
  const head = add(box, "div", "", "line");
  marker(head, kind, t[kind], kind === "announced" && !!entry);
  if (entry) add(head, "span", model(entry), "badge " + entry.provider);
  return head;
}

function scopeText(e) {
  const text = [e.audienceZh || e.scopeZh || e.scope, e.productsZh].filter(Boolean).join(" · ");
  return text ? t.scope + text : "";
}

function timing(e) {
  return e.scheduleLabel || e.estimateLabel || (e.windowStartAt ? stamp(e.windowStartAt) +
    (e.windowEndAt ? "–" + stamp(e.windowEndAt) : "") : "");
}

function renderHero(last, next) {
  const left = $("confirmed"), right = $("forecast"), posts = $("hero-posts");
  left.replaceChildren();
  right.replaceChildren();
  posts.replaceChildren();
  const offline = dashboard.cloudAvailable === false;
  heading(left, "confirmed", last);
  heading(right, "announced", next);
  add(left, "strong", last ? shortDay(dayDate(last.day)) : offline ? t.unavailable : t.noHistory, "headline");
  if (last) add(left, "p", last.receiptNoteZh || last.receiptNote || scopeText(last) || last.titleZh || last.title);
  add(right, "strong", next ? timing(next) || next.titleZh || next.title : offline ? t.unavailable : t.noForecast, "headline");
  if (next && scopeText(next)) add(right, "p", scopeText(next));
  for (const e of [last, next]) if (e?.posts?.length) renderPosts(posts, e.posts);
  $("originals").hidden = !posts.childElementCount;
}

function rounds(list) {
  const seen = new Set();
  return list.filter(e => {
    if (e.formUnclear) return false;
    if (!e.roundId) return true;
    const id = e.provider + "/" + e.kind + "/" + e.roundId;
    if (seen.has(id)) return false;
    seen.add(id);
    return true;
  });
}

function renderStats() {
  const recent = rounds(entries.filter(e => e.day >= dateKey(clock() - 89 * 86400) && e.day <= currentDay));
  const resets = recent.filter(e => e.kind === "confirmed");
  const gaps = resets.slice(1).map((e, i) => (e.at - resets[i].at) / 86400).sort((a,b) => a-b);
  const middle = Math.floor(gaps.length / 2);
  const gap = gaps.length && (gaps[middle] + gaps[Math.floor((gaps.length-1)/2)]) / 2;
  const stats = $("stats");
  stats.replaceChildren();
  for (const [key, value] of [["direct", resets.length + t.times],
    ["credit", recent.filter(e => e.kind === "reset_credit").length + t.times],
    ["gap", gaps.length ? gap.toFixed(1) + t.days : "—"], ["last", resets.length ? shortDay(dayDate(resets.at(-1).day)) : "—"]]) {
    const column = add(stats, "div");
    add(column, "small", t[key]);
    add(column, "strong", value);
  }
}

function pillLabel(e) {
  if (e.account) return t[e.kind];
  const multi = Object.keys(vendors).filter(enabled).length > 1;
  const name = multi ? (e.provider === "google" ? "AG" : model(e)) + " " : "";
  return name + (e.kind === "confirmed" && multi ? t.reset : e.kind === "announced" ? t.preview : t[e.kind]);
}

function renderMonth() {
  const month = selectedDay.slice(0, 7);
  const first = dayDate(month + "-01");
  $("month").textContent = locale === "en" ? first.toLocaleDateString(locale, {month:"long", year:"numeric"}) :
    first.getFullYear() + " 年 " + (first.getMonth() + 1) + " 月";
  const list = rounds(entries.filter(e => e.day.startsWith(month)));
  const count = kind => list.filter(e => e.kind === kind).length;
  $("month-summary").textContent = t.direct + " " + count("confirmed") + t.times + " · " + t.credit + " " +
    count("reset_credit") + t.times + (count("natural") ? " · " + t.natural + " " + count("natural") + t.items : "");
  const grid = $("calendar");
  grid.replaceChildren();
  for (const name of locale === "en" ? ["Mo","Tu","We","Th","Fr","Sa","Su"] : "一二三四五六日") add(grid, "small", name);
  const start = (first.getDay() + 6) % 7;
  const size = 7 * Math.ceil((start + new Date(first.getFullYear(), first.getMonth() + 1, 0).getDate()) / 7);
  for (let i = 0; i < size; i++) {
    const day = toDay(new Date(Date.parse(month + "-01") + (i - start) * 86400000));
    const cell = add(grid, "button", "", "day" + (day.startsWith(month) ? "" : " outside"));
    cell.dataset.day = day;
    cell.setAttribute("aria-pressed", String(day === selectedDay));
    if (day === currentDay) cell.setAttribute("aria-current", "date");
    const number = add(cell, "span", Number(day.slice(-2)), "number");
    const labels = new Map(entries.filter(e => e.day === day).map(e => [pillLabel(e), e.kind]));
    if (labels.size > 2) add(number, "small", "+" + (labels.size - 2));
    for (const [label, kind] of [...labels].slice(0, 2)) {
      const pill = add(cell, "span", label, "pill " + kind);
      pill.dataset.compact = kind === "confirmed" ? t.reset : t[kind];
    }
    cell.setAttribute("aria-label", [day, ...labels.keys()].join(" "));
    cell.addEventListener("click", () => selectDay(day));
  }
  $("legend").replaceChildren();
  for (const kind of types) marker($("legend"), kind);
}

function selectDay(day) {
  selectedDay = day;
  renderMonth();
  renderDay();
  $("timeline").scrollTop = 0;
}

function moveMonth(delta) {
  const date = dayDate(selectedDay);
  selectDay(toDay(new Date(Date.UTC(date.getFullYear(), date.getMonth() + delta, 1))));
}

function renderContext(parent, context, english) {
  for (const c of context || []) {
    const body = english ? c.originalText || c.text : c.text || c.originalText;
    if (!body) continue;
    const block = add(parent, "blockquote");
    const label = t[c.relation === "quote" ? "quote" : "reply"] + " @" + c.author;
    if (c.url) openSource(block, c.url, label);
    else add(block, "small", label);
    add(block, "div", body, "post-body");
  }
}

function postCard(parent, post) {
  const card = add(parent, "article", "", "post-card");
  const header = add(card, "div", "", "line");
  const name = post.displayName || post.author || "X";
  add(header, "span", name[0].toUpperCase(), "avatar");
  add(header, "b", name);
  if (post.author) add(header, "small", "@" + post.author);
  add(card, "div", post.text || post.originalText, "post-body");
  renderContext(card, post.context, false);
  const footer = add(card, "div", "", "row");
  add(footer, "small", stamp(post.publishedAt));
  openSource(footer, post.url, /^https:\/\/(x|twitter)\.com\//.test(post.url) ? t.x : t.source);
  const different = item => item.originalText && item.text && item.originalText !== item.text;
  if (different(post) || post.context?.some(different)) {
    const english = add(card, "details");
    add(english, "summary", t.english);
    if (different(post)) add(english, "div", post.originalText, "post-body");
    renderContext(english, post.context, true);
  }
}

function renderPosts(parent, posts) {
  const group = add(parent, "div", "", "post-group");
  postCard(group, posts[0]);
  if (posts.length > 1) {
    const more = add(group, "details", "", "more");
    const times = posts.slice(1).map(p => p.publishedAt).filter(Number.isFinite);
    add(more, "summary", t.more + (posts.length - 1) + t.earliest + (times.length ? stamp(Math.min(...times)) : "—"));
    for (const post of posts.slice(1)) postCard(more, post);
  }
}

function renderPublic(card, e) {
  const post = e.posts?.[0];
  const title = {reset_credit:t.issued, promo_boost:t.promo_boost, incident_compensation:t.incident_compensation}[e.resetType]
    || (e.provider === "openai" ? t.auto : t.quota);
  add(card, "h3", e.origin === "aihot" ? model(e) + " " + title : e.titleZh || e.title || title);
  if (post?.publishedAt) add(card, "small", (post.displayName || post.author) + " · " + stamp(post.publishedAt) + " " + t.post);
  for (const text of new Set([e.receiptNoteZh || e.receiptNote, e.scheduleLabel || e.estimateLabel || (e.kind === "announced" && timing(e)),
    e.estimateLabel && e.scheduleLabel && e.estimateLabel !== e.scheduleLabel && t.estimate + " · " + e.estimateLabel, scopeText(e), e.exceptionsZh])) if (text) add(card, "p", text);
  if (post) renderPosts(card, e.posts);
  else if (e.origin !== "aihot") {
    if (e.summaryZh || e.summary) add(card, "p", e.summaryZh || e.summary);
    openSource(card, e.sourceUrl, t.source);
  }
}

function renderAccount(card, head, e) {
  add(head, "b", e.account.label);
  if (e.kind === "expiry") {
    const days = (Date.parse(e.day) - Date.parse(currentDay)) / 86400000;
    const status = days > 0 ? t.left + days + t.days : days < 0 ? t.expired : t.due;
    const label = e.account.subscription.status === "official_trial" ? t.trial : t.official;
    add(card, "p", [label, e.day, status].join(" · "));
    return;
  }
  const w = e.w;
  const group = {gemini:"Gemini", "3p":"Claude/GPT"}[w.group] ||
    (w.group === "model" || w.id?.startsWith("seven_day_") ? w.label : "");
  const period = w.kind === "weekly" ? t.weekly : w.kind === "session" ? t.session : w.label;
  add(card, "p", [group, period].filter(Boolean).join(" ") + " · " + timeOf(e.at) + " " + t.reset);
  const span = add(card, "small", "", "countdown");
  span.dataset.reset = String(e.at);
  countdown(span);
}

function countdown(span) {
  const s = Math.max(0, Number(span.dataset.reset) - clock());
  span.textContent = s ? t.until + [Math.floor(s / 3600), Math.floor(s / 60) % 60, s % 60].map(pad).join(":") : t.ended;
}

function renderDay() {
  const head = $("day-heading"), log = $("timeline");
  head.replaceChildren();
  log.replaceChildren();
  const day = dayDate(selectedDay);
  add(head, "h2", locale === "en" ? shortDay(day) : (day.getMonth()+1) + " 月 " + day.getDate() + " 日");
  if (selectedDay === currentDay) add(head, "span", t.today, "badge natural");
  add(head, "small", day.getFullYear());
  for (const e of entries.filter(e => e.day === selectedDay)) {
    const card = add(log, "article", "", "entry" + (e.account ? " local" : ""));
    const line = heading(card, e.kind, e);
    if (e.account) renderAccount(card, line, e);
    else renderPublic(card, e);
  }
  if (log.childElementCount) return;
  add(log, "p", t.empty, "empty");
  const distance = e => Math.abs(Date.parse(e.day) - Date.parse(selectedDay));
  const nearest = entries.filter(e => e.posts?.[0]?.publishedAt).sort((a,b) => distance(a) - distance(b) || b.at - a.at)[0];
  if (nearest) {
    const jump = add(log, "button", t.nearest + stamp(nearest.posts[0].publishedAt), "link");
    jump.addEventListener("click", () => selectDay(nearest.day));
  }
}

function render() {
  currentDay = dateKey(clock());
  if (!selectedDay) selectedDay = currentDay;
  const accounts = (dashboard.accounts || []).filter(a => accountKey(a.accountKey) && providerFor(a));
  renderFilters(accounts);
  entries = collectEvents(accounts);
  renderHero(entries.findLast(e => e.kind === "confirmed" || e.kind === "reset_credit"),
    entries.find(e => e.kind === "announced"));
  renderStats();
  renderMonth();
  renderDay();
}

async function read(scope, force) {
  const result = await request("tools/call", {name:"codex_rate_limits", arguments: force ? {scope, force} : {scope}});
  const data = result.structuredContent || JSON.parse(result.content[0].text);
  if (result.isError || !data.ok) throw new Error("unavailable");
  return data;
}

async function refreshAccounts(force, attempt, status) {
  $("status").textContent = status + " · " + t.pending;
  try {
    const data = await read("accounts", force);
    if (attempt !== generation) return;
    dashboard.accounts = data.accounts;
    const expanded = [...document.querySelectorAll("details")].map(node => node.open);
    const scroll = $("timeline").scrollTop;
    render();
    [...document.querySelectorAll("details")].forEach((node, index) => { node.open = expanded[index]; });
    $("timeline").scrollTop = scroll;
  } catch {
    // Keep the last public snapshot and any previously verified account dates.
  } finally {
    if (attempt === generation) $("status").textContent = status;
  }
}

async function refresh(force = false) {
  if (busy || !visible || document.hidden) return;
  const attempt = ++generation;
  busy = $("refresh").disabled = true;
  lastAttempt = Date.now();
  $("status").textContent = t.loading;
  try {
    if (!initialized) {
      const init = await request("ui/initialize", {protocolVersion:1});
      applyTheme(init.theme);
      if (init.locale) localize(init.locale);
      const state = init.state || {};
      if ([0,600,900,1800].includes(state.interval)) $("interval").value = String(state.interval);
      if (Array.isArray(state.excludedProviders)) for (const key of state.excludedProviders) {
        if (typeof key === "string" && Object.hasOwn(vendors, key)) excludedProviders.add(key);
      }
      if (Array.isArray(state.excludedAccounts)) for (const key of state.excludedAccounts) {
        if (accountKey(key)) excludedAccounts.add(key);
      }
      initialized = true;
      if (document.hidden || !visible) {
        lastAttempt = 0;
        return;
      }
    }
    dashboard = await read("public", force);
    render();
    const status = t.updated + " " + timeOf(dashboard.checkedAt);
    $("status").textContent = status;
    if (dashboard.accountsPending || force) refreshAccounts(force, attempt, status);
  } catch {
    $("status").textContent = t.unavailable;
    if (!dashboard.checkedAt) {
      dashboard.cloudAvailable = false;
      render();
    }
  } finally {
    busy = $("refresh").disabled = false;
    schedule();
  }
}

function schedule() {
  clearTimeout(timer);
  if (!visible || document.hidden) return;
  if (currentDay && (currentDay !== dateKey(clock()) ||
      entries.some(e => e.kind === "announced" && ended(e)))) {
    if (selectedDay === currentDay) selectedDay = "";
    render();
  }
  for (const span of document.querySelectorAll("[data-reset]")) countdown(span);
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
$("today").addEventListener("click", () => selectDay(dateKey(clock())));
$("prev").addEventListener("click", () => moveMonth(-1));
$("next").addEventListener("click", () => moveMonth(1));
document.addEventListener("visibilitychange", schedule);
schedule();
