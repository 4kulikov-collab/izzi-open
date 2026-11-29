/* IzzI 1.5.0 — страница «Сама подборка».
   Это тот экран, который менеджер отправляет туристу: фото, описание, цена и кнопка,
   плюс внутренняя панель менеджера (глазок): докидывание вариантов из корзины,
   видимость подборки, выбор дизайна и счётчики. */
(async function () {
  const IZZI = window.IZZI;
  if (!IZZI) return;

  await IZZI.init();
  const state = await IZZI.state();
  await IZZI.nav("lists", state);

  const page = document.getElementById("page");
  const toastEl = document.getElementById("toast");
  const manager = IZZI.isManager(state.access);

  const THEMES = [["light", "Светлый"], ["dark", "Тёмный"], ["minimal", "Минимал"]];

  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g,
    ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]));

  const plural = (n, f) => {
    const a = Math.abs(n) % 100, b = a % 10;
    if (a > 10 && a < 20) return f[2];
    if (b > 1 && b < 5) return f[1];
    if (b === 1) return f[0];
    return f[2];
  };
  const nights = n => `${n} ${plural(n, ["ночь", "ночи", "ночей"])}`;
  const starLine = n => "★★★★★".slice(0, Math.max(0, Math.min(5, Number(n) || 0)));

  // ---- какая подборка открыта: id из строки адреса, иначе первая ----
  const wanted = new URLSearchParams(location.search).get("id");
  let coll = (wanted && state.colls.find(c => String(c.id) === String(wanted))) || state.colls[0] || null;
  if (coll && !Array.isArray(coll.hotels)) coll.hotels = [];

  let toastTimer = null;
  function toast(msg) {
    if (!toastEl) return;
    toastEl.textContent = msg;
    toastEl.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { toastEl.hidden = true; }, 2400);
  }

  function theme() {
    const t = coll && coll.theme;
    return THEMES.some(([id]) => id === t) ? t : "light";
  }

  // ---- карточка отеля: фото, звёзды, страна/регион, описание, ночи и цена ----
  function hotelCard(h, i) {
    const ctaText = coll.cta || state.settings.ctaLabel || "Хочу туда";
    const photo = IZZI.photo(h, i % 2);
    return `<article class="hcard" data-hotel="${h.id}">
      <div class="hphoto">
        <img src="${esc(photo)}" alt="${esc(h.name)}" loading="lazy"
             onerror="this.closest('.hphoto').classList.add('noimg');this.remove()">
        <span class="hstars" title="${h.stars} звёзд">${starLine(h.stars)}</span>
      </div>
      <div class="hbody">
        <h3>${esc(h.name)}</h3>
        <div class="geo">${h.stars}★ · ${esc(h.country)}, ${esc(h.region)} · ${nights(h.nights)}</div>
        <p class="hdescr">${esc(h.descr)}</p>
        <div class="hfoot">
          <div class="hprice">${priceBlock(h)}</div>
          <div class="hactions">
            <button class="btn primary" data-cta="${h.id}">${esc(ctaText)}</button>
            <span class="act" data-b2b>
              <button class="btn sm ghost" data-remove="${h.id}" title="Убрать отель из подборки">Убрать</button>
            </span>
          </div>
        </div>
        <div class="sent" id="sent-${h.id}" hidden>Заявка отправлена менеджеру — ${esc(coll.manager || state.profile.name)} свяжется с вами.</div>
      </div>
    </article>`;
  }

  function priceBlock(h) {
    const left = IZZI.daysLeft(coll.created, state.settings.priceDays);
    // Менеджеру цена видна всегда: скрывать её от того, кто продаёт, нельзя —
    // подборка «закрывалась» прямо у него в руках (замечание владельца 24.11.2026).
    const b2b = document.body.classList.contains("eye-on");
    if (left > 0 || b2b) {
      const old = left > 0 ? "" : `<div class="stamp">цена на ${IZZI.date(coll.created)} — обновите перед отправкой</div>`;
      return `<div class="price">${IZZI.money(h.price)}</div>
              <div class="sub">за ${nights(h.nights)} на двоих</div>${old}`;
    }
    const passed = Math.max(1, Math.floor((Date.now() - new Date(coll.created).getTime()) / 86400e3));
    return `<div class="noprice"><b>Цена по запросу — уточните у менеджера</b>
              <div class="stamp">цена скрыта: прошло ${passed} ${plural(passed, ["день", "дня", "дней"])}</div></div>`;
  }

  function pickRow(id) {
    const h = IZZI.hotel(Number(id)) || IZZI.hotel(id);
    if (!h) return "";
    const inColl = coll.hotels.map(Number).includes(Number(h.id));
    return `<div class="pickrow">
      <div class="thumb pthumb">
        <img src="${esc(IZZI.photo(h, 0))}" alt="${esc(h.name)}" loading="lazy"
             onerror="this.parentNode.classList.add('noimg');this.remove()">
      </div>
      <div class="pickbody">
        <b>${esc(h.name)}</b>
        <div class="sub">${h.stars}★ · ${esc(h.country)}, ${esc(h.region)} · ${nights(h.nights)} · ${IZZI.money(h.price)}</div>
      </div>
      ${inColl ? `<span class="pill">уже в подборке</span>` : ""}
      <button class="btn sm" data-add="${h.id}">Добавить</button>
    </div>`;
  }

  // ---- сборка страницы ----
  function render() {
    if (!coll) {
      page.innerHTML = `<div class="empty">Подборка не найдена. Откройте <a href="lists.html">список подборок</a>.</div>`;
      return;
    }

    const st = state.settings;
    const pr = state.profile;
    const th = theme();
    const priceLeft = IZZI.daysLeft(coll.created, st.priceDays);
    const collLeft = IZZI.daysLeft(coll.created, st.collDays);
    const hotels = coll.hotels.map(id => IZZI.hotel(id)).filter(Boolean);
    const picks = (state.picks || []).filter(id => IZZI.hotel(id));

    page.innerHTML = `
    <div id="coll" data-theme="${th}">

      <header class="card collhead">
        <div class="head-top">
          <div>
            <h1>${esc(coll.title)}</h1>
            <div class="sub">Клиент: ${esc(coll.client)} · создана ${IZZI.date(coll.created)}</div>
          </div>
          <div class="head-badges">
            ${coll.hidden
              ? `<span class="badge">скрыта от туриста</span>`
              : `<span class="pill on">видна туристу</span>`}
            ${collLeft > 0
              ? `<span class="pill">ещё ${collLeft} дн.</span>`
              : `<span class="pill off">срок истёк</span>`}
          </div>
        </div>

        <div class="mgr">
          <div class="avatar lg">
            <img src="${esc(pr.photo)}" alt="${esc(pr.name)}"
                 onerror="this.parentNode.style.background='#eef4f7';this.remove()">
          </div>
          <div>
            <div class="who"><b>${esc(coll.manager || pr.name)}</b>
              <span class="sub">· ${esc(pr.role)}</span></div>
            <div class="sub">${esc(coll.office || pr.office)}</div>
            <p class="intro">${esc(pr.intro)}</p>
            <div class="sub">${esc(pr.phone)} · ${esc(pr.email)}</div>
          </div>
        </div>
      </header>

      <div class="card toolbar">
        <div class="row">
          <b>Дизайн подборки</b>
          <div class="seg">
            ${THEMES.map(([id, label]) =>
              `<button data-theme-pick="${id}" class="${id === th ? "on" : ""}">${label}</button>`).join("")}
          </div>
          <span class="sub">так подборку увидит турист</span>
        </div>
        <div class="row">
          <button class="btn sm" id="visBtn">${coll.hidden ? "Показать подборку" : "Скрыть подборку"}</button>
          <span class="sub">${coll.hidden
            ? "ссылка открывается, но подборка помечена как скрытая"
            : "подборка доступна туристу по ссылке"}</span>
        </div>
      </div>

      <div class="card stats-card" data-b2b>
        <div class="row" style="justify-content:space-between;margin-bottom:10px">
          <b>Счётчики подборки</b>
          <span class="sub">внутреннее — видит только менеджер</span>
        </div>
        <div class="stats">
          <div class="stat"><b id="st-views">${Number(coll.views) || 0}</b><span>просмотры</span></div>
          <div class="stat"><b id="st-clicks">${Number(coll.clicks) || 0}</b><span>клики по кнопке</span></div>
          <div class="stat"><b id="st-leads">${Number(coll.leads) || 0}</b><span>заявки</span></div>
          <div class="stat"><b>${priceLeft > 0 ? priceLeft + " дн." : "—"}</b><span>цена видна ещё</span></div>
        </div>
      </div>

      ${collLeft > 0 ? "" : `<div class="card notice">${document.body.classList.contains("eye-on")
        ? `Подборка собрана ${IZZI.date(coll.created)} — цены и наличие могли измениться. Перед отправкой туристу обновите её.`
        : `Срок подборки истёк ${IZZI.date(coll.created)} — цены и наличие могли измениться. Попросите менеджера обновить подборку.`}</div>`}

      <div class="sec-head row">
        <h2>Отели в подборке · ${hotels.length}</h2>
        <span class="sub">${hotels.length ? `цены и наличие — на ${IZZI.date(coll.created)}` : ""}</span>
      </div>

      ${hotels.length
        ? `<div class="grid hgrid">${hotels.map((h, i) => hotelCard(h, i)).join("")}</div>`
        : `<div class="empty">В подборке пока нет отелей. ${manager ? "Откройте внутреннее и добавьте варианты из корзины." : "Менеджер скоро добавит варианты."}</div>`}

      <section class="b2b cart-panel" data-b2b>
        <h3>Добавить из корзины</h3>
        <div class="sub">Варианты, отложенные в корзину. «Добавить» переносит отель в подборку и убирает его из корзины.</div>
        ${picks.length
          ? `<div class="picklist">${picks.map(pickRow).join("")}</div>`
          : `<div class="empty">Корзина пуста — наберите варианты в разделе «Корзина» и вернитесь сюда.</div>`}
      </section>

    </div>`;
  }

  // ---- действия ----
  async function saveColl() {
    await IZZI.save({ colls: state.colls });
  }

  page.addEventListener("click", async ev => {
    const t = ev.target;

    const themeBtn = t.closest("[data-theme-pick]");
    if (themeBtn && coll) {
      const next = themeBtn.dataset.themePick;
      coll.theme = next;
      const root = document.getElementById("coll");
      if (root) root.dataset.theme = next;
      page.querySelectorAll("[data-theme-pick]").forEach(b =>
        b.classList.toggle("on", b.dataset.themePick === next));
      await saveColl();
      return;
    }

    if (t.closest("#visBtn") && coll) {
      coll.hidden = !coll.hidden;
      await saveColl();
      render();
      toast(coll.hidden ? "Подборка скрыта от туриста" : "Подборка снова видна туристу");
      return;
    }

    const cta = t.closest("[data-cta]");
    if (cta && coll) {
      const id = Number(cta.dataset.cta);
      coll.clicks = (Number(coll.clicks) || 0) + 1;
      coll.leads = (Number(coll.leads) || 0) + 1;
      await saveColl();
      const sent = document.getElementById("sent-" + id);
      if (sent) sent.hidden = false;
      const sc = document.getElementById("st-clicks");
      const sl = document.getElementById("st-leads");
      if (sc) sc.textContent = coll.clicks;
      if (sl) sl.textContent = coll.leads;
      cta.disabled = true;
      const label = cta.textContent;
      cta.textContent = "Заявка отправлена";
      setTimeout(() => { cta.disabled = false; cta.textContent = label; }, 1800);
      return;
    }

    const add = t.closest("[data-add]");
    if (add && coll) {
      if (!manager) return;
      const id = Number(add.dataset.add);
      const already = coll.hotels.map(Number).includes(id);
      if (!already) coll.hotels.push(id);
      state.picks = (state.picks || []).filter(p => Number(p) !== id);
      await IZZI.save({ colls: state.colls, picks: state.picks });
      render();
      toast(already ? "Отель уже в подборке — убран из корзины" : "Отель добавлен в подборку");
      return;
    }

    const rm = t.closest("[data-remove]");
    if (rm && coll) {
      if (!manager) return;
      const id = Number(rm.dataset.remove);
      coll.hotels = coll.hotels.filter(x => Number(x) !== id);
      await saveColl();
      render();
      toast("Отель убран из подборки");
    }
  });

  render();
})();
