// IzzI 1.3.6 — панель подборки (ключ доступа, глазок, копирование ключа, наценка 0–10%).
// Показывает отмеченные туры, ставит наценку 0–10% и отправляет подборку на /api/podbor.

const DEFAULTS = { api: "https://izzitravel.ru", markup: 6, key: "" };
const STORE_PICKS = "izziPicks";

const el = id => document.getElementById(id);
const listEl = el("list");
const totalEl = el("total");
const countEl = el("count");
const markupEl = el("markup");
const cutEl = el("cut");
const apiEl = el("api");
const keyEl = el("key");
const keyStateEl = el("keystate");
const keyTextEl = el("keystext");
const checkKeyBtn = el("checkkey");
const outEl = el("out");
const openBtn = el("open");
const buildBtn = el("build");
const sampleBtn = el("sample");
const sampleTextEl = el("sampletext");
const sampleHintEl = el("samplehint");

let items = [];
let markup = DEFAULTS.markup;
let lastUrl = "";
let busy = false;
let petLastCount = 0;
// Кому показывать подсказку «поставьте галочки / обновите F5», а кому просто «Пока пусто».
// Подсказка нужна сотруднику, который собирает подборку; туристу она ни о чём не говорит.
const STAFF_ROLES = ["owner", "director", "deputy", "senior_manager", "manager"];
let curRole = "none";

// ---- питомец: живёт в панели, реагирует на работу менеджера ----
const petEl = el("pet");
const petImg = el("petimg");
const petBubble = el("petbubble");
// У дракона на каждую эмоцию свой кадр: сидит, радуется, думает, удивляется, спит.
const PET_STAGE = 1;
const petKinds = {
  idle: "sit",
  happy: "happy",
  sad: "sit",
  working: "think",
  think: "think",
  surprise: "surprise",
  sleep: "sit",
  rest: "sit",
};
let petTimer = null;
let petPaused = false;
let petIdleTimer = null;

function petFrame(mood) {
  return "pets/dragon-" + PET_STAGE + "-" + (petKinds[mood] || "sit") + ".png";
}

function syncPetFrame() {
  const mood = Object.prototype.hasOwnProperty.call(petKinds, petEl.dataset.mood) ? petEl.dataset.mood : "idle";
  const src = petFrame(mood);
  if (petImg && petImg.getAttribute("src") !== src) petImg.src = src;
}

function setPetMood(mood) {
  const nextMood = Object.prototype.hasOwnProperty.call(petKinds, mood) ? mood : "idle";
  petEl.dataset.mood = nextMood;
  syncPetFrame();
}

if (petImg) {
  // если кадра эмоции ещё нет — показываем обычного дракона, но панель не ломается
  petImg.addEventListener("error", () => { petImg.src = "pets/pet-1.png"; });
}

// Кадр следует и за прямой сменой dataset.mood, не только за вызовом petSay.
new MutationObserver(syncPetFrame).observe(petEl, { attributes: true, attributeFilter: ["data-mood"] });
syncPetFrame();

function petSay(text, mood, strong) {
  if (!petEl || !petBubble) return;
  if (document.body.classList.contains("locked")) return;   // закрыто — питомец молчит
  petBubble.textContent = text;
  petBubble.className = strong ? "strong" : "";
  setPetMood(mood || "idle");
  clearTimeout(petTimer);
  petTimer = setTimeout(() => {
    if (petEl.dataset.mood !== "sad") setPetMood("idle");
  }, mood === "sad" ? 4200 : 2200);
  if (mood === "happy") {
    setTimeout(() => { if (petEl.dataset.mood === "happy") setPetMood("idle"); }, 1000);
  }
}


// Рейс туда-обратно: состав пакета приходит из расширения (samo_action=CONTENT),
// дата и время вылета — из строки выдачи. Если состава ещё нет, показываем хотя бы
// время вылета и название пакета оператора, чтобы карточка не выглядела пустой.
function arrow(s) { return String(s || "").replace(/\s*->\s*/g, " → "); }

function flightLines(it) {
  const p = it.packet || null;
  const depDay = it.date_from ? String(it.date_from).split("-").reverse().join(".") : "";
  const lines = [];
  if (p && p.out) {
    lines.push(`✈ ${depDay}${it.dep_time ? ", " + it.dep_time : ""}${it.nights_text ? " · " + it.nights_text : ""} · ${arrow(p.out)}`);
  } else if (it.dep_time || it.packet_name) {
    const head = [depDay, it.dep_time].filter(Boolean).join(", ");
    lines.push(`✈ ${head}${it.packet_name ? " · " + arrow(it.packet_name) : ""}`);
  }
  if (p && p.back) lines.push(`↩ ${p.back_date ? p.back_date + " · " : ""}${arrow(p.back)}`);
  return lines;
}

function money(v) {
  return new Intl.NumberFormat("ru-RU").format(Math.round(Number(v) || 0)) + " ₽";
}

function esc(s) {
  return String(s === null || s === undefined ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function apiBase() {
  return (apiEl.value || DEFAULTS.api).trim().replace(/\/+$/, "");
}

// Без живого ключа подборка не собирается: право выдаётся человеку, а не устройству.
// Что человеку можно, решает сервер по его роли. Пока не сказал «да» — панель закрыта.
function applyAccess(d) {
  const lvl = (d && d.level) || null;
  const ok = !!(d && d.ok && lvl && lvl.collect);
  document.body.classList.toggle("locked", !ok);
  const access = ok
    ? { collect: !!lvl.collect, markup: !!lvl.markup, pet: !!lvl.pet,
        person: d.person || "", role: d.role || "none" }
    : { collect: false, markup: false, pet: false, person: (d && d.person) || "", role: (d && d.role) || "none" };
  chrome.storage.local.set({ izziAccess: access });
  curRole = access.role || "none";
  if (!items.length) render(items);   // роль пришла после первой отрисовки — обновляем текст
  if (ok && !lvl.markup) { markup = 0; markupEl.value = "0"; }
  return ok;
}

function setKeyState(text, kind) {
  keyTextEl.textContent = text;
  keyTextEl.style.color = kind === "ok" ? "#0f8a5f" : (kind === "bad" ? "#dc2626" : "#94a3b8");
  // В свёрнутых «Настройках доступа» видно состояние ключа, не раскрывая блок.
  const hint = el("sumhint");
  if (hint) {
    const okKey = kind === "ok";
    hint.textContent = okKey ? "ключ на месте" : (kind === "bad" ? "ключ не подошёл" : "нужен ключ");
    hint.className = "sumhint " + (okKey ? "ok" : (kind === "bad" ? "bad" : ""));
  }
}

async function checkKey() {
  const key = (keyEl.value || "").trim();
  if (!key) return setKeyState("без ключа подборка не собирается", "");
  const base = apiBase();
  setKeyState("проверяю ключ…", "");
  try {
    const r = await fetch(base + "/api/keys/check?token=" + encodeURIComponent(key));
    const d = await r.json().catch(() => null);
    if (d && d.ok && !applyAccess(d)) {
      setKeyState("ключ живой, но прав мало: нужен уровень менеджера — напишите Иззи", "bad");
      return d;
    }
    if (d && d.ok) {
      const who = (d.person || "сотрудник") + (d.role && d.role !== "none" ? " · " + d.role : "");
      setKeyState("доступ открыт: " + who, "ok");
      petSay("Доступ открыт — можно собирать", "happy", true);
    } else {
      applyAccess(null);
      setKeyState("доступ закрыт: " + ((d && d.reason) || ("ответ " + r.status)) + " — напишите Иззи", "bad");
    }
    return d;
  } catch (e) {
    setKeyState("платформа не отвечает — адрес должен быть " + DEFAULTS.api, "bad");
  }
}

function clampMarkup(v) {
  const n = Math.round(Number(v));
  if (!Number.isFinite(n)) return DEFAULTS.markup;
  return Math.min(10, Math.max(0, n));
}

function withMarkup(price) {
  return Math.round(Number(price) * (1 + markup / 100));
}

// Фото отеля на странице оператора часто нет, и в панели оставалась пустая плитка,
// хотя в нашем справочнике фото есть. Спрашиваем платформу один раз на всю пачку и
// подставляем в уже нарисованные строки — без перерисовки, чтобы панель не мигала.
const HYDRATED = new Map();

async function hydrateCards(items) {
  const key = (keyEl.value || "").trim();
  if (!key) return;
  const need = items
    .filter(it => it && it.name && String(it.name).length > 2 && (!it.photo || !it.desc) && !HYDRATED.has(it.name))
    .slice(0, 40);
  if (!need.length) return;
  let found = {};
  try {
    const resp = await fetch(apiBase() + "/api/hotel-info", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Izzi-Key": key },
      body: JSON.stringify({ names: need.map(it => it.name), key })
    });
    if (!resp.ok) return;
    const data = await resp.json();
    found = (data && data.items) || {};
  } catch (e) {
    console.warn("справочник отелей недоступен", e);
    return;
  }
  Object.keys(found).forEach(n => HYDRATED.set(n, found[n]));
  items.forEach((it, i) => {
    const f = it && HYDRATED.get(it.name);
    if (!f) return;
    const row = listEl.querySelector(`.row[data-i="${i}"]`);
    if (!row) return;
    const thumb = row.querySelector(".thumb");
    if (thumb && !thumb.querySelector("img") && f.photo) {
      thumb.classList.remove("noimg");
      const img = document.createElement("img");
      img.alt = "";
      img.loading = "lazy";
      img.src = f.photo;
      img.addEventListener("error", () => { img.remove(); thumb.classList.add("noimg"); }, { once: true });
      thumb.appendChild(img);
    }
    const info = row.querySelector(".info");
    if (info && f.desc && !info.querySelector(".desc")) {
      const d = document.createElement("div");
      d.className = "desc";
      d.textContent = f.desc;
      const facts = info.querySelector(".m");
      if (facts) info.insertBefore(d, facts); else info.appendChild(d);
    }
  });
}

function render(items) {
  countEl.textContent = String(items.length);
  if (items.length > petLastCount) {
    petSay(items.length === 1 ? "Взял в подборку — что дальше?" : "В подборке уже " + items.length + " — добавлю ещё", "working");
  }
  petLastCount = items.length;

  if (!items.length) {
    const staff = STAFF_ROLES.indexOf(curRole) >= 0;
    listEl.innerHTML = staff
      ? '<p class="empty">Пока пусто. Откройте результаты поиска оператора и поставьте галочки «в подборку» — выбранные туры появятся здесь.<br><br>'
        + 'Галочки уже стоят, а тут пусто? Обновите страницу оператора (F5): расширение только что обновилось, и старая страница с ним больше не связана.</p>'
      : '<p class="empty">Пока пусто.</p>';
    totalEl.textContent = "";
    buildBtn.disabled = true;
    return;
  }

  buildBtn.disabled = busy;
  listEl.innerHTML = items.map((it, i) => {
    // Питание уже попало в описание — второй раз в строке фактов не повторяем.
    const descText = String(it.desc || "");
    const mealOnce = it.meal && descText.toLowerCase().indexOf(String(it.meal).toLowerCase()) >= 0 ? "" : (it.meal || "");
    const facts = [
      it.nights ? it.nights + " ноч." : "",
      mealOnce,
      it.region || it.country || "",
    ].filter(Boolean).join(" · ");
    const title = it.link
      ? `<a class="n" href="${esc(it.link)}" target="_blank" rel="noopener noreferrer">${esc(it.name)}</a>`
      : `<div class="n">${esc(it.name)}</div>`;
    const thumb = it.photo
      ? `<div class="thumb"><img src="${esc(it.photo)}" alt="" loading="lazy" onerror="this.parentNode.classList.add('noimg');this.remove()"></div>`
      : `<div class="thumb noimg" aria-hidden="true"></div>`;
    const flights = flightLines(it).map(l => `<div class="fl">${esc(l)}</div>`).join("");
    return `
      <div class="row" data-i="${i}">
        ${thumb}
        <div class="info">
          ${title}
          ${it.desc ? `<div class="desc">${esc(it.desc)}</div>` : ""}
          <div class="m">${esc(facts)}</div>
          ${flights}
        </div>
        <div class="p">${money(withMarkup(it.price))}<small>${money(it.price)}</small></div>
        <button class="x" data-remove="${i}" title="Убрать из подборки">×</button>
      </div>`;
  }).join("");

  // Если оператор отдал битый адрес, вместо иконки ошибки остаётся серая рамка.
  listEl.querySelectorAll(".thumb img").forEach(img => {
    img.addEventListener("error", () => img.remove(), { once: true });
  });

  hydrateCards(items);

  const sum = items.reduce((s, it) => s + withMarkup(it.price), 0);
  const base = items.reduce((s, it) => s + (Number(it.price) || 0), 0);
  totalEl.textContent = `Итого с наценкой ${markup}%: ${money(sum)} · у оператора ${money(base)}`;

  listEl.querySelectorAll("[data-remove]").forEach(btn => {
    btn.addEventListener("click", () => {
      const i = Number(btn.getAttribute("data-remove"));
      const item = items[i];
      if (!item) return;
      chrome.runtime.sendMessage({ type: "unpick", item }, () => {
        if (chrome.runtime.lastError) console.warn(chrome.runtime.lastError.message);
      });
    });
  });
}

function showError(text) {
  petSay("Не получилось: " + text.slice(0, 60), "sad", true);
  outEl.style.display = "block";
  outEl.className = "err";
  outEl.textContent = "Не получилось: " + text;
  openBtn.style.display = "none";
}

function showResult(res) {
  const url = apiBase() + res.url;
  lastUrl = url;
  outEl.style.display = "block";
  outEl.className = "";
  outEl.dataset.url = url;
  outEl.innerHTML =
    `<div class="ok">Подборка собрана: ${res.hotels} отел${res.hotels === 1 ? "ь" : "я"}, наценка ${res.markup}%</div>` +
    `<a href="${esc(url)}" target="_blank" rel="noopener">${esc(url)}</a>`;
  openBtn.style.display = "block";
  petSay("Готово: " + res.hotels + " — ссылка собрана", "happy", true);
}

// Подборка ушла на платформу — корзину освобождаем, иначе следующую подборку
// приходится начинать с ручного удаления отелей (жалоба владельца 24.11.2026).
function clearCart() {
  items = [];
  chrome.storage.local.set({ [STORE_PICKS]: [] }, () => {
    if (chrome.runtime.lastError) console.warn(chrome.runtime.lastError.message);
    render(items);
    buildBtn.disabled = true;
    buildBtn.textContent = "Собрать подборку";
  });
}

// Профиль менеджера из хранилища расширения: имя, роль, телефон, telegram, фото.
function loadProfile() {
  return new Promise(resolve => {
    try {
      chrome.storage.local.get(["izziProfile"], g => {
        const p = (g && g.izziProfile) || {};
        resolve({
          name: String(p.name || "").trim(),
          role: String(p.role || "").trim(),
          phone: String(p.phone || "").trim(),
          tg: String(p.tg || p.telegram || "").trim(),
          photo: String(p.photo || "").trim(),
        });
      });
    } catch (e) { resolve({}); }
  });
}

// Квадрат 240×240 из любого фото (ссылка или файл): на странице это кружок 60px.
async function smallPhoto(src) {
  if (!src) return "";
  if (!/^data:image\//i.test(src)) return /^https:\/\//i.test(src) ? src : "";
  try {
    const img = await new Promise((ok, no) => {
      const i = new Image();
      i.onload = () => ok(i); i.onerror = no; i.src = src;
    });
    const c = document.createElement("canvas");
    c.width = c.height = 240;
    const ctx = c.getContext("2d");
    const side = Math.min(img.width, img.height);
    ctx.drawImage(img, (img.width - side) / 2, (img.height - side) / 2, side, side, 0, 0, 240, 240);
    return c.toDataURL("image/jpeg", 0.82);
  } catch (e) { return ""; }
}

async function build() {
  if (busy) return;
  if (!items.length) return showError("в подборке нет ни одного отеля");

  const base = apiBase();
  if (!/^https?:\/\/[^\s]+$/i.test(base)) return showError("адрес платформы выглядит неверно: " + base);

  const key = (keyEl.value || "").trim();
  if (!key) {
    setKeyState("без ключа подборка не собирается", "bad");
    return showError("нужен ключ доступа — его выдаёт Иззи");
  }

  busy = true;
  buildBtn.disabled = true;
  buildBtn.textContent = "Собираю…";
  petSay("Собираю подборку…", "working");
  outEl.style.display = "none";

  // Профиль менеджера — на страницу подборки вместо поиска (владелец 25.11.2026).
  // Фото берём из профиля расширения и ужимаем до 240×240: страница не должна толстеть.
  const prof = await loadProfile();
  const payload = {
    tenant: "travelhub63",
    key,
    markup,
    manager_name: prof.name || "",
    manager_role: prof.role || "",
    manager_phone: prof.phone || "",
    manager_tg: prof.tg || "",
    manager_photo: await smallPhoto(prof.photo || ""),
    hotels: items.map(it => ({
      slug: it.slug || "",
      name: it.name,
      country: it.country || "",
      region: it.region || "",
      stars: it.stars || null,
      price: it.price,
      nights: it.nights || null,
      meal: it.meal || "",
      famtrip: false,
      image: "",
      // Рейс и состав пакета: страница подборки показывает их в карточке отеля.
      dep_time: it.dep_time || "",
      nights_text: it.nights_text || "",
      packet_name: it.packet_name || "",
      cabin: it.cabin || "",
      date_from: it.date_from || "",
      packet: it.packet || null,
    })),
  };

  const ctrl = new AbortController();
  const stop = setTimeout(() => ctrl.abort(), 20000);
  try {
    const resp = await fetch(base + "/api/podbor", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Izzi-Key": key },
      body: JSON.stringify(payload),
      signal: ctrl.signal,
    });
    const text = await resp.text();
    let data;
    try { data = JSON.parse(text); } catch (e) { data = null; }
    if (resp.status === 403) {
      setKeyState("доступ закрыт — напишите Иззи", "bad");
      showError("платформа ответила 403" + (data && data.detail ? ": " + data.detail : ""));
    } else if (!resp.ok || !data || !data.url) {
      showError(`платформа ответила ${resp.status}` + (data && (data.detail || data.error) ? ": " + (data.detail || data.error) : text ? ": " + text.slice(0, 200) : ""));
    } else {
      showResult(data);
      clearCart();
    }
  } catch (err) {
    showError(err && err.name === "AbortError"
      ? "платформа не ответила за 20 секунд (" + base + ")"
      : "нет связи с " + base + " — " + String(err && err.message || err));
  } finally {
    clearTimeout(stop);
    busy = false;
    buildBtn.disabled = items.length === 0;
    buildBtn.textContent = "Собрать подборку";
  }
}

// ---------- состояние ----------

function loadState() {
  document.body.classList.add("locked");   // до ответа сервера не показываем ничего
  chrome.storage.local.get([STORE_PICKS, "izziMarkup", "izziApi", "izziKey", "izziMarkupOn", "izziMarkupPrev", "izziAccess"], got => {
    curRole = (got.izziAccess && got.izziAccess.role) || "none";
    items = Array.isArray(got[STORE_PICKS]) ? got[STORE_PICKS] : [];
    markup = clampMarkup(got.izziMarkup === undefined ? DEFAULTS.markup : got.izziMarkup);
    markupEl.value = String(markup);
    // Переключатель наценки: без него менеджер забывал, включена она или нет.
    markupOn = got.izziMarkupOn !== false;
    markupPrev = clampMarkup(got.izziMarkupPrev === undefined ? (markup || DEFAULTS.markup) : got.izziMarkupPrev) || DEFAULTS.markup;
    cutEl.checked = markupOn;
    markupEl.disabled = !markupOn;
    if (!markupOn) { markup = 0; markupEl.value = "0"; }
    // Раньше адресом по умолчанию стоял travelhub63.ru, а платформа живёт на своём адресе.
    // У кого в браузере сохранён старый адрес — тихо переводим на новый, иначе «Проверить»
    // отвечает «доступ закрыт: ответ 404» и человек думает, что ключ неверный.
    const savedApi = (got.izziApi || "").trim();
    // Старые адреса (http, IP:8093, travelhub63.ru) больше не годятся: порт платформы
    // слушает только localhost, а браузер режет http-запросы со страницы https.
    const legacyApi = /^http:\/\//i.test(savedApi) || /:\d{4,5}\b/.test(savedApi) || /\d+\.\d+\.\d+\.\d+/.test(savedApi) || /travelhub63\.ru/i.test(savedApi);
    if (!savedApi || legacyApi) {
      apiEl.value = DEFAULTS.api;
      chrome.storage.local.set({ izziApi: DEFAULTS.api });
    } else {
      apiEl.value = savedApi;
    }
    const adv = el("adv");
    if (got.izziKey) {
      keyEl.value = got.izziKey;
      checkKey();                            // живая проверка при каждом открытии панели
    } else {
      setKeyState("без ключа доступа панель закрыта", "");
      // Нет ключа — настройки раскрываем сами: иначе человек не поймёт, куда его вставлять.
      if (adv) adv.open = true;
    }
    if (!items.length) petSay("Привет! Отметь туры — соберу подборку", "idle");
    render(items);
  });
}

chrome.storage.onChanged.addListener((changes, area) => {
  if (area !== "local") return;
  if (changes[STORE_PICKS]) {
    items = Array.isArray(changes[STORE_PICKS].newValue) ? changes[STORE_PICKS].newValue : [];
    render(items);
  }
});

// Наценка включается переключателем: выключена — цены чистые, поле неактивно,
// но прежнее значение помним, чтобы вернуть одним касанием.
let markupOn = true;
let markupPrev = DEFAULTS.markup;

function applyCut(on) {
  markupOn = !!on;
  if (!markupOn) {
    if (markup > 0) markupPrev = markup;
    markup = 0;
  } else {
    markup = markupPrev > 0 ? markupPrev : DEFAULTS.markup;
  }
  cutEl.checked = markupOn;
  markupEl.value = String(markup);
  markupEl.disabled = !markupOn;
  chrome.storage.local.set({ izziMarkup: markup, izziMarkupOn: markupOn, izziMarkupPrev: markupPrev });
  render(items);
}

cutEl.addEventListener("change", () => applyCut(cutEl.checked));

markupEl.addEventListener("input", () => {
  const raw = markupEl.value.trim();
  if (raw === "") return;
  const typed = Math.round(Number(raw));
  markup = clampMarkup(raw);
  // Если человек ввёл 25 или 0, в поле сразу видно 10 или 1 — иначе подборка посчитается
  // по одной наценке, а в поле останется другая.
  if (Number.isFinite(typed) && typed !== markup && markupEl.value !== String(markup)) {
    markupEl.value = String(markup);
  }
  if (markup > 0) markupPrev = markup;
  chrome.storage.local.set({ izziMarkup: markup, izziMarkupPrev: markupPrev });
  render(items);
});

markupEl.addEventListener("blur", () => {
  markup = clampMarkup(markupEl.value);
  markupEl.value = String(markup);
  chrome.storage.local.set({ izziMarkup: markup });
  render(items);
});

apiEl.addEventListener("change", () => {
  apiEl.value = apiBase();
  chrome.storage.local.set({ izziApi: apiEl.value });
});

keyEl.addEventListener("input", () => {
  chrome.storage.local.set({ izziKey: keyEl.value.trim() });
  setKeyState(keyEl.value.trim() ? "ключ сохранён — нажмите «Проверить»" : "без ключа подборка не собирается", "");
});

keyEl.addEventListener("change", () => {
  chrome.storage.local.set({ izziKey: keyEl.value.trim() });
  checkKey();
});

checkKeyBtn.addEventListener("click", checkKey);

// Глазок: длинный ключ не надо разглядывать в точках — можно посмотреть и сверить.
const eyeBtn = el("eye");
if (eyeBtn) {
  eyeBtn.addEventListener("click", () => {
    const shown = keyEl.type === "text";
    keyEl.type = shown ? "password" : "text";
    eyeBtn.textContent = shown ? "👁" : "🙈";
    eyeBtn.title = shown ? "Показать ключ" : "Скрыть ключ";
  });
}

// Копирование: ключ один раз вводится, дальше его переносят на другой компьютер копией.
const copyBtn = el("copykey");
if (copyBtn) {
  copyBtn.addEventListener("click", async () => {
    const val = (keyEl.value || "").trim();
    if (!val) return setKeyState("сначала вставьте ключ — копировать нечего", "bad");
    try {
      await navigator.clipboard.writeText(val);
      setKeyState("ключ скопирован — можно вставить на другом компьютере", "ok");
    } catch (e) {
      keyEl.type = "text";
      keyEl.select();
      setKeyState("скопируйте вручную: ключ выделен", "");
    }
  });
}

// Панель теперь живёт в своём ОКНЕ, а не в поп-апе. В своём окне «активная вкладка»
// = сама панель, поэтому страницу оператора ищем в обычных окнах браузера.
function opTab(cb) {
  chrome.windows.getAll({ populate: true }, wins => {
    let best = null;
    (wins || []).forEach(w => {
      if (w.type !== "normal") return;
      const t = (w.tabs || []).find(x => x.active);
      if (!t || !t.id) return;
      const rank = w.focused ? 2 : 1;
      if (!best || rank > best.rank) best = { rank: rank, tab: t };
    });
    if (best) { cb(best.tab); return; }
    chrome.tabs.query({ active: true, lastFocusedWindow: true }, tabs => cb((tabs || [])[0] || null));
  });
}

buildBtn.addEventListener("click", build);

openBtn.addEventListener("click", () => {
  if (lastUrl) chrome.tabs.create({ url: lastUrl });
});

// Образец строки с чужого сайта: нужен, когда вместо отеля читается ерунда.
// Менеджер нажимает, копирует текст и присылает в чат — по нему я правлю разбор.
sampleBtn.addEventListener("click", () => {
  opTab(tab => {
    if (!tab || !tab.id) {
      sampleHintEl.textContent = "не вижу вкладку со страницей оператора";
      return;
    }
    chrome.tabs.sendMessage(tab.id, { type: "izzi:sample" }, resp => {
      if (chrome.runtime.lastError || !resp) {
        sampleHintEl.textContent = "на этой вкладке расширение не работает — откройте страницу выдачи оператора";
        return;
      }
      const rows = resp.rows || [];
      if (!rows.length) {
        sampleHintEl.textContent = "строк с ценами на странице не нашлось";
        sampleTextEl.style.display = "none";
        return;
      }
      sampleTextEl.value = rows.join("\n\n").slice(0, 6000);
      sampleTextEl.style.display = "block";
      sampleTextEl.select();
      try {
        navigator.clipboard.writeText(sampleTextEl.value);
        sampleHintEl.textContent = "образец скопирован — пришлите его в чат Иззи";
      } catch (e) {
        sampleHintEl.textContent = "образец выделен — скопируйте и пришлите в чат Иззи";
      }
    });
  });
});

el("clear").addEventListener("click", () => {
  chrome.runtime.sendMessage({ type: "clear" }, () => {
    if (chrome.runtime.lastError) console.warn(chrome.runtime.lastError.message);
    items = [];
    outEl.style.display = "none";
    openBtn.style.display = "none";
    lastUrl = "";
    render(items);
  });
});

// Питомец: по клику говорит что-нибудь по делу — чтобы не был мёртвой картинкой.
const petPhrases = [
  "Галочки ставятся у цен на странице оператора",
  "Наценку можно от 0 до 10 процентов",
  "Без ключа подборку не соберу — так задумано",
  "Соберу ссылку — её можно отправить туристу",
  "Устал? Я тоже. Но подборку доделаем",
];
let petPhraseIdx = 0;
let petClickTimer = null;

// Пока менеджер думает, питомец не стоит столбом: сам себе придумывает занятие.
const petMoods = ["think", "surprise", "happy", "sleep"];
function schedulePetIdle() {
  clearTimeout(petIdleTimer);
  if (petPaused) return;
  const wait = 20000 + Math.random() * 20000;
  petIdleTimer = setTimeout(() => {
    if (petPaused || busy || document.body.classList.contains("locked")) { schedulePetIdle(); return; }
    if (Math.random() < 0.45) {
      petSay(petPhrases[petPhraseIdx++ % petPhrases.length], "idle");
    } else {
      const mood = petMoods[Math.floor(Math.random() * petMoods.length)];
      setPetMood(mood);
      if (mood === "think") petBubble.textContent = "Думаю, что предложить туристу";
      if (mood === "surprise") petBubble.textContent = "Ох, сколько вариантов";
      if (mood === "sleep") petBubble.textContent = "...zzz";
      if (mood === "happy") petBubble.textContent = "Хороший день, чтобы продать тур";
      setTimeout(() => { if (!petPaused) setPetMood("idle"); }, mood === "sleep" ? 3200 : 2000);
    }
    schedulePetIdle();
  }, wait);
}

if (petEl) {
  // одиночный клик — фраза, двойной — остановка. Ждём 260 мс, чтобы не было двух фраз подряд.
  petEl.addEventListener("click", () => {
    if (petAway) { petCall(); return; }          // питомец на странице — клик зовёт его домой
    clearTimeout(petClickTimer);
    petClickTimer = setTimeout(() => {
      if (petPaused) return;
      petSay(petPhrases[petPhraseIdx++ % petPhrases.length], "happy");
    }, 260);
  });

  petEl.addEventListener("dblclick", () => {
    if (petAway) { petCall(); return; }
    clearTimeout(petClickTimer);
    petPaused = !petPaused;
    if (petPaused) {
      setPetMood("rest");
      petBubble.className = "";
      petBubble.textContent = "Сел на месте. Двойной клик — поедем дальше";
      clearTimeout(petTimer);
    } else {
      petSay("Отдохнул! Что собираем?", "happy");
      schedulePetIdle();
    }
  });
  schedulePetIdle();
}

// Питомец выходит из панели на страницу оператора и гуляет там.
// Если вкладка открыта до обновления расширения, в ней живёт старый скрипт без этой команды:
// тогда один раз перезагружаем страницу и пробуем снова — иначе «не хочет гулять» без причины.
function petRelease(tabId, done, allowReload) {
  chrome.tabs.sendMessage(tabId, { type: "izzi:pet-out" }, resp => {
    const failed = !!chrome.runtime.lastError || !resp;
    if (!failed) { done(resp); return; }
    if (!allowReload) { done(null); return; }
    chrome.tabs.reload(tabId, {}, () => {
      if (chrome.runtime.lastError) { done(null); return; }
      setTimeout(() => petRelease(tabId, done, false), 2200);
    });
  });
}

// Питомец живёт в панели. Ушёл гулять — из панели исчезает (на его месте пунктир «гуляю»),
// вернулся — снова сидит здесь. Никакого второго такого же рядом.
// Панель должна быть широкой. Если Chrome ещё держит в памяти СТАРЫЙ манифест
// (поп-ап 372px), панель сама открывает себя отдельным окном 1000px и закрывает поп-ап.
// panel.html/panel.js Chrome читает с диска при каждом открытии — перезагрузка расширения не нужна.
(function widenPanel() {
  if (location.search.indexOf("win=1") >= 0) return;
  if (window.innerWidth >= 700) return;
  try {
    chrome.windows.create({
      url: chrome.runtime.getURL("panel.html?win=1"),
      type: "popup", width: 1000, height: 680, focused: true
    }, () => { try { window.close(); } catch (e) {} });
  } catch (e) {}
})();

const petOutBtn = el("petout");
let petAway = false;

function setPetAway(away, save) {
  petAway = !!away;
  document.body.classList.toggle("pet-away", petAway);
  if (petOutBtn) {
    petOutBtn.textContent = petAway ? "Домой" : "Гулять";
    petOutBtn.title = petAway ? "Позвать питомца обратно в панель"
                              : "Выпустить питомца гулять по странице оператора";
  }
  if (petEl) {
    petEl.title = petAway ? "Иззи гуляет по странице. Нажми — позову обратно"
                          : "Иззи. Двойной клик — сядет на месте";
  }
  if (save) { try { chrome.storage.local.set({ izziPetAway: petAway }); } catch (e) {} }
  if (petAway) {
    // на его месте — полутень сидящего кадра: видно, что он есть, но он не здесь
    const shadow = el("petshadow");
    if (shadow) shadow.src = petFrame("idle");
    clearTimeout(petTimer);
    clearTimeout(petIdleTimer);
    if (petBubble) { petBubble.className = ""; petBubble.textContent = "Гуляю по странице. Нажми на место — вернусь"; }
  } else {
    setPetMood("idle");
    schedulePetIdle();
  }
}

// Позвать питомца домой: команда на активную вкладку, а если её нет или он не отвечает —
// всё равно возвращаем его в панель, чтобы питомец не застрял «в гостях» навсегда
function petCall() {
  opTab(tab => {
    if (!tab || !tab.id) { setPetAway(false, true); petSay("Я дома", "idle", true); return; }
    chrome.tabs.sendMessage(tab.id, { type: "izzi:pet-back" }, resp => {
      const ok = !chrome.runtime.lastError && resp && resp.ok;
      setPetAway(false, true);
      petSay(ok ? "Вернулся в панель. Что собираем?" : "Я дома, гулять было негде", "happy", true);
    });
  });
}

if (petOutBtn) {
  petOutBtn.addEventListener("click", () => {
    if (petAway) { petCall(); return; }
    opTab(tab => {
      if (!tab || !tab.id) { petSay("Не вижу вкладку со страницей", "sad", true); return; }
      petSay("Сейчас выйду погулять", "idle", true);
      petRelease(tab.id, resp => {
        if (!resp) {
          petSay("Здесь негде гулять — нужна страница оператора", "sad", true);
          return;
        }
        if (resp.ok) setPetAway(true, true);
        else petSay("Я уже гуляю там", "idle", true);
      }, true);
    });
  });
}

// Состояние «гуляет» помним между открытиями панели: вкладку могли закрыть, тогда он не в гостях
try {
  chrome.storage.local.get(["izziPetAway"], r => {
    if (!r || !r.izziPetAway) return;
    opTab(tab => {
      if (!tab || !tab.id) return;
      chrome.tabs.sendMessage(tab.id, { type: "izzi:pet-where" }, resp => {
        if (chrome.runtime.lastError) return;
        setPetAway(!!(resp && resp.here), true);
      });
    });
  });
  chrome.storage.onChanged.addListener((ch, area) => {
    if (area !== "local" || !ch.izziPetAway) return;
    setPetAway(!!ch.izziPetAway.newValue, false);
  });
} catch (e) {}

loadState();
