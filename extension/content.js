// IzzI 1.0.0 — галочки у цен на странице оператора.
// Данные берём только из самой вёрстки: сначала data-атрибуты (если оператор их отдаёт),
// потом текст строки. Чужие API не используем, исходные цены не меняем.
//
// Что читаем из строки: отель, цена, ночи, питание, страна/регион/звёзды, ссылка.

(() => {
  if (window.__izziExt08) return;
  // Наша же страница подборки (/p/<id>) и лендинг кампании (/l/<id>) — не выдача оператора.
  // Галочек там быть не должно: на них цена уже с наценкой, и её можно было бы «выбрать» заново.
  const HOST = location.hostname;
  const OUR_HOST = /(^|\.)travelhub63\.ru$/i.test(HOST) || HOST === "127.0.0.1" || HOST === "localhost";
  if (OUR_HOST && /^\/(p|l)\//.test(location.pathname)) return;
  window.__izziExt08 = true;

  const ROW_SELECTORS = [
    "tr",
    "article",
    ".tour-card",
    ".tour-row",
    ".result-row",
    ".tour-item",
    ".search-result-item",
    ".hotel-card",
  ];

  const NAME_SELECTORS = [
    ".hotel-name", ".hotelname", ".link-hotel", ".hotel", ".name", ".title",
    "h3", "h2", "h4", "a[href*='hotel']", "a",
  ];

  const PRICE_SELECTORS = [
    ".price", ".td_price", ".tour-price", ".price-value", ".cost", ".amount", ".sum", "[data-price]",
  ];

  const MEAL_WORDS = [
    ["ультра всё включено", "ультра всё включено"],
    ["ультра все включено", "ультра всё включено"],
    ["всё включено", "всё включено"],
    ["все включено", "всё включено"],
    ["полный пансион", "полный пансион"],
    ["полупансион", "полупансион"],
    ["завтраки", "завтраки"],
    ["завтрак", "завтраки"],
    ["без питания", "без питания"],
  ];

  const MEAL_CODES = {
    UAI: "ультра всё включено", AI: "всё включено", FB: "полный пансион",
    HB: "полупансион", BB: "завтраки", RO: "без питания", OB: "без питания", SC: "без питания",
  };

  const registry = new Map(); // id -> {row, input, label, data}
  const seen = new WeakSet();

  // ---------- разбор ----------

  function norm(text) {
    // На выдаче r-express пробелы в цене — узкие неразрывные (U+202F/U+2009),
    // из-за них «63 046» не читалось как число.
    return (text || "").replace(/[\u00a0\u202f\u2009]/g, " ").replace(/[ \t]+/g, " ").replace(/\s*\n\s*/g, " ").trim();
  }

  function attrOf(el, names) {
    for (const n of names) {
      const v = el.getAttribute && el.getAttribute(n);
      if (v && String(v).trim()) return String(v).trim();
    }
    return "";
  }

  function intFrom(value) {
    if (value === null || value === undefined) return null;
    // Берём ТОЛЬКО ПЕРВОЕ число строки. Раньше все цифры склеивались подряд, и цена
    // «97 862,15 RUB (курс на 24.11.2026)» превращалась в 978 621 524 — наценка добавляла
    // к ней «миллион» (жалоба владельца 24.11.2026). Дата курса в цену входить не должна.
    const flat = String(value).replace(/[\u00a0\u202f\u2009]/g, " ");
    const hit = flat.match(/(?:\d[\d ]{0,20}\d|\d)(?:[.,]\d{1,2})?/);
    if (!hit) return null;
    let t = hit[0].replace(/ /g, "");
    if (t.replace(/[.,]/g, "").length > 9) return null;
    // "125000.50" и "125000,50" — это рубли с копейками, копейки отбрасываем
    const dec = t.match(/[.,](\d{1,2})$/);
    t = dec ? t.slice(0, dec.index) : t.replace(/[.,]/g, "");
    const n = parseInt(t, 10);
    // Больше 100 млн в строке тура не бывает: это склейка цифр, а не цена.
    if (!Number.isFinite(n) || n > 99999999) return null;
    return n;
  }

  function priceFromText(text) {
    const m = text.match(/(\d[\d\s]{2,})(?:[.,]\d{2})?\s*(?:₽|руб\.?|rub|р\.)/i);
    if (!m) return null;
    const n = intFrom(m[1]);
    return n && n > 1000 ? n : null;
  }

  function priceOf(row, text) {
    // Если цену на странице мы уже перекрасили наценкой — берём исходную, иначе
    // при следующем проходе наценка наложится на наценку.
    const marked = row.querySelector("[data-izzi-base-price]");
    if (marked) {
      const base = parseInt(marked.getAttribute("data-izzi-base-price"), 10);
      if (Number.isFinite(base) && base > 1000) return base;
    }
    const direct = intFrom(attrOf(row, ["data-price", "data-cost", "data-price-rub", "data-amount"]));
    if (direct && direct > 1000) return direct;
    for (const sel of PRICE_SELECTORS) {
      const el = row.querySelector(sel);
      if (!el) continue;
      const fromAttr = intFrom(attrOf(el, ["data-price", "data-value", "content"]));
      if (fromAttr && fromAttr > 1000) return fromAttr;
      const t = norm(el.textContent);
      const n = priceFromText(t) || (intFrom(t) > 1000 ? intFrom(t) : null);
      if (n) return n;
    }
    return priceFromText(text);
  }

  // Идентификатор отеля у оператора — это не название. Без букв строку в подборку не берём:
  // иначе в карточках туриста вместо «Voyage Kundu» стоит «1019060».
  // Категория номера и тип питания отелем не являются: на выдаче Fun&Sun в колонке
  // названия попадалось «Эконом», и в подборке туриста ждал «Эконом» вместо отеля.
  const NOT_A_HOTEL = new Set([
    "эконом", "эконом-класс", "эконом класс", "стандарт", "стандартный", "стандартный номер",
    "люкс", "полулюкс", "премиум", "suite", "standard", "deluxe", "superior", "economy",
    "номер", "room", "2ad", "1ad", "3ad", "без питания", "завтрак", "завтраки",
    "всё включено", "все включено", "полный пансион", "полупансион", "питание",
    "all inclusive", "half board", "bed & breakfast", "bed and breakfast",
    "тур", "туры", "вылет", "перелёт", "перелет", "даты", "цена", "итого", "оператор",
  ]);

  function looksLikeName(t) {
    const s = norm(t).replace(/^#+\s*/, "");
    if (s.length < 3 || s.length > 120) return false;
    if (NOT_A_HOTEL.has(s.toLowerCase().trim())) return false;
    if (!/[A-Za-zА-Яа-яЁё]{2,}/.test(s)) return false;
    if (/^(id|hotel\s*id|код|артикул)\b/i.test(s)) return false;
    if (/^(?:\d[\s\-_.:/]*){4,}$/.test(s)) return false;
    return true;
  }

  function nameOf(row, text) {
    const direct = attrOf(row, ["data-hotel-name", "data-hotelname", "data-hotel", "data-name"]);
    if (looksLikeName(direct)) return norm(direct).slice(0, 120);
    for (const sel of NAME_SELECTORS) {
      const el = row.querySelector(sel);
      if (!el) continue;
      if (el.querySelector("tr")) continue; // это контейнер, а не название
      const t = norm(el.textContent);
      if (looksLikeName(t)) return t.slice(0, 120);
    }
    // запасной путь: текст до цены или до слова «ноч»
    let t = text;
    const cut = t.search(/ноч|\d[\d\s]{2,}\s*(?:₽|руб)|перелет|вылет/i);
    if (cut > 0) t = t.slice(0, cut);
    t = t.replace(/^[\d\s★*]+/, "").replace(/^от\s+/i, "").trim();
    // Последний шанс тоже проверяем: если букв нет («— 7»), это не отель, а обрывок строки.
    return looksLikeName(t) ? t.slice(0, 120) : "";
  }

  function nightsOf(row, text) {
    const direct = intFrom(attrOf(row, ["data-nights", "data-nights-count", "data-nights_qty"]));
    if (direct && direct > 0 && direct < 60) return direct;
    const m = text.match(/(\d{1,2})\s*(?:ноч|ночей|ночи|н\.(?=\s|$)|nights?)/i);
    if (m) {
      const n = parseInt(m[1], 10);
      if (n > 0 && n < 60) return n;
    }
    return null;
  }

  function mealOf(row, text) {
    const rawMeal = attrOf(row, ["data-meal", "data-meal-type", "data-food", "data-board"]);
    // В data-meal иногда лежит идентификатор («1271»), а не тип питания — это не питание.
    const direct = rawMeal && !/^[\d\s]+$/.test(rawMeal) ? rawMeal : "";
    if (direct) {
      const code = direct.toUpperCase().replace(/[^A-Z]/g, "");
      return MEAL_CODES[code] || direct.slice(0, 40);
    }
    const low = text.toLowerCase();
    for (const [needle, label] of MEAL_WORDS) {
      if (low.includes(needle)) return label;
    }
    const code = low.match(/\b(uai|ai|fb|hb|bb|ro|ob)\b/i);
    if (code) return MEAL_CODES[code[1].toUpperCase()] || "";
    return "";
  }

  function photoOf(row) {
    for (const img of row.querySelectorAll("img")) {
      const src = img.currentSrc || img.src || attrOf(img, ["data-src", "data-original", "data-lazy"]);
      if (!src) continue;
      const file = src.split(/[?#]/)[0].toLowerCase();
      if (/(?:star|icon|logo|sprite|flag)/.test(file)) continue;
      const width = img.naturalWidth || img.width;
      const height = img.naturalHeight || img.height;
      if ((width && width < 80) || (height && height < 80)) continue;
      try { return new URL(src, location.href).href; } catch (e) { /* пробуем следующее фото */ }
    }
    return "";
  }

  function shortDesc(parts) {
    const seenParts = new Set();
    const values = [];
    for (const part of parts) {
      const value = norm(part).slice(0, 80);
      const key = value.toLowerCase();
      if (!value || seenParts.has(key)) continue;
      seenParts.add(key);
      values.push(value);
    }
    const text = values.join(" · ");
    if (text.length <= 120) return text;
    const cut = text.slice(0, 119);
    const boundary = cut.lastIndexOf(" ");
    return (boundary > 0 ? cut.slice(0, boundary) : cut).replace(/[\s·.,;:\-]+$/, "") + "…";
  }

  function descOf(row, text, meal) {
    const parts = [meal];
    function detail(attrs, selectors) {
      let value = attrOf(row, attrs);
      if (!value) {
        for (const sel of selectors) {
          const found = row.querySelector(sel);
          if (!found) continue;
          value = norm(found.textContent);
          if (value) break;
        }
      }
      parts.push(value);
      return value;
    }
    detail(["data-room-type", "data-room-name", "data-room"],
      [".room-type", ".room-name", ".room"]);
    const sea = detail(["data-sea-distance", "data-distance-to-sea", "data-sea"],
      [".sea-distance", ".distance-to-sea"]);
    if (!sea) {
      const match = text.match(/(?:до\s+моря\s*(?:—|-|:)?\s*\d+(?:[.,]\d+)?\s*(?:км|м)\b|\d+(?:[.,]\d+)?\s*(?:км|м)\s+до\s+моря)/i);
      if (match) parts.push(match[0]);
    }
    const area = detail(["data-room-area", "data-area"], [".room-area", ".area"]);
    if (!area) {
      const match = text.match(/\b\d+(?:[.,]\d+)?\s*м²\b/i);
      if (match) parts.push(match[0]);
    }
    detail(["data-category", "data-hotel-category", "data-room-category"],
      [".hotel-category", ".room-category", ".category"]);
    return shortDesc(parts);
  }

  function linkOf(row, id) {
    const anchor = row.querySelector("a[href]");
    const own = anchor ? anchor.getAttribute("href") : "";
    const direct = attrOf(row, ["data-url", "data-href", "data-link"]);
    for (const href of [own, direct]) {
      if (!href) continue;
      try {
        const url = new URL(href, location.href);
        if (/^https?:$/.test(url.protocol)) return url.href;
      } catch (e) { /* пробуем резервный адрес */ }
    }
    try {
      const fallback = new URL(location.href);
      fallback.hash = row.id || id;
      return new URL(fallback.href, location.href).href;
    } catch (e) {
      return "";
    }
  }

  function slugOf(row) {
    const direct = attrOf(row, ["data-slug", "data-hotel-slug", "data-hotel-id", "data-id"]);
    if (direct) return direct.slice(0, 60);
    const a = row.querySelector("a[href]");
    if (a) {
      const href = a.getAttribute("href") || "";
      const m = href.match(/(?:hotel|hotels)\/([a-z0-9\-_]+)/i) || href.match(/[?&]hotel=([a-z0-9\-_]+)/i);
      if (m) return m[1].slice(0, 60);
    }
    return "";
  }

  // ---------- СамоСофт: одна вёрстка на десяток операторов ----------
  // У ПАКС, Спейс-Трэвел, Амботис, СамоСлетат и BGO выдача — это table.res,
  // где каждая строка = тур, а колонки имеют постоянные классы. Поэтому разбор
  // общий: сайт опознаём по .samo_container, дальше читаем колонки по классам.
  // Отдельный код нужен только Коралу (своя система) и Пегасу (закрыт входом).
  function самоСофт(row) {
    if (!row.closest) return null;
    const table = row.closest("table.res");
    if (!table) return null;
    if (!document.querySelector(".samo_container, .samosoft")) return null;
    const cell = sel => row.querySelector(sel);
    const nameEl = cell("td.link-hotel") || cell("td.hotel-name");
    if (!nameEl) return null;
    const name = norm(nameEl.innerText || nameEl.textContent)
      .replace(/\s*\([^)]*\)\s*$/, "")
      .trim();
    if (!name || name.length < 3) return null;

    const priceEl = cell("td.td_price span.price") || cell("td.td_price");
    let price = 0;
    if (priceEl) {
      const conv = intFrom(priceEl.getAttribute("data-converted-price-number"));
      const cur = (priceEl.getAttribute("data-currency_title") || "").toUpperCase();
      if (conv > 1000 && (cur === "" || cur === "RUB")) price = conv;
      else price = priceFromText(norm(priceEl.textContent)) || (conv > 1000 ? conv : 0);
    }
    if (!price) price = priceOf(row, norm(row.innerText || row.textContent));
    if (!price) return null;

    const dateRaw = norm((cell("td.arrival") || {}).innerText || "");
    const dm = dateRaw.match(/(\d{2})\.(\d{2})\.(\d{4})/);
    const date_from = dm ? `${dm[3]}-${dm[2]}-${dm[1]}` : "";
    const nights = intFrom(norm((cell("td.tour-nights") || {}).innerText || "")) || null;
    const meal = norm((cell("td.hotel-meals") || {}).innerText || "") || null;
    const room = norm((cell("td.hotel-room") || {}).innerText || "") || "";
    const starsMatch = name.match(/(\d)\s*\*/);
    const linkEl = nameEl.querySelector("a");
    const id = [name, price, nights || "", date_from, meal || ""].join("|");

    // Рейс: на r-express (СамоСофт) время вылета лежит в span.helpalt ячейки arrival,
    // ночи — «6 +1» (ночь в пути), перевозчик и класс — в td.tour и td.nw.transport.
    // Номер рейса и обратный сегмент анонимно не отдаются — их читает readPacket по клику.
    const arrCell = cell("td.arrival");
    const helpEl = arrCell && arrCell.querySelector("span.helpalt");
    const nightsTxt = norm((cell("td.c.tour-nights") || cell("td.tour-nights") || {}).innerText || "");
    const addEl = row.querySelector("span.additional");

    return {
      id,
      slug: slugOf(row),
      name,
      price,
      nights,
      meal,
      dep_time: norm((helpEl && helpEl.innerText) || "") || "",
      nights_text: nightsTxt || "",
      packet_name: norm((cell("td.tour") || {}).innerText || "") || "",
      cabin: norm((cell("td.nw.transport") || {}).innerText || "") || "",
      packet_type: row.getAttribute("data-packet-type") || "",
      has_packet: !!addEl,
      // ключ запроса «состав пакета»: без него сайт не отдаёт рейсы туда-обратно
      cat_claim: row.getAttribute("data-cat-claim") || "",
      townfrom: row.getAttribute("data-townfrom") || "",
      state: row.getAttribute("data-state") || "",
      statefrom: row.getAttribute("data-statefrom") || "",
      photo: photoOf(row),
      desc: [room, meal].filter(Boolean).join(" · "),
      link: (linkEl && linkEl.href) || "",
      country: attrOf(row, ["data-country"]),
      region: attrOf(row, ["data-region", "data-resort"]),
      stars: starsMatch ? parseInt(starsMatch[1], 10) : intFrom(attrOf(row, ["data-stars"])),
      operator: attrOf(row, ["data-operator"]),
      date_from,
      url: location.href,
      source: "samosoft",
    };
  }

  // ---------- состав пакета: рейс туда-обратно, трансфер, страховка ----------
  // Сайт рисует состав пакета по клику на «i» в строке, но синтетический клик из расширения
  // его обработчик не принимает. Тот же ответ отдаётся обычным GET-запросом samo_action=CONTENT
  // (проверено без входа в кабинет), поэтому ни пароль, ни клик не нужны.

  function decodeJs(s) {
    return String(s)
      .replace(/\\u([0-9a-fA-F]{4})/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
      .replace(/\\\//g, "/")
      .replace(/\\"/g, '"')
      .replace(/\\r/g, "")
      .replace(/\\n/g, "\n");
  }

  function parsePacket(jsText) {
    const m = String(jsText).match(/modal\("([\s\S]*?)"\);/);
    const raw = decodeJs(m ? m[1] : jsText);
    const doc = new DOMParser().parseFromString(raw, "text/html");
    return [...doc.querySelectorAll("tr")].map(tr => {
      const cap = tr.querySelector("td.caption");
      const tds = tr.querySelectorAll("td");
      const text = norm((tds[tds.length - 1] || tr).textContent || "");
      const cls = String(tr.className || "");
      const kind = /freight_/.test(cls) ? "flight"
        : /service_/.test(cls) ? "transfer"
        : /hotel_/.test(cls) ? "hotel"
        : /insure_/.test(cls) ? "insure" : "other";
      return { kind, dates: norm((cap && cap.textContent) || ""), text };
    }).filter(r => r.text && r.kind !== "other");
  }

  async function fetchPacket(data) {
    if (!data || !data.cat_claim) return null;
    const q = new URLSearchParams({
      samo_action: "CONTENT",
      LANG: "ru", // без него сайт отдаёт состав пакета по-английски
      TOWNFROMINC: data.townfrom || "",
      STATEINC: data.state || "",
      STATEFROM: data.statefrom || "",
      CATCLAIM: data.cat_claim,
    });
    let resp;
    try {
      resp = await fetch("/search_tour?" + q.toString(), { credentials: "same-origin" });
    } catch (e) {
      return null;
    }
    if (!resp || !resp.ok) return null;
    const rows = parsePacket(await resp.text());
    const flights = rows.filter(r => r.kind === "flight");
    if (!flights.length && !rows.length) return null;
    const first = flights[0] || null;
    const last = flights.length > 1 ? flights[flights.length - 1] : null;
    const day = s => (String(s || "").split("-")[0] || "").trim();
    return {
      out_date: first ? day(first.dates) : "",
      out: first ? first.text : "",
      back_date: last ? day(last.dates) : "",
      back: last ? last.text : "",
      transfer: rows.some(r => r.kind === "transfer"),
      hotel: (rows.find(r => r.kind === "hotel") || {}).text || "",
      insure: (rows.find(r => r.kind === "insure") || {}).text || "",
      items: rows.map(r => r.kind + "|" + r.dates + "|" + r.text),
    };
  }

  // Обогащение уже поставленной галочки: состав пакета догружается вторым сообщением,
  // чтобы менеджер не ждал сеть перед тем, как увидеть отель в подборке.
  async function enrich(data, box) {
    if (!data.has_packet || data.packet) return;
    const packet = await fetchPacket(data);
    if (!packet) return;
    const input = box.querySelector("input");
    if (!input || !input.checked) return; // галочку успели снять — не воскрешаем запись
    const merged = Object.assign({}, data, { packet });
    // Догрузка состава идёт тем же путём, что и сама галочка: прямо в хранилище.
    writePicks("pick", merged).catch(() => { /* хранилище недоступно — строка останется без состава */ });
  }

  function readRow(row) {
    const samo = самоСофт(row);
    if (samo) return samo;
    const text = norm(row.innerText || row.textContent || "");
    if (!text || text.length < 8) return null;
    const price = priceOf(row, text);
    if (!price) return null;
    const name = nameOf(row, text);
    if (!name || name.length < 2) return null;
    const nights = nightsOf(row, text);
    const meal = mealOf(row, text);
    const slug = slugOf(row);
    const opForId = attrOf(row, ["data-operator"]) || "";
    const dateForId = attrOf(row, ["data-date-from", "data-departure"]) || "";
    const id = attrOf(row, ["data-offer-id", "data-offer", "data-row-id"]) ||
      [slug || name, price, nights || "", meal || "", opForId, dateForId].join("|");
    return {
      id,
      slug,
      name,
      price,
      nights,
      meal,
      photo: photoOf(row),
      desc: descOf(row, text, meal),
      link: linkOf(row, id),
      country: attrOf(row, ["data-country"]),
      region: attrOf(row, ["data-region", "data-resort"]),
      stars: intFrom(attrOf(row, ["data-stars"])),
      operator: attrOf(row, ["data-operator"]),
      date_from: attrOf(row, ["data-date-from", "data-departure"]),
      url: location.href,
    };
  }

  // ---------- вставка галочки ----------

  function makeLabel(data) {
    const box = document.createElement("label");
    box.className = "izzi-pick";
    box.setAttribute("data-izzi-id", data.id);
    // данные строки дублируем в атрибут: и для отладки на чужой вёрстке, и для автотеста
    box.setAttribute("data-izzi-offer", JSON.stringify(data));
    box.title = `IzzI: добавить в подборку — ${data.name}, до ${data.price} ₽`;
    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.setAttribute("aria-label", "Добавить в подборку IzzI");
    const cap = document.createElement("span");
    cap.className = "izzi-cap";
    cap.textContent = "в подборку";
    box.appendChild(cb);
    box.appendChild(cap);
    return { box, cb };
  }

  // Владелец 25.11.2026: «синий круг видишь? там хочу галочку» — галочка должна стоять
  // у цены, в пустой колонке перед ней, а не отдельной первой колонкой слева.
  function priceCell(row, data) {
    const want = String(data && data.price || "").replace(/\D/g, "");
    if (!want) return null;
    let last = null;
    for (const td of row.children) {
      const t = (td.textContent || "").replace(/\s/g, "");
      if (t.indexOf(want) !== -1) last = td;
    }
    return last;
  }

  function place(row, box, data) {
    if (row.tagName === "TR") {
      const td = document.createElement("td");
      td.className = "izzi-pick-cell";
      td.appendChild(box);
      const price = priceCell(row, data);
      // Пустая колонка перед ценой — родное место для галочки: вставляем внутрь неё,
      // тогда колонки таблицы не съезжают относительно заголовков.
      const host = price && price.previousElementSibling;
      if (host && host.tagName === "TD" && !(host.textContent || "").trim() &&
          !host.querySelector("table, td") && !host.classList.contains("izzi-pick-cell")) {
        host.classList.add("izzi-pick-cell");
        host.appendChild(box);
        return true;
      }
      // Нет пустой ячейки — ставим галочку внутрь ячейки цены, чтобы не сдвигать колонки.
      if (price && price.parentNode === row) {
        price.classList.add("izzi-pick-host");
        price.appendChild(box);
        return true;
      }
      else if (row.lastElementChild) row.insertBefore(td, row.lastElementChild);
      else row.appendChild(td);
      return true;
    }
    if (getComputedStyle(row).position === "static") row.style.position = "relative";
    row.appendChild(box);
    return true;
  }

  function looksLikeContainer(row) {
    if (row.closest && row.closest("thead")) return true; // шапка таблицы — не тур
    const cells = row.children || [];
    if (cells.length && !Array.from(cells).some(c => c.tagName === "TD")) return true; // только <th>
    if (row.querySelector("tr")) return true; // таблица внутри таблицы — это контейнер
    if (row.classList && row.classList.contains("izzi-pick")) return true;
    const style = getComputedStyle(row);
    if (style.display === "none" || style.visibility === "hidden") return true;
    return false;
  }

  // Отправка в background с повтором: MV3-воркер просыпается не мгновенно, и первое сообщение
  // сразу после старта браузера иногда теряется («Receiving end does not exist»).
  // Подборка пишется прямо в chrome.storage.local, без service worker.
  // Владелец 25.11.2026: галочки стоят, а в подборке пусто — в MV3 воркер засыпает,
  // и сообщение через runtime терялось. Хранилище доступно и когда воркер спит.
  let picksQueue = Promise.resolve();

  function pickId(it) {
    if (it && it.id) return String(it.id);
    return [it && it.name, it && it.price, it && it.nights, it && it.meal]
      .map(v => (v === null || v === undefined ? "" : String(v))).join("|");
  }

  function writePicks(type, item) {
    picksQueue = picksQueue.then(() => new Promise((resolve, reject) => {
      try {
        chrome.storage.local.get(["izziPicks"], got => {
          if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
          const items = Array.isArray(got.izziPicks) ? got.izziPicks.slice() : [];
          const key = pickId(item);
          const i = items.findIndex(x => pickId(x) === key);
          if (type === "unpick") { if (i >= 0) items.splice(i, 1); }
          else if (i < 0) items.push(item);
          else items[i] = Object.assign({}, items[i], item);
          chrome.storage.local.set({ izziPicks: items }, () => {
            if (chrome.runtime.lastError) return reject(new Error(chrome.runtime.lastError.message));
            resolve(items.length);
          });
        });
      } catch (e) { reject(e); }
    }));
    return picksQueue;
  }

  function markSaved(box) {
    box.setAttribute("data-izzi-saved", "1");
    box.classList.remove("izzi-failed");
    box.removeAttribute("title");
  }

  function markFailed(box) {
    box.classList.add("izzi-failed");
    box.setAttribute("title", "Не сохранилось: обновите страницу (F5) — расширение только что обновилось");
    // Галочка без записи хуже пустой: человек думает, что тур уже в подборке. Снимаем.
    const input = box.querySelector("input");
    if (input) input.checked = false;
    box.classList.remove("on");
  }

  function sendWithRetry(msg, attempt, box, checked) {
    writePicks(msg.type, msg.item).then(
      () => markSaved(box),
      err => {
        const input = box.querySelector("input");
        if (input && input.checked !== checked) return; // человек уже переставил галочку иначе
        if (attempt < 4) return setTimeout(() => sendWithRetry(msg, attempt + 1, box, checked), 200 * (attempt + 1));
        markFailed(box);
        console.warn("[IzzI] не сохранено:", err && err.message);
      }
    );
  }

  // ---------- наценка на странице ----------
  // Менеджер смотрит цены на странице оператора, а не в собранной подборке — значит и наценка
  // должна быть видна здесь. Исходную цену запоминаем в атрибуте: 0% возвращает всё как было,
  // а повторный проход читает базу, а не уже перекрашенное число (иначе наценка на наценку).

  let markup = 0;

  function money(n) {
    return String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  }

  function clampMarkup(v) {
    const n = Math.round(Number(v));
    if (!Number.isFinite(n)) return 0;
    return Math.min(10, Math.max(0, n));
  }

  function priceElementOf(row) {
    for (const sel of PRICE_SELECTORS) {
      const el = row.querySelector(sel);
      if (el && /\d/.test(el.textContent || "")) return el;
    }
    for (const el of row.querySelectorAll("*")) {
      if (el.children.length) continue;
      if (PRICE_TEXT_RE.test(el.textContent || "")) return el;
    }
    return null;
  }

  function repaint(entry) {
    if (!entry.priceEl) entry.priceEl = priceElementOf(entry.row);
    const el = entry.priceEl;
    if (!el) return;
    if (!el.hasAttribute("data-izzi-base-price")) {
      const base = intFrom(el.textContent);
      if (!base || base < 1000 || base > 99999999) return;
      el.setAttribute("data-izzi-base-price", String(base));
      el.setAttribute("data-izzi-base-text", el.textContent);
    }
    const base = parseInt(el.getAttribute("data-izzi-base-price"), 10);
    const original = el.getAttribute("data-izzi-base-text") || "";
    // Валютные цены (USD/EUR) не перекрашиваем: наценка считается в рублях, а «1 123 USD»
    // с наценкой 2% читается как ошибка (жалоба владельца 24.11.2026).
    if (/(USD|EUR|US\$|\$|€)/i.test(original)) return;
    if (!markup) {
      if (el.textContent !== original) el.textContent = original;
      el.removeAttribute("data-izzi-shown");
      return;
    }
    const shown = Math.round(base * (1 + markup / 100));
    // Конец совпадения — цифра, иначе съедаем пробел перед «₽» и выходит «309 658₽».
    const next = original.replace(/(\d[\d\s\u00a0]*\d)(?:[.,]\d{2})?/, money(shown));
    if (el.textContent !== next) el.textContent = next;
    el.setAttribute("data-izzi-shown", String(shown));
  }

  function repaintAll() {
    // По одной строке и с защитой: на живой выдаче r-express (300 строк) одна кривая
    // строка роняла весь проход, и часть цен оставалась без наценки.
    registry.forEach(entry => {
      try { repaint(entry); } catch (e) { /* одна строка не должна ломать остальные */ }
    });
  }

  try {
    chrome.storage.local.get(["izziMarkup"], got => {
      markup = clampMarkup(got && got.izziMarkup);
      repaintAll();
    });
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local" || !changes.izziMarkup) return;
      markup = clampMarkup(changes.izziMarkup.newValue);
      repaintAll();
    });
  } catch (e) { /* хранилище недоступно — работаем без наценки */ }

  // Ручная установка наценки событием на странице: нужно приёмке и, если понадобится,
  // встраиванию в чужую панель. Значение клампится так же, как в панели: 0–10%.
  document.addEventListener("izzi:markup", ev => {
    markup = clampMarkup(ev && ev.detail);
    repaintAll();
  });

  function inject(row) {
    if (seen.has(row)) return;
    if (row.querySelector(".izzi-pick")) return; // галочка уже есть (строку перерисовали)
    if (looksLikeContainer(row)) return;
    const data = readRow(row);
    if (!data) return;
    seen.add(row);

    const { box, cb } = makeLabel(data);
    cb.addEventListener("change", () => {
      box.classList.toggle("on", cb.checked);
      const type = cb.checked ? "pick" : "unpick";
      sendWithRetry({ type, item: data }, 0, box, cb.checked);
      if (cb.checked) enrich(data, box);
    });

    place(row, box, data);
    registry.set(String(data.id), { row, input: cb, label: box, data });
    repaint(registry.get(String(data.id)));
  }

  // ---------- поиск по цене (для чужих вёрсток) ----------
  // Ни один оператор не обязан отдавать строки таблицей или классом tour-card.
  // Зато цену в рублях видно всегда. Поэтому второй проход ищет саму цену,
  // поднимается от неё до карточки отеля и ставит галочку в карточку.

  const PRICE_TEXT_RE = /(\d[\d\s\u00a0]{4,})(?:[.,]\d{2})?\s*(?:₽|руб\.?|rub)/i;

  function cardName(el) {
    const direct = attrOf(el, ["data-hotel-name", "data-hotelname", "data-hotel", "data-name"]);
    if (looksLikeName(direct)) return norm(direct).slice(0, 120);
    for (const sel of ["h1", "h2", "h3", "h4", "h5", "[class*='hotel']", "[class*='name']", "[class*='title']", "a[href*='hotel']"]) {
      const found = el.querySelector(sel);
      if (!found) continue;
      const t = norm(found.textContent);
      if (looksLikeName(t) && t.length <= 120 && !PRICE_TEXT_RE.test(t)) return t;
    }
    return "";
  }

  function priceAnchoredRows() {
    const out = [];
    if (!document.body) return out;
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT, null);
    let node, checked = 0;
    while ((node = walker.nextNode()) && checked < 30000) {
      checked++;
      const t = node.nodeValue;
      if (!t || t.length > 40 || !PRICE_TEXT_RE.test(t)) continue;
      let el = node.parentElement;
      for (let i = 0; i < 8 && el && el !== document.body; i++, el = el.parentElement) {
        if (el.closest(".izzi-pick")) break;
        const len = (el.textContent || "").length;
        if (len > 1600) break; // это уже блок целиком, а не карточка
        if (len >= 20 && cardName(el)) { out.push(el); break; }
      }
    }
    return out;
  }

  function scan() {
    if (!document.body) return;
    const before = registry.size;
    // сначала строки таблицы и карточки — от общего к частному
    const rows = [];
    for (const sel of ROW_SELECTORS) {
      document.querySelectorAll(sel).forEach(el => rows.push(el));
    }
    rows.forEach(inject);
    // затем проход по цене — для вёрсток, где нет ни таблицы, ни знакомых классов
    priceAnchoredRows().forEach(inject);
    // Строки, дорисованные позже (бесконечная прокрутка, смена фильтра), уже могли быть
    // отмечены раньше — подтягиваем для них состояние из хранилища.
    if (registry.size > before) syncFromStore();
    repaintAll();
  }

  let timer = null;
  function scheduleScan() {
    if (timer) return;
    timer = setTimeout(() => {
      timer = null;
      scan();
    }, 200);
  }

  // ---------- синхронизация с панелью ----------

  function applyState(items) {
    const picked = new Set((items || []).map(i => String(i.id)));
    registry.forEach((entry, id) => {
      const on = picked.has(id);
      if (entry.input.checked !== on) entry.input.checked = on;
      entry.label.classList.toggle("on", on);
    });
  }

  function syncFromStore() {
    // Читаем хранилище напрямую: service worker в MV3 может спать, и тогда
    // галочки на странице расходились с подборкой в панели.
    try {
      chrome.storage.local.get(["izziPicks"], got => {
        if (chrome.runtime.lastError) return;
        applyState(Array.isArray(got.izziPicks) ? got.izziPicks : []);
      });
    } catch (e) { /* расширение ещё не готово */ }
  }

  syncFromStore();


  // ---------- питомец: живёт в панели, выходит гулять по странице ----------
  // Панель — его дом. Кнопка «Погулять» выпускает его на страницу оператора:
  // ходит по низу, радуется новым галочкам, двойной клик — садится или идёт дальше,
  // правый клик — возвращается в панель.
  const PET_STAGE = "1";
  const petFile = name => chrome.runtime.getURL("pets/dragon-" + PET_STAGE + "-" + name + ".png");
  const PET_LINES = {
    walk: ["Гуляю по странице, не мешаю", "Галочки ставятся у цен", "Отметь тур — порадуюсь"],
    happy: ["Есть тур! Молодец", "Красота, ещё один", "Так держать"],
    sit: ["Сел отдохнуть. Двойной клик — и пойду дальше", "Тут передохну"],
    go: ["Пошёл дальше", "Ну, я потопал"],
    back: ["Вернулся в панель — зовите ещё"],
    sleep: ["...zzz", "Вздремнул на секунду"],
    think: ["Думаю, какой отель лучше", "Прикидываю, что выгоднее"],
    surprise: ["Ох, сколько туров!", "Ничего себе выбор"],
  };
  let petFriend = null;

  function petLine(kind) {
    const arr = PET_LINES[kind] || [""];
    return arr[Math.floor(Math.random() * arr.length)];
  }

  function petBuild() {
    const box = document.createElement("div");
    box.id = "izzi-pet-friend";
    box.style.cssText = [
      "position:fixed", "left:40px", "bottom:8px", "width:92px", "height:92px",
      "width:132px", "height:92px", "z-index:2147483000", "pointer-events:auto", "user-select:none",
      "cursor:grab", "display:block", "line-height:0",
    ].join(";");
    const bubble = document.createElement("div");
    bubble.id = "izzi-pet-bubble";
    bubble.style.cssText = [
      "position:absolute", "bottom:96px", "left:50%", "transform:translateX(-50%)",
      "max-width:190px", "width:max-content", "background:#fff", "color:#16202a",
      "font:12px/1.35 -apple-system,Segoe UI,Roboto,sans-serif", "padding:6px 9px",
      "border-radius:10px", "box-shadow:0 4px 14px rgba(18,63,72,.22)",
      "opacity:0", "transition:opacity .2s", "pointer-events:none", "white-space:normal",
    ].join(";");
    const img = document.createElement("img");
    img.src = petFile("w1");
    img.alt = "";
    img.draggable = false;
    img.style.cssText = "height:92px;width:auto;max-width:132px;object-fit:contain;display:block;margin:0 auto;filter:drop-shadow(0 3px 4px rgba(18,63,72,.25));transform-origin:50% 90%";
    box.appendChild(bubble);
    box.appendChild(img);
    document.documentElement.appendChild(box);
    return { box, bubble, img };
  }

  function petOut() {
    if (petFriend) return false;                 // уже гуляет — второй не нужен
    const { box, bubble, img } = petBuild();
    const st = {
      x: 40, dir: 1, moving: true, frame: 1, emotion: null, until: 0,
      box, bubble, img, sayTimer: null, emotionTimer: null, tick: null,
    };
    petFriend = st;
    // панель по этому флагу убирает питомца у себя: он уходит, а не раздваивается
    chrome.storage.local.set({ izziPetAway: true });

    const W = () => 132;                 // ширина коробки: кадры шага шире сидящих
    const say = (text, ms) => {
      bubble.textContent = text;
      bubble.style.opacity = "1";
      clearTimeout(st.sayTimer);
      st.sayTimer = setTimeout(() => { bubble.style.opacity = "0"; }, ms || 2600);
    };
    const setFrame = name => { img.src = petFile(name); };

    const playEmotion = (kind, ms) => {
      st.emotion = kind;
      st.until = Date.now() + ms;
      setFrame(kind);
      if (kind !== "happy") say(petLine(kind), ms - 300);
      setTimeout(() => {
        if (!petFriend || petFriend !== st) return;
        st.emotion = null;
        setFrame(st.moving ? "w" + st.frame : "sit");
      }, ms);
    };

    const step = () => {
      if (!petFriend || petFriend !== st) return;
      const max = window.innerWidth - W() - 8;
      if (st.moving && !st.emotion) {
        st.x += st.dir * 1.6;
        if (st.x <= 4) { st.x = 4; st.dir = 1; }
        if (st.x >= max) { st.x = max; st.dir = -1; }
        st.frame = (st.frame % 4) + 1;
        setFrame("w" + st.frame);
        box.style.transform = st.dir < 0 ? "scaleX(-1)" : "none";
      }
      box.style.left = Math.round(st.x) + "px";
    };
    st.tick = setInterval(step, 130);
    st.emotionTimer = setInterval(() => {
      if (!petFriend || petFriend !== st || !st.moving || st.emotion) return;
      const pool = ["think", "sleep", "surprise", "happy"];
      const kind = pool[Math.floor(Math.random() * pool.length)];
      playEmotion(kind, kind === "sleep" ? 2600 : 1800);
    }, 9000);

    // двойной клик — стоп, второй двойной — пошёл дальше
    box.addEventListener("dblclick", ev => {
      ev.preventDefault();
      ev.stopPropagation();
      st.moving = !st.moving;
      st.emotion = null;
      if (st.moving) { setFrame("w1"); say(petLine("go"), 2200); }
      else { setFrame("sit"); say(petLine("sit"), 3200); }
    });
    // правый клик — вернуться в панель
    box.addEventListener("contextmenu", ev => {
      ev.preventDefault();
      say(petLine("back"), 1200);
      clearInterval(st.tick);
      clearInterval(st.emotionTimer);
      setTimeout(() => {
        if (petFriend === st) {
          box.remove();
          petFriend = null;
          chrome.storage.local.set({ izziPetAway: false });
        }
      }, 700);
    });
    box.title = "Двойной клик — сяду или пойду дальше. Правый клик — вернусь в панель";

    setFrame("w1");
    say(petLine("walk"), 2800);
    // галочку поставили — радуется
    document.addEventListener("izzi:markup", () => { if (petFriend === st) playEmotion("happy", 1500); });
    return true;
  }

  function petBack() {
    if (!petFriend) return false;
    const st = petFriend;
    clearInterval(st.tick);
    clearInterval(st.emotionTimer);
    st.box.remove();
    petFriend = null;
    chrome.storage.local.set({ izziPetAway: false });
    return true;
  }

  chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
    if (msg && msg.type === "izzi-sync-state") syncFromStore();
    // Панель выпускает питомца погулять или зовёт обратно
    if (msg && msg.type === "izzi:pet-out") { sendResponse({ ok: petOut() }); return true; }
    if (msg && msg.type === "izzi:pet-back") { sendResponse({ ok: petBack() }); return true; }
    if (msg && msg.type === "izzi:pet-where") { sendResponse({ here: !!petFriend }); return true; }
    // Образец строки для разбора чужой вёрстки: менеджер нажимает кнопку на странице
    // оператора, панель получает кусок HTML и присылает его в чат. Так видно, за что цепляться.
    if (msg && msg.type === "izzi:sample") {
      const rows = [];
      for (const sel of ROW_SELECTORS) {
        for (const el of document.querySelectorAll(sel)) {
          if (rows.length >= 2) break;
          const html = (el.outerHTML || "").replace(/\s+/g, " ").trim();
          if (html.length < 120) continue;
          if (!/\d/.test(html)) continue;
          rows.push(html.slice(0, 1400));
        }
        if (rows.length >= 2) break;
      }
      sendResponse({ url: location.href, rows, found: registry.size });
      return true;
    }
  });

  // Подборку правит и панель, и сама страница. Слушаем хранилище, а не сообщения:
  // в MV3 сообщение «синхронизируйся» может не дойти до спящей вкладки.
  try {
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area === "local" && changes.izziPicks) syncFromStore();
    });
  } catch (e) { /* хранилище недоступно — синхронизация придёт сообщением */ }

  // ---------- запуск ----------

  // Доступ важнее удобства: пока панель не подтвердила ключ уровня менеджера,
  // страница не читается вообще — ни галочки, ни строки, ни наценка.
  const izziStart = () => {
    scan();
    const mo = new MutationObserver(scheduleScan);
    mo.observe(document.documentElement, { childList: true, subtree: true });
    // страховка для страниц, которые дорисовывают результаты без мутаций и для бесконечной прокрутки
    setInterval(scheduleScan, 1500);
  };

  const applyAccess = a => {
    if (!a || !a.collect) return false;
    if (!a.markup) markup = 0;          // наценку показывает только менеджер и выше
    return true;
  };

  try {
    chrome.storage.local.get(["izziAccess"], got => {
      if (!applyAccess(got && got.izziAccess)) return;
      izziStart();
    });
    // ключ отозвали или человек вписал другой — страницу перечитываем заново,
    // иначе галочки и перекрашенные цены останутся висеть без права
    chrome.storage.onChanged.addListener((changes, area) => {
      if (area !== "local" || !changes.izziAccess) return;
      const a = changes.izziAccess.newValue;
      if (!a || !a.collect) { location.reload(); return; }
      if (!a.markup) markup = 0;
    });
  } catch (e) { /* хранилище недоступно — расширение молчит */ }

  // для проверки из теста: сколько строк распознано и что именно прочитано
  window.__izziRows = () => Array.from(registry.values()).map(v => v.data);
})();
