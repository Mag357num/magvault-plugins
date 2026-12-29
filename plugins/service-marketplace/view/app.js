"use strict";

const root = document.documentElement;
const buttons = Array.from(document.querySelectorAll("button[data-url]"));
const statusLine = document.querySelector("#status");
let parentOrigin;
let nextId = 0;
let pending;

function applyTheme({scheme, tokens = {}}) {
  root.style.colorScheme = scheme;
  for (const name of ["chrome", "ink", "paper", "line", "strong", "muted",
                      "button", "button-ink", "focus", "success", "danger"]) {
    root.style.setProperty("--" + name, tokens[name] || "");
  }
}

function request(method, params) {
  return new Promise((resolve, reject) => {
    const id = ++nextId;
    const timer = setTimeout(() => {
      pending = null;
      reject(new Error("Timeout"));
    }, 10000);
    pending = {id, resolve, reject, timer};
    window.parent.postMessage({jsonrpc: "2.0", id, method, params}, parentOrigin || "*");
  });
}

window.addEventListener("message", event => {
  const msg = event.data;
  if (event.source !== window.parent || msg?.jsonrpc !== "2.0") return;
  if (parentOrigin && event.origin !== parentOrigin) return;
  if (msg.method === "ui/themeChanged") {
    applyTheme(msg.params);
    return;
  }
  if (msg.method || !pending || msg.id !== pending.id) return;
  if (/^https?:\/\//.test(event.origin)) parentOrigin = event.origin;
  clearTimeout(pending.timer);
  if (msg.error) pending.reject(msg.error);
  else pending.resolve(msg.result);
  pending = null;
});

function setButtonsDisabled(disabled) {
  for (const button of buttons) button.disabled = disabled;
}

async function initialize() {
  const info = await request("ui/initialize", {protocolVersion: 1});
  if (info.protocolVersion !== 1) throw new Error("Unsupported protocol");
  applyTheme(info.theme);
  const english = /^en\b/i.test(info.locale);
  if (english) {
    root.lang = "en";
    document.title = document.querySelector("#title").textContent = "MagVault Service Marketplace";
    document.querySelector("#subtitle").textContent =
      "Open the standalone web storefront (Preview) in the isolated browser to browse AI service tiers, stalls, and orders.";
    document.querySelector("#open-home").textContent = "Open Service Marketplace";
    document.querySelector("#open-gpt").textContent = "GPT Services";
    document.querySelector("#open-gemini").textContent = "Gemini Services";
    document.querySelector("#open-claude").textContent = "Claude Services";
    document.querySelector("#open-studio").textContent = "Official Studio Stall";
  }
  setButtonsDisabled(false);
  for (const button of buttons) {
    button.addEventListener("click", async () => {
      if (button.disabled) return;
      setButtonsDisabled(true);
      statusLine.textContent = "";
      statusLine.className = "";
      try {
        const result = await request("ui/openUrl", {url: button.dataset.url});
        if (!result) throw new Error("Open failed");
        statusLine.textContent = english ? "Opened in the isolated browser." : "已在隔离浏览器中打开。";
      } catch {
        statusLine.className = "error";
        statusLine.textContent = english
          ? "Couldn’t open the page. Start the environment and try again."
          : "无法打开页面，请确认工作环境已启动后重试。";
      } finally {
        setButtonsDisabled(false);
      }
    });
  }
}

initialize().catch(() => {
  statusLine.className = "error";
  statusLine.textContent = "请在工作台中重新加载插件。 / Reload the plugin in the workbench.";
});
