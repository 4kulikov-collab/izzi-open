// IzzI 1.0.0 — хранилище выбранных туров.
// В 0.8.0 выбранное лежало в переменной service worker: MV3 усыпляет воркер, и подборка исчезала.
// Теперь источник правды — chrome.storage.local, поэтому список переживает закрытие попапа и вкладки.
//
// Важно: обработчики идут через очередь (lock). Без неё две галочки, поставленные почти одновременно,
// читали один и тот же пустой список и одна из них терялась.

const STORE = "izziPicks";

let queue = Promise.resolve();
function serial(fn) {
  const run = queue.then(fn, fn);
  queue = run.then(() => undefined, () => undefined);
  return run;
}

async function getPicks() {
  const got = await chrome.storage.local.get(STORE);
  return Array.isArray(got[STORE]) ? got[STORE] : [];
}

async function savePicks(items) {
  await chrome.storage.local.set({ [STORE]: items });
}

function idOf(item) {
  if (item && item.id) return String(item.id);
  return [item && item.name, item && item.price, item && item.nights, item && item.meal]
    .map(v => (v === null || v === undefined ? "" : String(v)))
    .join("|");
}

// Просим все вкладки перечитать состояние галочек (после «Очистить» или удаления строки в панели).
async function refreshTabs() {
  let tabs = [];
  try {
    tabs = await chrome.tabs.query({});
  } catch (e) {
    return;
  }
  await Promise.all(tabs.map(t => {
    if (!t || !t.id) return Promise.resolve();
    return chrome.tabs.sendMessage(t.id, { type: "izzi-sync-state" }).catch(() => {});
  }));
}

// ---------- бейдж на иконке: сколько отелей в подборке ----------
// Владелец 25.11.2026: «хочу видеть число добавленных отелей у значка расширения,
// как у QuickQuote — один стоит, один отель в подборке». Источник правды — storage,
// поэтому бейдж слушает storage.onChanged и не зависит от того, кто именно записал.
async function updateBadge(count) {
  const n = Number(count) || 0;
  try {
    await chrome.action.setBadgeText({ text: n > 99 ? "99+" : (n ? String(n) : "") });
    await chrome.action.setBadgeBackgroundColor({ color: "#ff5a3c" });
    if (chrome.action.setBadgeTextColor) await chrome.action.setBadgeTextColor({ color: "#ffffff" });
  } catch (e) { /* иконки нет — не повод падать */ }
}

async function refreshBadge() {
  try { await updateBadge((await getPicks()).length); } catch (e) { /* хранилище недоступно */ }
}

try {
  chrome.storage.onChanged.addListener((changes, area) => {
    if (area !== "local" || !changes.izziPicks) return;
    const v = changes.izziPicks.newValue;
    updateBadge(Array.isArray(v) ? v.length : 0);
  });
  chrome.runtime.onInstalled.addListener(refreshBadge);
  chrome.runtime.onStartup.addListener(refreshBadge);
  refreshBadge();
} catch (e) { /* старый Chrome без action */ }

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (!msg || !msg.type) {
    reply({ ok: false, error: "пустое сообщение" });
    return true;
  }

  if (msg.type === "list") {
    serial(getPicks).then(
      items => reply({ ok: true, items, count: items.length }),
      err => reply({ ok: false, error: String(err) })
    );
    return true;
  }

  if (msg.type === "pick") {
    const item = Object.assign({}, msg.item);
    item.id = idOf(item);
    serial(async () => {
      const items = await getPicks();
      // Повторный pick с тем же id — это не дубль, а догрузка: состав пакета приходит
      // вторым сообщением после клика по галочке (рейс туда-обратно, трансфер, страховка).
      const i = items.findIndex(x => idOf(x) === item.id);
      if (i < 0) items.push(item);
      else items[i] = Object.assign({}, items[i], item);
      await savePicks(items);
      return items.length;
    }).then(
      count => reply({ ok: true, count }),
      err => reply({ ok: false, error: String(err) })
    );
    return true;
  }

  if (msg.type === "unpick") {
    const key = idOf(msg.item);
    serial(async () => {
      const items = (await getPicks()).filter(i => idOf(i) !== key);
      await savePicks(items);
      return items.length;
    }).then(
      count => { reply({ ok: true, count }); refreshTabs(); },
      err => reply({ ok: false, error: String(err) })
    );
    return true;
  }

  if (msg.type === "clear") {
    serial(async () => {
      await savePicks([]);
      return 0;
    }).then(
      count => { reply({ ok: true, count }); refreshTabs(); },
      err => reply({ ok: false, error: String(err) })
    );
    return true;
  }

  reply({ ok: false, error: "неизвестный тип: " + msg.type });
  return true;
});


// Клик по иконке открывает панель отдельным ОКНОМ 1000px, а не тесным поп-апом:
// в поп-апе Chrome шире ~800px окно не сделать, а менеджеру нужен столбец-таблица.
const PANEL_W = 1000, PANEL_H = 680;
let panelWinId = null;

async function openPanelWindow() {
  const url = chrome.runtime.getURL("panel.html");
  if (panelWinId !== null) {
    try {
      const w = await chrome.windows.get(panelWinId);
      if (w) { await chrome.windows.update(panelWinId, { focused: true }); return; }
    } catch (e) { panelWinId = null; }
  }
  try {
    const got = await chrome.storage.local.get(["izziPanelWin"]);
    if (got && got.izziPanelWin) {
      const w = await chrome.windows.get(got.izziPanelWin);
      if (w) { panelWinId = got.izziPanelWin; await chrome.windows.update(panelWinId, { focused: true }); return; }
    }
  } catch (e) {}
  const win = await chrome.windows.create({ url: url, type: "popup", width: PANEL_W, height: PANEL_H, focused: true });
  panelWinId = win && win.id ? win.id : null;
  if (panelWinId !== null) chrome.storage.local.set({ izziPanelWin: panelWinId });
}

if (chrome.action && chrome.action.onClicked) {
  chrome.action.onClicked.addListener(() => { openPanelWindow(); });
}
