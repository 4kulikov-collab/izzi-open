/* IzzI 1.5.0 — страница «Подборки»: настройки сроков, фильтры, ссылки на подборки,
   создание новой подборки из корзины с её очисткой. Работает от file:// и с http-сервера. */
(function () {
  "use strict";

  const LINK_BASE = "https://izzitravel.ru/p/";
  const $ = id => document.getElementById(id);

  let S = null;          // состояние из IZZI.state()
  let ready = false;

  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  const todayIso = () => new Date().toISOString().slice(0, 10);

  const statWord = (n, one, few, many) => plural(n, [one, few, many]);

  function plural(n, forms) {
    const a = Math.abs(n) % 100, b = a % 10;
    if (a > 10 && a < 20) return forms[2];
    if (b > 1 && b < 5) return forms[1];
    if (b === 1) return forms[0];
    return forms[2];
  }

  function collDays(c) {
    const d = Number(c.days);
    return d > 0 ? d : (Number(S.settings.collDays) || 5);
  }

  function daysLeft(c) {
    return IZZI.daysLeft(c.created, collDays(c));
  }

  function priceDaysLeft(c) {
    return IZZI.daysLeft(c.created, Number(S.settings.priceDays) || 3);
  }

  function collHotels(c) {
    return (c.hotels || []).map(id => IZZI.hotel(id)).filter(Boolean);
  }

  function collCountries(c) {
    return [...new Set(collHotels(c).map(h => h.country))];
  }

  function isExpired(c) { return daysLeft(c) <= 0; }

  function statusOf(c) {
    if (c.hidden) return "hidden";
    if (isExpired(c)) return "expired";
    return "active";
  }

  function linkOf(c) { return LINK_BASE + encodeURIComponent(c.id); }

  /* ---------- фильтры ---------- */

  function fillFilters() {
    const countries = [...new Set(IZZI.HOTELS.map(h => h.country))].sort((a, b) => a.localeCompare(b, "ru"));
    $("fCountry").innerHTML = `<option value="">Все страны</option>` +
      countries.map(c => `<option value="${esc(c)}">${esc(c)}</option>`).join("");

    const managers = [...new Set(S.colls.map(c => c.manager).filter(Boolean))]
      .sort((a, b) => a.localeCompare(b, "ru"));
    const prev = $("fManager").value;
    $("fManager").innerHTML = `<option value="">Все менеджеры</option>` +
      managers.map(m => `<option value="${esc(m)}">${esc(m)}</option>`).join("");
    if (managers.includes(prev)) $("fManager").value = prev;
  }

  // Период считаем по календарным дням менеджера, а не по «последним 24 часам»:
  // «сегодня» — это сегодняшняя дата. Раньше фильтра по датам в реестре не было вовсе,
  // а окно периода не влезало в строку фильтров (замечание владельца 24.11.2026).
  function dayKey(value) {
    const d = value instanceof Date ? value : new Date(String(value || "").slice(0, 10) + "T00:00:00");
    if (isNaN(d.getTime())) return "";
    const p = n => String(n).padStart(2, "0");
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }

  function periodRange(period, from, to) {
    const now = new Date();
    const today = dayKey(now);
    const back = n => { const d = new Date(now); d.setDate(d.getDate() - n); return dayKey(d); };
    if (period === "today") return [today, today];
    if (period === "yesterday") return [back(1), back(1)];
    if (period === "week") return [back(6), today];
    if (period === "month") return [back(29), today];
    if (period === "year") { const d = new Date(now); d.setFullYear(d.getFullYear() - 1); return [dayKey(d), today]; }
    if (period === "custom") return [from || "", to || ""];
    return ["", ""];
  }

  // Поля дат показываем только для «своего периода»: иначе они занимают место в строке
  // и на узком экране выталкивают фильтр «за год» за край карточки.
  function syncPeriodFields() {
    const custom = $("fPeriod").value === "custom";
    $("fromWrap").hidden = !custom;
    $("toWrap").hidden = !custom;
  }

  function filtered() {
    const q = $("q").value.trim().toLowerCase();
    const country = $("fCountry").value;
    const manager = $("fManager").value;
    const status = $("fStatus").value;
    const sort = $("fSort").value;
    const [from, to] = periodRange($("fPeriod").value, $("fFrom").value, $("fTo").value);

    let rows = S.colls.filter(c => {
      if (q && !((c.title || "") + " " + (c.client || "")).toLowerCase().includes(q)) return false;
      if (country && !collCountries(c).includes(country)) return false;
      if (manager && c.manager !== manager) return false;
      const day = dayKey(c.created);
      if (from && day && day < from) return false;
      if (to && day && day > to) return false;
      if (status === "active" && (c.hidden || isExpired(c))) return false;
      if (status === "hidden" && !c.hidden) return false;
      if (status === "expired" && !isExpired(c)) return false;
      return true;
    });

    if (sort === "views") rows.sort((a, b) => (b.views || 0) - (a.views || 0));
    else if (sort === "leads") rows.sort((a, b) => (b.leads || 0) - (a.leads || 0));
    else rows.sort((a, b) => String(b.created).localeCompare(String(a.created)));
    return rows;
  }

  /* ---------- отрисовка ---------- */

  function statusPill(c) {
    const st = statusOf(c);
    if (st === "hidden") return `<span class="pill off">скрыта</span>`;
    if (st === "expired") return `<span class="pill off">истекла</span>`;
    return `<span class="pill on">активна</span>`;
  }

  function extraPills(c) {
    let out = "";
    if (c.hidden && isExpired(c)) out += `<span class="pill off">срок истёк</span>`;
    const pl = priceDaysLeft(c);
    out += pl > 0
      ? `<span class="pill">цена видна ${pl} ${plural(pl, ["день", "дня", "дней"])}</span>`
      : `<span class="pill off">цена скрыта</span>`;
    return out;
  }

  function thumbsHtml(c) {
    const hs = collHotels(c);
    const shown = hs.slice(0, 3);
    const rest = hs.length - shown.length;
    if (!shown.length) return `<div class="empty">В подборке нет отелей</div>`;
    return `<div class="grid g3 thumbs">` + shown.map((h, i) =>
      `<div class="thumb" title="${esc(h.name)}">
         <img src="${IZZI.photo(h, 0)}" alt="${esc(h.name)}"
              onerror="this.style.display='none';this.closest('.thumb').classList.add('noimg')">
         <span class="ph">фото отеля</span>
         ${rest > 0 && i === shown.length - 1 ? `<div class="more">+${rest} ${plural(rest, ["ещё отель", "ещё отеля", "ещё отелей"])}</div>` : ""}
       </div>`).join("") + `</div>`;
  }

  function cardHtml(c) {
    const hs = collHotels(c);
    const left = daysLeft(c);
    const expiry = left > 0
      ? `истекает через ${left} ${plural(left, ["день", "дня", "дней"])}`
      : `срок истёк`;
    return `
    <article class="card coll" data-id="${esc(c.id)}">
      <div class="coll-head">
        <div style="min-width:240px;flex:1">
          <h3>${esc(c.title || "Без названия")}</h3>
          <div class="sub">${esc(c.client || "Клиент не указан")}</div>
          <div class="sub" style="margin-top:3px">
            ${esc(c.manager || "Менеджер не указан")} · ${esc(c.office || S.settings.office)} ·
            ${esc(IZZI.date(c.created))} · ${expiry}
          </div>
        </div>
        <div class="row" style="gap:6px;justify-content:flex-end">
          ${statusPill(c)}${extraPills(c)}
        </div>
      </div>
      ${thumbsHtml(c)}
      <div class="stats">
        <div class="stat"><b class="mono">${hs.length}</b><span>${plural(hs.length, ["отель", "отеля", "отелей"])}</span></div>
        <div class="stat"><b class="mono">${c.views || 0}</b><span>${statWord(c.views || 0, "просмотр", "просмотра", "просмотров")}</span></div>
        <div class="stat"><b class="mono">${c.clicks || 0}</b><span>${statWord(c.clicks || 0, "клик", "клика", "кликов")}</span></div>
        <div class="stat"><b class="mono">${c.leads || 0}</b><span>${statWord(c.leads || 0, "заявка", "заявки", "заявок")}</span></div>
      </div>
      <div class="linkrow">
        <input class="input mono" readonly value="${esc(linkOf(c))}" aria-label="Ссылка на подборку">
        <button class="btn sm" type="button" data-act="copy">Копировать</button>
        <a class="btn sm" href="${esc(linkOf(c))}" target="_blank" rel="noopener">Перейти</a>
      </div>
      <div class="row coll-foot">
        <label class="switch">
          <input type="checkbox" data-act="hide" ${c.hidden ? "" : "checked"}>
          <span>Показывать клиенту</span>
        </label>
        <a class="btn sm" href="collection.html?id=${encodeURIComponent(c.id)}">Открыть</a>
        <button class="btn sm ghost" type="button" data-act="del">Удалить</button>
        <span class="sub" style="margin-left:auto">Кнопка: «${esc(c.cta || S.settings.ctaLabel)}»</span>
      </div>
    </article>`;
  }

  function renderSummary(rows) {
    const sum = (k) => rows.reduce((n, c) => n + (Number(c[k]) || 0), 0);
    $("summary").innerHTML = `
      <div class="stat"><b class="mono">${rows.length}</b><span>${plural(rows.length, ["подборка", "подборки", "подборок"])}</span></div>
      <div class="stat"><b class="mono">${sum("views")}</b><span>${statWord(sum("views"), "просмотр", "просмотра", "просмотров")}</span></div>
      <div class="stat"><b class="mono">${sum("clicks")}</b><span>${statWord(sum("clicks"), "клик", "клика", "кликов")}</span></div>
      <div class="stat"><b class="mono">${sum("leads")}</b><span>${statWord(sum("leads"), "заявка", "заявки", "заявок")}</span></div>`;
    $("countLabel").textContent = `Показано ${rows.length} из ${S.colls.length}`;
  }

  function renderList() {
    const rows = filtered();
    renderSummary(rows);
    const filteredOn = $("q").value.trim() || $("fCountry").value || $("fManager").value ||
      $("fStatus").value !== "all";
    $("list").innerHTML = rows.length
      ? rows.map(cardHtml).join("")
      : `<div class="card"><div class="empty">
           ${filteredOn
             ? "По этим фильтрам подборок нет. Измените поиск, страну, менеджера или статус."
             : "Подборок пока нет. Соберите отели в корзине и нажмите «Сформировать подборку из корзины»."}
         </div></div>`;
  }

  function renderPicks() {
    const picks = S.picks.map(id => IZZI.hotel(id)).filter(Boolean);
    const btn = $("createBtn");
    $("picksInfo").textContent = `В корзине: ${picks.length} ${plural(picks.length, ["отель", "отеля", "отелей"])}`;
    $("picksPreview").innerHTML = picks.length
      ? picks.map(h => `<span class="pill pick-chip">${esc(h.name)} · ${esc(h.country)}</span>`).join("")
      : `<span class="sub">Корзина пуста.</span>`;
    btn.disabled = !picks.length;
    btn.title = picks.length ? "" : "Корзина пуста — добавьте отели в разделе «Корзина»";
    $("createHint").textContent = picks.length
      ? `В новую подборку войдут ${picks.length} ${plural(picks.length, ["отель", "отеля", "отелей"])}; после создания корзина очистится.`
      : "Корзина пуста: добавьте отели на странице «Корзина», и кнопка станет активной.";
  }

  function render() {
    renderPicks();
    renderList();
  }

  /* ---------- действия ---------- */

  async function copyText(text, btn, input) {
    let ok = false;
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(text);
        ok = true;
      }
    } catch (e) { ok = false; }
    if (!ok) {
      const ta = document.createElement("textarea");
      ta.value = text;
      ta.setAttribute("readonly", "");
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
      ta.remove();
    }
    if (!ok && input && input.select) {
      input.focus();
      input.select();
    }
    if (btn) {
      const old = btn.textContent;
      btn.textContent = ok ? "Скопировано" : "Текст выделен — Ctrl+C";
      setTimeout(() => { btn.textContent = old; }, 1800);
    }
  }

  async function saveSettings() {
    const clamp = (v, def) => {
      const n = parseInt(v, 10);
      return Number.isFinite(n) ? Math.min(365, Math.max(1, n)) : def;
    };
    const priceDays = clamp($("priceDays").value, Number(S.settings.priceDays) || 3);
    const collDaysV = clamp($("collDays").value, Number(S.settings.collDays) || 5);
    const label = $("ctaLabel").value.trim() || "Хочу туда";

    S.settings = { ...S.settings, priceDays, collDays: collDaysV, ctaLabel: label };
    S.colls.forEach(c => { c.cta = label; });
    await IZZI.save({ settings: S.settings, colls: S.colls });

    $("priceDays").value = priceDays;
    $("collDays").value = collDaysV;
    $("ctaLabel").value = label;
    $("settingsMsg").textContent =
      `Сохранено: цена скрывается через ${priceDays} ${plural(priceDays, ["день", "дня", "дней"])}, ` +
      `подборка — через ${collDaysV} ${plural(collDaysV, ["день", "дня", "дней"])}, кнопка «${label}».`;
    renderList();
  }

  async function createFromPicks() {
    const picks = S.picks.map(id => IZZI.hotel(id)).filter(Boolean);
    if (!picks.length || !ready) return;

    const title = $("newTitle").value.trim() || `Подборка от ${IZZI.date(todayIso())}`;
    const client = $("newClient").value.trim() || "Клиент не указан";
    const id = "c" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5);

    const coll = {
      id, title, client,
      manager: S.settings.manager,
      office: S.settings.office,
      created: todayIso(),
      days: Number(S.settings.collDays) || 5,
      hidden: false,
      theme: "light",
      cta: S.settings.ctaLabel || "Хочу туда",
      views: 0, clicks: 0, leads: 0,
      hotels: picks.map(h => h.id),
    };

    S.colls = [coll, ...S.colls];
    S.picks = [];
    await IZZI.save({ colls: S.colls, picks: [] });

    $("newTitle").value = "";
    $("newClient").value = "";
    fillFilters();
    render();

    const link = linkOf(coll);
    $("createResult").innerHTML = `
      <div class="created-link">
        Подборка «${esc(title)}» создана, корзина очищена.
        <div class="linkrow">
          <input class="input mono" readonly value="${esc(link)}" aria-label="Ссылка на новую подборку">
          <button class="btn sm" type="button" data-act="copy-new">Копировать</button>
          <a class="btn sm" href="${esc(linkOf(coll))}" target="_blank" rel="noopener">Перейти</a>
          <a class="btn sm" href="collection.html?id=${encodeURIComponent(coll.id)}">Открыть</a>
        </div>
      </div>`;
  }

  async function toggleHidden(id, hidden) {
    const c = S.colls.find(x => x.id === id);
    if (!c) return;
    c.hidden = !!hidden;
    await IZZI.save({ colls: S.colls });
    renderList();
  }

  async function removeColl(id) {
    const c = S.colls.find(x => x.id === id);
    if (!c) return;
    if (!window.confirm(`Удалить подборку «${c.title || "Без названия"}»? Ссылка перестанет открываться.`)) return;
    S.colls = S.colls.filter(x => x.id !== id);
    await IZZI.save({ colls: S.colls });
    syncPeriodFields();
    fillFilters();
    renderList();
  }

  function wire() {
    $("saveSettings").addEventListener("click", saveSettings);
    $("createBtn").addEventListener("click", createFromPicks);
    ["q", "fCountry", "fManager", "fStatus", "fSort", "fFrom", "fTo"].forEach(id =>
      $(id).addEventListener("input", renderList));
    $("fPeriod").addEventListener("change", () => {
      syncPeriodFields();
      if ($("fPeriod").value === "custom") {
        // Пустой «свой период» показывал бы всё — подставляем месяц, чтобы цифры были честные.
        if (!$("fFrom").value) { const d = new Date(); d.setDate(d.getDate() - 29); $("fFrom").value = dayKey(d); }
        if (!$("fTo").value) $("fTo").value = dayKey(new Date());
      }
      renderList();
    });
    $("resetFilters").addEventListener("click", () => {
      $("q").value = "";
      $("fCountry").value = "";
      $("fManager").value = "";
      $("fStatus").value = "all";
      $("fSort").value = "new";
      $("fPeriod").value = "all";
      $("fFrom").value = "";
      $("fTo").value = "";
      syncPeriodFields();
      renderList();
    });

    $("list").addEventListener("click", e => {
      const btn = e.target.closest("[data-act]");
      if (!btn) return;
      const act = btn.dataset.act;
      if (act === "copy") {
        const input = btn.parentElement.querySelector("input");
        copyText(input.value, btn, input);
        return;
      }
      const art = btn.closest(".coll");
      if (!art) return;
      const id = art.dataset.id;
      if (act === "del") removeColl(id);
    });

    $("list").addEventListener("change", e => {
      const box = e.target.closest('input[data-act="hide"]');
      if (!box) return;
      const art = box.closest(".coll");
      if (art) toggleHidden(art.dataset.id, !box.checked);
    });

    $("createResult").addEventListener("click", e => {
      const btn = e.target.closest('[data-act="copy-new"]');
      if (!btn) return;
      const input = btn.parentElement.querySelector("input");
      copyText(input.value, btn, input);
    });
  }

  (async function start() {
    try {
      await IZZI.init();
      S = await IZZI.state();
      await IZZI.nav("lists", S);

      $("priceDays").value = S.settings.priceDays;
      $("collDays").value = S.settings.collDays;
      $("ctaLabel").value = S.settings.ctaLabel;

      fillFilters();
      ready = true;
      render();
      wire();
    } catch (err) {
      const box = $("list");
      if (box) box.innerHTML = `<div class="card"><div class="empty">Не удалось загрузить подборки: ${esc(err && err.message || err)}</div></div>`;
      throw err;
    }
  })();
})();
