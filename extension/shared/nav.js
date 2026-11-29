/* IzzI 1.5.0 — общая шапка кабинета: разделы и сквозной глазок. */
(function () {
  const IZZI = window.IZZI;

  IZZI.nav = async function (active, state) {
    await IZZI.init();
    state = state || await IZZI.state();
    const box = document.getElementById("nav");
    if (!box) return;
    const tabs = [
      ["cart", "Корзина", "panel.html"],
      ["lists", "Подборки", "lists.html"],
      ["kabinet", "Кабинет", "kabinet.html"],
      ["manager", "Моя страница", "manager.html"],
    ];
    const manager = IZZI.isManager(state.access);
    const eyeOn = await IZZI.eye();
    box.innerHTML = `
      <div class="top"><div class="in">
        <div class="brand">IzzI · TravelHub63</div>
        <div class="tabs">${tabs.map(([id, label, href]) =>
          `<a href="${href}" class="${id === active ? "on" : ""}">${label}</a>`).join("")}</div>
        ${manager ? `<button class="eye show ${eyeOn ? "on" : ""}" id="eyeBtn">
          ${eyeOn ? "Скрыть внутреннее" : "Показать внутреннее"}</button>` : ""}
      </div></div>`;
    const btn = document.getElementById("eyeBtn");
    if (btn) {
      btn.onclick = async () => {
        const on = !(await IZZI.eye());
        await IZZI.setEye(on);
        btn.classList.toggle("on", on);
        btn.textContent = on ? "Скрыть внутреннее" : "Показать внутреннее";
      };
    }
    await IZZI.applyEye();
  };
})();
