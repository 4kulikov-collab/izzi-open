/* IzzI 1.5.0 — общее хранилище и права.
   Работает и в расширении (chrome.storage), и просто в браузере (localStorage),
   чтобы макеты можно было открыть без установки. */
(function () {
  const K = {
    access: "izziAccess", picks: "izziPicks", colls: "izziCollections",
    settings: "izziSettings", profile: "izziProfile", eye: "izziEye", seed: "izziSeed15",
  };

  const hasChrome = typeof chrome !== "undefined" && chrome.storage && chrome.storage.local;

  function lsGet(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch (e) { return null; } }
  function lsSet(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }

  async function get(k) {
    if (hasChrome) return await new Promise(r => chrome.storage.local.get([k], g => r(g[k])));
    return lsGet(k);
  }
  async function set(k, v) {
    if (hasChrome) return await new Promise(r => chrome.storage.local.set({ [k]: v }, r));
    lsSet(k, v);
  }

  // ---- демо-данные: настоящие отели и цены из базы платформы (23.11.2026) ----
  const HOTELS = [
    { id: 401, tv: 262, name: "Менеджер TravelHub63", stars: 5, country: "Египет", region: "Абу-Сома", price: 109774, nights: 7,
      descr: "Спокойный курорт на первой линии: широкий пляж, риф у берега, аквапарк рядом с семейным корпусом." },
    { id: 1344, tv: 56104, name: "Менеджер TravelHub63", stars: 5, country: "Египет", region: "Шарм-эль-Шейх", price: 85167, nights: 7,
      descr: "Зелёная территория, несколько бассейнов, свой пляж, питание «всё включено»." },
    { id: 2306, tv: 516, name: "Менеджер TravelHub63", stars: 4, country: "Египет", region: "Шарм-эль-Шейх", price: 87030, nights: 7,
      descr: "Отель с аквапарком: горки для взрослых и детей, семейные номера, анимация весь день." },
    { id: 8845, tv: 100042, name: "Менеджер TravelHub63", stars: 4, country: "Турция", region: "Сиде", price: 131957, nights: 7,
      descr: "Семейный клуб под Сиде: зелёная территория, бассейны с горками, до пляжа — своя дорожка." },
    { id: 11608, tv: 148205, name: "Менеджер TravelHub63", stars: 4, country: "Турция", region: "Белек", price: 142991, nights: 7,
      descr: "Курорт в Белеке: сосновый парк, пляж, несколько ресторанов, детский клуб." },
    { id: 22390, tv: 15733, name: "Менеджер TravelHub63", stars: 3, country: "Таиланд", region: "Паттайя", price: 108703, nights: 9,
      descr: "Практичный отель у моря: бассейн на крыше, завтраки, до центра Паттайи — десять минут." },
    { id: 27391, tv: 99775, name: "Менеджер TravelHub63", stars: 3, country: "Таиланд", region: "Бангкок", price: 93295, nights: 8,
      descr: "Городской отель в Бангкоке: удобно для экскурсий, метро рядом, тихие номера." },
    { id: 7774, tv: 54601, name: "Менеджер TravelHub63", stars: 4, country: "ОАЭ", region: "Шарджа", price: 86621, nights: 6,
      descr: "Отель в Шардже рядом с набережной: бассейн, фитнес, до Дубая — полчаса." },
    { id: 6823, tv: 15752, name: "Менеджер TravelHub63", stars: 3, country: "ОАЭ", region: "Шарджа", price: 89084, nights: 6,
      descr: "Простой городской отель для короткой поездки: чисто, тихо, завтрак включён." },
    { id: 28693, tv: 138834, name: "Менеджер TravelHub63", stars: 4, country: "Мальдивы", region: "Мале", price: 194421, nights: 6,
      descr: "Гостевой дом на Мальдивах: свой участок пляжа, снорклинг, завтраки на террасе." },
  ];

  const DEFAULT_SETTINGS = {
    priceDays: 3,          // через сколько дней прячем цену в подборке
    collDays: 5,           // через сколько дней прячем саму подборку
    ctaLabel: "Хочу туда", // надпись на кнопке — сменное поле
    office: "Самара, Московское шоссе 41",
    manager: "Менеджер TravelHub63",
  };

  const DEFAULT_PROFILE = {
    name: "Менеджер TravelHub63", office: "Самара, Московское шоссе 41",
    role: "старший менеджер", phone: "+78462541656", email: "hello@travelhub63.ru",
    photo: "https://static.tourvisor.ru/hotel_pics/main400/1971.jpg",
    intro: "Подбираю туры в TravelHub63: Египет, Турция, ОАЭ, Таиланд, Мальдивы. Подбираю под бюджет и под то, как вы любите отдыхать — тихо у моря или с детьми.",
  };

  function iso(daysAgo) {
    const d = new Date(Date.now() - daysAgo * 86400e3);
    return d.toISOString().slice(0, 10);
  }

  const DEFAULT_COLLS = [
    { id: "c1", title: "Египет, декабрь — семье с детьми", client: "Ирина, 2 взрослых + ребёнок 6 лет",
      manager: "Менеджер TravelHub63", office: "Самара, Московское шоссе 41",
      created: iso(1), days: 5, hidden: false, theme: "light", cta: "Хочу туда",
      views: 34, clicks: 11, leads: 2, hotels: [401, 2306, 1344] },
    { id: "c2", title: "Турция, Белек — пара, конец декабря", client: "Алексей и Марина",
      manager: "Менеджер TravelHub63", office: "Самара, Московское шоссе 41",
      created: iso(4), days: 5, hidden: false, theme: "dark", cta: "Забронировать",
      views: 61, clicks: 18, leads: 5, hotels: [11608, 8845] },
    { id: "c3", title: "Таиланд на две недели, январь", client: "Сергей, один",
      manager: "Менеджер TravelHub63", office: "Самара, Московское шоссе 41",
      created: iso(9), days: 5, hidden: true, theme: "minimal", cta: "Хочу туда",
      views: 12, clicks: 3, leads: 0, hotels: [22390, 27391] },
  ];

  async function seed() {
    if (await get(K.seed)) return;
    await set(K.colls, DEFAULT_COLLS);
    await set(K.settings, DEFAULT_SETTINGS);
    await set(K.profile, DEFAULT_PROFILE);
    await set(K.picks, [401, 1344, 7774]);
    await set(K.seed, 1);
    if (!(await get(K.access))) {
      // по умолчанию — уровень менеджера, чтобы макет можно было смотреть;
      // в расширении это значение перезаписывает сервер после проверки ключа
      await set(K.access, { collect: true, markup: true, pet: true, person: "Менеджер TravelHub63", role: "senior_manager" });
    }
  }

  const RANK = { owner: 5, director: 4, senior_manager: 4, manager: 3, assistant: 2, student: 2, client: 1, none: 0 };

  const IZZI = {
    K, HOTELS,
    money: n => new Intl.NumberFormat("ru-RU").format(Math.round(n)) + " ₽",
    date: s => new Date(s).toLocaleDateString("ru-RU", { day: "2-digit", month: "long" }),
    daysLeft(created, days) {
      const passed = Math.floor((Date.now() - new Date(created).getTime()) / 86400e3);
      return Math.max(0, days - passed);
    },
    expiring(created, days) { return this.daysLeft(created, days) <= 0; },
    // размеров у CDN два: main400 есть у всех, main800 почти ни у кого — 404,
    // поэтому берём только main400 (проверено на 10 отелях 23.11.2026)
    photo(h) {
      return `https://static.tourvisor.ru/hotel_pics/main400/${h.tv}.jpg`;
    },
    hotel(id) { return this.HOTELS.find(h => h.id === id) || null; },
    async init() { await seed(); },
    async state() {
      const [picks, colls, settings, profile, access] = await Promise.all(
        [K.picks, K.colls, K.settings, K.profile, K.access].map(get));
      return { picks: picks || [], colls: colls || [], settings: { ...DEFAULT_SETTINGS, ...(settings || {}) },
               profile: { ...DEFAULT_PROFILE, ...(profile || {}) }, access: access || { collect: false, role: "none" } };
    },
    async save(patch) { for (const k of Object.keys(patch)) await set(K[k], patch[k]); },
    isManager(access) { return ((access && access.role) in RANK) && RANK[access.role] >= 3; },
    // глазок: одно состояние на весь сайт
    async eye() { const v = await get(K.eye); return v === true; },
    async setEye(on) { await set(K.eye, !!on); document.body.classList.toggle("eye-on", !!on); },
    async applyEye() { document.body.classList.toggle("eye-on", await this.eye()); },
    // текст «от менеджера» из запроса туриста — заготовка генератора
    introFromRequest(q, profile) {
      const t = (q || "").toLowerCase();
      const bits = [];
      if (/дет|реб|школ/.test(t)) bits.push("подберу отели, где детям есть чем заняться: аквапарк, мини-клуб, пологий вход в море");
      if (/тих|спокой|без тусов/.test(t)) bits.push("найду спокойные отели без дискотек под окнами");
      if (/риф|сноркл|дайв|море/.test(t)) bits.push("покажу варианты с рифом и хорошим входом в воду");
      if (/бюджет|дешев|эконом/.test(t)) bits.push("уложу бюджет без сюрпризов и доплат на месте");
      if (!bits.length) bits.push("подберу варианты под ваш бюджет и даты");
      return `Меня зовут ${(profile && profile.name || "").split(" ")[0]}, я менеджер TravelHub63. ` +
             `Прочитал ваш запрос — ${bits.slice(0, 2).join(", ")}. Отвечу на вопросы и останусь на связи до возвращения домой.`;
    },
  };

  // если фото отеля на CDN не нашлось — подставляем тихую заглушку, а не битую иконку
  const NO_PHOTO = "data:image/svg+xml;utf8," + encodeURIComponent(
    `<svg xmlns="http://www.w3.org/2000/svg" width="400" height="300"><rect width="400" height="300" fill="#e8eef2"/>` +
    `<text x="200" y="150" text-anchor="middle" font-family="Arial,Helvetica,sans-serif" font-size="16" fill="#8aa0ab">фото отеля</text></svg>`);
  if (typeof document !== "undefined") {
    document.addEventListener("error", e => {
      const t = e.target;
      if (t && t.tagName === "IMG" && t.src && t.src.indexOf("static.tourvisor.ru/hotel_pics/") > -1) {
        t.src = NO_PHOTO;
      }
    }, true);
  }

  window.IZZI = IZZI;
})();
