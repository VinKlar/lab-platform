(() => {
"use strict";

const $ = (selector, root = document) => root.querySelector(selector);

const addressElement = $("#address");
const qrElement = $("#qr");
const selectElement = $("#ip-select");
const selftestElement = $("#selftest");
const logElement = $("#log");
const filterElement = $("#log-filter");

let logSequence = 0;
let logBuffer = [];
let knownOptions = "";
let busy = false;

/* --- тема --- */

const themeKey = "platform-theme";
const systemDark = matchMedia("(prefers-color-scheme: dark)");

function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  const button = $("[data-theme-toggle]");
  if (!button) return;
  const dark = theme === "dark";
  button.setAttribute("aria-pressed", String(dark));
  button.textContent = dark ? "Светлая тема" : "Тёмная тема";
}

(function initTheme() {
  let stored = null;
  try {
    stored = localStorage.getItem(themeKey);
  } catch {
    stored = null;
  }
  applyTheme(stored === "light" || stored === "dark" ? stored : systemDark.matches ? "dark" : "light");
})();

document.addEventListener("click", event => {
  const button = event.target.closest("[data-theme-toggle]");
  if (!button) return;
  const next = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
  try {
    localStorage.setItem(themeKey, next);
  } catch {
    /* тема всё равно переключится в этом окне */
  }
  applyTheme(next);
});

/* --- запросы к платформе --- */

async function api(path, options = {}) {
  const init = { headers: { "X-Platform": "1" }, ...options };
  if (init.body) init.headers["Content-Type"] = "application/json";
  const response = await fetch(path, init);
  if (!response.ok) {
    const type = response.headers.get("Content-Type") || "";
    if (type.includes("json")) {
      const payload = await response.json();
      const error = new Error("Сервер не запустился");
      error.payload = payload;
      throw error;
    }
    throw new Error((await response.text()).trim() || "Ошибка запроса");
  }
  return response.json();
}

/* --- отрисовка состояния --- */

function formatUptime(seconds) {
  if (seconds < 60) return seconds + " с";
  const minutes = Math.floor(seconds / 60);
  if (minutes < 60) return minutes + " мин";
  return Math.floor(minutes / 60) + " ч " + String(minutes % 60).padStart(2, "0") + " мин";
}

const LAB_STATES = {
  running: ["Работает", "ok"],
  stopped: ["Остановлен", "idle"],
  failed: ["Ошибка", "bad"],
};

function applyState(data) {
  if (data.portal && data.ip) addressElement.textContent = data.portal;
  if (qrElement) qrElement.innerHTML = data.qr || "";

  const signature = data.candidates.map(item => item.ip).join("|");
  if (selectElement && signature !== knownOptions) {
    knownOptions = signature;
    selectElement.replaceChildren(
      ...data.candidates.map(item => {
        const option = document.createElement("option");
        option.value = item.ip;
        option.textContent = `${item.ip} — ${item.adapter}`;
        return option;
      })
    );
  }
  if (selectElement && data.candidates.length) selectElement.value = data.ip || "";
  if (selectElement && !data.candidates.length) {
    selectElement.replaceChildren(new Option("Сеть не найдена", ""));
  }

  for (const lab of data.labs) {
    const card = document.querySelector(`.lab[data-lab="${lab.key}"]`);
    if (!card) continue;
    const [label, tone] = LAB_STATES[lab.state] || ["Неизвестно", "idle"];
    const pill = $("[data-role=state]", card);
    pill.textContent = label;
    pill.className = "pill " + tone;

    const running = lab.state === "running";
    $("[data-act=start]", card).hidden = running;
    $("[data-act=stop]", card).hidden = !running;
    $("[data-act=restart]", card).hidden = !running;

    const open = $("[data-role=open]", card);
    open.hidden = !running;
    open.href = lab.url;
    open.title = "Открыть в новой вкладке";

    $("[data-role=uptime]", card).textContent = running ? "работает " + formatUptime(lab.uptime) : "";
    const error = $("[data-role=error]", card);
    error.textContent = lab.error || "";
    error.title = lab.error || "";
  }

  const allRunning = data.labs.every(lab => lab.state === "running");
  const noneRunning = data.labs.every(lab => lab.state !== "running");
  const startAll = document.querySelector('[data-bulk="start"]');
  const stopAll = document.querySelector('[data-bulk="stop"]');
  if (startAll) startAll.disabled = allRunning;
  if (stopAll) stopAll.disabled = noneRunning;
}

function setBusy(card, value) {
  if (!card) return;
  for (const button of card.querySelectorAll("[data-act]")) {
    if (value) {
      button.dataset.wasDisabled = String(button.disabled);
      button.disabled = true;
    } else if (button.dataset.wasDisabled !== undefined) {
      button.disabled = button.dataset.wasDisabled === "true";
      delete button.dataset.wasDisabled;
    }
  }
}

async function refresh() {
  try {
    applyState(await api("/api/state"));
  } catch {
    /* платформа перезапускается — повторим при следующем опросе */
  }
}

/* --- действия --- */

document.addEventListener("click", async event => {
  const actionButton = event.target.closest("[data-act]");
  const bulkButton = event.target.closest("[data-bulk]");
  const copyButton = event.target.closest("[data-copy]");
  const testButton = event.target.closest("[data-selftest]");
  const clearButton = event.target.closest("[data-clear-log]");

  if (actionButton) {
    const card = actionButton.closest(".lab");
    const key = card.dataset.lab;
    setBusy(card, true);
    actionButton.textContent = "Подождите…";
    try {
      const result = await api(`/api/lab/${key}/${actionButton.dataset.act}`, { method: "POST" });
      applyState(result.state);
    } catch (error) {
      if (error.payload?.state) applyState(error.payload.state);
      $("[data-role=error]", card).textContent =
        error.payload?.error || error.payload?.labs?.find(lab => lab.key === key)?.error || error.message;
    } finally {
      setBusy(card, false);
      refresh();
    }
    return;
  }

  if (bulkButton) {
    if (busy) return;
    busy = true;
    const action = bulkButton.dataset.bulk;
    const buttons = [...document.querySelectorAll("[data-bulk]")];
    buttons.forEach(button => (button.disabled = true));
    try {
      for (const card of document.querySelectorAll(".lab")) {
        setBusy(card, true);
        try {
          await api(`/api/lab/${card.dataset.lab}/${action}`, { method: "POST" });
        } catch {
          /* состояние карточки покажет ошибку */
        }
        setBusy(card, false);
      }
    } finally {
      buttons.forEach(button => (button.disabled = false));
      busy = false;
      refresh();
    }
    return;
  }

  if (copyButton) {
    const text = addressElement.textContent.trim();
    try {
      await navigator.clipboard.writeText(text);
      selftestElement.textContent = "Адрес скопирован: " + text;
    } catch {
      selftestElement.textContent = "Скопируйте вручную: " + text;
    }
    return;
  }

  if (testButton) {
    testButton.disabled = true;
    selftestElement.textContent = "Проверяем адрес…";
    try {
      const data = await api("/api/selftest", { method: "POST" });
      const names = { portal: "страница практик", sql: "SQL-практикум", net: "сетевой практикум" };
      const parts = Object.entries(data.ports).map(
        ([key, ok]) => `${names[key] || key} — ${ok ? "доступен" : "нет ответа"}`
      );
      const allOk = Object.values(data.ports).every(Boolean);
      selftestElement.textContent =
        `Проверка ${data.host}: ` + parts.join(", ") +
        (allOk
          ? ". Адрес готов для группы."
          : ". Если студенты не открывают страницу, разрешите порты в брандмауэре Windows.");
    } catch (error) {
      selftestElement.textContent = "Не удалось проверить адрес: " + error.message;
    } finally {
      testButton.disabled = false;
    }
    return;
  }

  if (clearButton) {
    logBuffer = [];
    logElement.textContent = "";
  }
});

selectElement?.addEventListener("change", async () => {
  const value = selectElement.value;
  if (!value) return;
  try {
    applyState(await api("/api/ip", { method: "POST", body: JSON.stringify({ ip: value }) }));
    selftestElement.textContent = "Выбран адрес " + value + ". Проверьте его кнопкой «Проверить адрес».";
  } catch (error) {
    selftestElement.textContent = error.message;
  }
});

/* --- журнал --- */

function renderLogs() {
  const filter = filterElement ? filterElement.value : "all";
  const labels = { sql: "SQL ", net: "СЕТЬ" };
  const lines = logBuffer
    .filter(line => filter === "all" || line.lab === filter)
    .map(line => `${line.time}  ${labels[line.lab] || line.lab.padEnd(4)}  ${line.text}`);
  const nearBottom = logElement.scrollHeight - logElement.scrollTop - logElement.clientHeight < 60;
  logElement.textContent = lines.join("\n");
  if (nearBottom) logElement.scrollTop = logElement.scrollHeight;
}

filterElement?.addEventListener("change", renderLogs);

async function pollLogs() {
  if (document.hidden) return;
  try {
    const data = await api(`/api/logs?after=${logSequence}`);
    logSequence = data.seq;
    if (data.lines.length) {
      logBuffer.push(...data.lines);
      if (logBuffer.length > 800) logBuffer = logBuffer.slice(-800);
      renderLogs();
    }
  } catch {
    /* пропускаем неудачный опрос */
  }
}

/* --- запуск --- */

refresh();
pollLogs();
setInterval(refresh, 2500);
setInterval(pollLogs, 1200);
})();
