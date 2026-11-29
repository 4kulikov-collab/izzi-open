/* Моя страница: как турист видит менеджера в подборке + текст из запроса. */
(function () {
  const I = window.IZZI;
  const $ = id => document.getElementById(id);
  const ESC = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  const esc = s => String(s == null ? "" : s).replace(/[&<>"']/g, c => ESC[c]);
  const telHref = s => "tel:" + String(s || "").replace(/[^\d+]/g, "");

  function tgHref(p) {
    let h = String(p.telegram || "").trim()
      .replace(/^https?:\/\/t\.me\//i, "")
      .replace(/^@/, "")
      .replace(/[^\w.]/g, "");
    return "https://t.me/" + (h || "travelhub63");
  }

  let state = null;
  let draft = null;

  function setIntro(text, isDraft) {
    const t = text || "";
    $("intro").textContent = t;
    $("pIntro").textContent = t;
    $("intro").classList.toggle("draft", !!isDraft);
    $("pIntro").classList.toggle("draft", !!isDraft);
    $("draftTag").style.display = isDraft ? "block" : "none";
  }

  function render() {
    const p = state.profile;
    for (const id of ["photo", "pPhoto"]) {
      $(id).style.backgroundImage = p.photo ? `url("${p.photo}")` : "";
    }
    $("name").textContent = p.name || "Менеджер TravelHub63";
    $("role").textContent = [p.role || "менеджер", p.office].filter(Boolean).join(" · ");
    $("contact").innerHTML =
      `<a href="${esc(telHref(p.phone))}">${esc(p.phone || "телефон не указан")}</a>` +
      `<a href="mailto:${esc(p.email)}">${esc(p.email || "почта не указана")}</a>`;
    $("tg").href = tgHref(p);
    $("tg").title = "Telegram " + tgHref(p).replace("https://t.me/", "@");
    $("tel").href = telHref(p.phone);
    $("pName").textContent = p.name || "Менеджер TravelHub63";
    $("pRole").textContent = p.role || "менеджер";
    $("pMeta").textContent = [p.office, p.phone].filter(Boolean).join(" · ");
    setIntro(p.intro, false);
  }

  function generate() {
    const q = $("req").value.trim();
    draft = I.introFromRequest(q, state.profile);
    setIntro(draft, true);
    $("saveRow").style.display = "flex";
    $("save").disabled = false;
    $("saveNote").textContent = "ещё не сохранено";
    $("genNote").textContent = q
      ? "Черновик рядом с фото — проверьте и сохраните."
      : "Запрос пустой: собрал общий текст, допишите детали и сгенерируйте снова.";
  }

  async function saveDraft() {
    if (!draft) return;
    state.profile.intro = draft;
    await I.save({ profile: Object.assign({}, state.profile) });
    setIntro(draft, false);
    draft = null;
    $("save").disabled = true;
    $("saveNote").textContent = "Сохранено в профиль · " + I.date(new Date().toISOString());
    $("genNote").textContent = "Текст сохранён: его увидят туристы в ваших подборках.";
  }

  async function syncEye() {
    const mgr = I.isManager(state.access);
    const on = await I.eye();
    $("eyeHint").style.display = mgr && !on ? "block" : "none";
    if (!on && draft) {
      draft = null;
      setIntro(state.profile.intro, false);
      $("saveRow").style.display = "none";
      $("save").disabled = false;
      $("saveNote").textContent = "ещё не сохранено";
      $("genNote").textContent = "текст появится рядом с фото, выше кнопки сохранения";
    }
  }

  (async function init() {
    await I.init();
    state = await I.state();
    const mgr = I.isManager(state.access);

    // ссылка #gen открывает страницу сразу с инструментом
    const wantGen = location.hash === "#gen" || new URLSearchParams(location.search).has("gen");
    if (mgr && wantGen) await I.setEye(true);

    await I.nav("manager", state);
    render();

    if (!mgr) {
      // страховка: без уровня менеджера внутренних блоков нет вовсе
      ["genWrap", "saveWrap", "eyeHint"].forEach(id => { const el = $(id); if (el) el.remove(); });
      return;
    }

    $("gen").addEventListener("click", generate);
    $("save").addEventListener("click", saveDraft);
    $("req").addEventListener("keydown", e => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter") { e.preventDefault(); generate(); }
    });
    $("eyeOn").addEventListener("click", async () => {
      await I.setEye(true);
      const b = $("eyeBtn");
      if (b) { b.classList.add("on"); b.textContent = "Скрыть внутреннее"; }
      await syncEye();
    });
    const eb = $("eyeBtn");
    if (eb) eb.addEventListener("click", () => setTimeout(syncEye, 60));

    // если адрес дописали вручную (manager.html#gen) — открыть инструмент
    window.addEventListener("hashchange", async () => {
      if (location.hash !== "#gen" || await I.eye()) return;
      await I.setEye(true);
      const b = $("eyeBtn");
      if (b) { b.classList.add("on"); b.textContent = "Скрыть внутреннее"; }
      await syncEye();
    });

    await syncEye();
  })();
})();
