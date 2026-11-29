/* Личный кабинет: кто я, офис, цифры по своим подборкам, последние пять. */
(function () {
  const I = window.IZZI;
  const $ = id => document.getElementById(id);
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ESC[c]);
  const num = n => new Intl.NumberFormat("ru-RU").format(Number(n) || 0);
  const norm = s => String(s == null ? "" : s).trim().toLowerCase();

  function word(n, one, few, many) {
    const a = Math.abs(Number(n) || 0) % 100, b = a % 10;
    if (a > 10 && a < 20) return many;
    if (b > 1 && b < 5) return few;
    if (b === 1) return one;
    return many;
  }
  const telHref = s => "tel:" + String(s || "").replace(/[^\d+]/g, "");

  function splitOffice(office) {
    const parts = String(office || "").split(",").map(x => x.trim()).filter(Boolean);
    return { city: parts[0] || "Самара", addr: parts.slice(1).join(", ") || "адрес уточним по телефону" };
  }

  let state = null;

  // свои подборки: по имени в профиле; если имя в профиле поменяли —
  // по имени менеджера из настроек, чтобы демо не теряло старые подборки
  function myColls() {
    const me = norm(state.profile.name);
    const alias = norm(state.settings.manager);
    let mine = state.colls.filter(c => norm(c.manager) === me);
    if (!mine.length && alias && alias !== me) {
      mine = state.colls.filter(c => norm(c.manager) === alias);
    }
    return mine.sort((a, b) => String(b.created || "").localeCompare(String(a.created || "")));
  }

  function renderWho() {
    const p = state.profile;
    const mgr = I.isManager(state.access);
    $("photo").style.backgroundImage = p.photo ? `url("${p.photo}")` : "";
    $("name").textContent = p.name || "Без имени";
    $("role").textContent = p.role || "менеджер";
    $("chips").innerHTML =
      `<span class="pill">Офис: ${esc(splitOffice(p.office).city)}</span>` +
      `<span class="pill${mgr ? " on" : ""}">${mgr ? "уровень менеджера" : "доступ ограничен"}</span>`;
    $("contact").innerHTML =
      `<a href="${esc(telHref(p.phone))}">${esc(p.phone || "телефон не указан")}</a>` +
      `<a href="mailto:${esc(p.email)}">${esc(p.email || "почта не указана")}</a>`;
  }

  function renderOffice() {
    const p = state.profile;
    const { city, addr } = splitOffice(p.office);
    $("officeName").textContent = `TravelHub63 — офис «${city}»`;
    $("officeCity").textContent = city;
    $("officeAddr").textContent = addr;
    $("officeTie").textContent = `Вы закреплены за офисом «${city}»`;
    $("mapLink").href = "https://yandex.ru/maps/?text=" + encodeURIComponent(p.office || city);
  }

  function renderStats() {
    const mine = myColls();
    const views = mine.reduce((s, c) => s + (Number(c.views) || 0), 0);
    const clicks = mine.reduce((s, c) => s + (Number(c.clicks) || 0), 0);
    const leads = mine.reduce((s, c) => s + (Number(c.leads) || 0), 0);
    const conv = views ? Math.round(leads / views * 1000) / 10 : 0;
    $("sColls").textContent = num(mine.length);
    $("sViews").textContent = num(views);
    $("sClicks").textContent = num(clicks);
    $("sLeads").textContent = num(leads);
    $("sConv").textContent = conv.toLocaleString("ru-RU", { maximumFractionDigits: 1 }) + "%";
    $("convNote").textContent = views
      ? `Конверсия — заявки к просмотрам: ${num(leads)} из ${num(views)} просмотров.`
      : "Просмотров ещё нет — конверсию считать не из чего.";
  }

  function renderColls() {
    const mine = myColls();
    const top = mine.slice(0, 5);
    $("collsCount").textContent = mine.length > 5
      ? `— последние 5 из ${num(mine.length)}`
      : `— ${num(mine.length)} ${word(mine.length, "подборка", "подборки", "подборок")}`;
    if (!top.length) {
      $("clist").innerHTML = '<div class="empty">Подборок пока нет. Соберите первую — она появится здесь.</div>';
      return;
    }
    $("clist").innerHTML = top.map(c => {
      const views = Number(c.views) || 0;
      const leads = Number(c.leads) || 0;
      return `<a class="crow" href="collection.html?id=${encodeURIComponent(c.id)}">
        <div>
          <div class="t">${esc(c.title || "Без названия")}</div>
          <div class="sub">${esc(c.client || "клиент не указан")} · ${esc(I.date(c.created))}${c.hidden ? " · скрыта от туриста" : ""}</div>
        </div>
        <div class="m">
          <span>${num(views)} ${word(views, "просмотр", "просмотра", "просмотров")}</span>
          <span>${num(leads)} ${word(leads, "заявка", "заявки", "заявок")}</span>
        </div>
      </a>`;
    }).join("");
  }

  function fillForm() {
    const p = state.profile;
    $("fName").value = p.name || "";
    $("fRole").value = p.role || "";
    $("fOffice").value = p.office || "";
    $("fPhone").value = p.phone || "";
    $("fEmail").value = p.email || "";
    $("fTg").value = p.telegram || "";
    $("fPhoto").value = /^data:/i.test(p.photo || "") ? "" : (p.photo || "");
    setPhoto(p.photo || "");
  }

  function openEdit(on) {
    $("edit").classList.toggle("on", !!on);
    $("editBtn").textContent = on ? "Свернуть" : "Редактировать";
    $("editBtn").setAttribute("aria-expanded", on ? "true" : "false");
    if (on) { fillForm(); $("fName").focus(); }
  }

  // Фото профиля: файлом, перетаскиванием или из буфера — не только ссылкой.
  // Владелец 25.11.2026: «фото вставляется просто файлом» — должно стать фото, а не путь.
  let photoData = "";

  function setPhoto(url) {
    const box = $("photoPrev");
    if (!box) return;
    const v = (url || "").trim();
    box.style.backgroundImage = v ? `url("${v}")` : "";
    $("photoBox").classList.toggle("has", !!v);
    if (!v) photoData = "";
    else if (/^data:image\//i.test(v)) photoData = v;
  }

  function fileToPhoto(file) {
    return new Promise((resolve, reject) => {
      if (!file || !/^image\//.test(file.type)) { reject(new Error("это не картинка")); return; }
      const img = new Image();
      const url = URL.createObjectURL(file);
      img.onload = () => {
        const S = 640;
        const c = document.createElement("canvas");
        c.width = S; c.height = S;
        const g = c.getContext("2d");
        const k = Math.max(S / img.width, S / img.height);   // заполняем квадрат без полей
        const w = img.width * k, h = img.height * k;
        g.drawImage(img, (S - w) / 2, (S - h) / 2, w, h);
        URL.revokeObjectURL(url);
        resolve(c.toDataURL("image/jpeg", 0.88));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error("файл не читается")); };
      img.src = url;
    });
  }

  async function takeFile(file) {
    try {
      const data = await fileToPhoto(file);
      setPhoto(data);
      $("fPhoto").value = "";
      $("saveNote").textContent = "Фото готово — нажмите «Сохранить»";
    } catch (err) {
      $("saveNote").textContent = "Не получилось взять файл: " + err.message;
    }
  }

  function bindPhoto() {
    const box = $("photoBox"), file = $("fFile");
    if (!box || !file) return;
    box.addEventListener("click", () => file.click());
    box.addEventListener("keydown", e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); file.click(); } });
    file.addEventListener("change", () => { if (file.files && file.files[0]) takeFile(file.files[0]); file.value = ""; });
    ["dragenter", "dragover"].forEach(ev => box.addEventListener(ev, e => {
      e.preventDefault(); box.classList.add("over");
    }));
    ["dragleave", "dragend"].forEach(ev => box.addEventListener(ev, () => box.classList.remove("over")));
    box.addEventListener("drop", e => {
      e.preventDefault(); box.classList.remove("over");
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) takeFile(f);
    });
    document.addEventListener("paste", e => {
      if (!$("edit").classList.contains("on")) return;
      const items = (e.clipboardData && e.clipboardData.items) || [];
      for (const it of items) {
        if (it.type && it.type.indexOf("image/") === 0) {
          const f = it.getAsFile();
          if (f) { e.preventDefault(); takeFile(f); }
          break;
        }
      }
    });
    $("fPhoto").addEventListener("input", () => setPhoto($("fPhoto").value));
    $("photoClear").addEventListener("click", () => {
      setPhoto(""); $("fPhoto").value = ""; $("fFile").value = "";
      $("saveNote").textContent = "Фото убрано — нажмите «Сохранить»";
    });
  }

  async function saveProfile(e) {
    e.preventDefault();
    const name = $("fName").value.trim();
    if (!name) {
      $("saveNote").textContent = "Без имени профиль не сохранить";
      $("fName").focus();
      return;
    }
    const profile = Object.assign({}, state.profile, {
      name,
      role: $("fRole").value.trim() || state.profile.role,
      office: $("fOffice").value.trim() || state.profile.office,
      phone: $("fPhone").value.trim(),
      email: $("fEmail").value.trim(),
      telegram: $("fTg").value.trim(),
      photo: photoData || $("fPhoto").value.trim() || state.profile.photo,
    });
    await I.save({ profile });
    state.profile = profile;
    renderWho(); renderOffice(); renderStats(); renderColls();
    openEdit(false);
    $("saveNote").textContent = "Сохранено";
    setTimeout(() => { $("saveNote").textContent = ""; }, 4000);
  }

  (async function init() {
    await I.init();
    bindPhoto();
    state = await I.state();
    await I.nav("kabinet", state);
    renderWho();
    renderOffice();
    renderStats();
    renderColls();
    fillForm();
    $("editBtn").addEventListener("click", () => openEdit(!$("edit").classList.contains("on")));
    $("cancel").addEventListener("click", () => openEdit(false));
    $("edit").addEventListener("submit", saveProfile);
  })();
})();
