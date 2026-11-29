/* Общий скрипт главной, поиска и каталога. Без библиотек.
   Всё работает и без него: чипы и сортировка — обычные ссылки, фильтры — обычная форма.
   Скрипт добавляет: состав группы «−/+», чистые адреса без пустых полей, шторку фильтров
   на телефоне с живым «Показать N отелей» и смену фильтров без перезагрузки страницы. */
(function () {
  'use strict';
  if (window.__siteJs) return;           // на случай двойного подключения (base.html + страница)
  window.__siteJs = true;

  var doc = document;
  function all(sel, root) { return Array.prototype.slice.call((root || doc).querySelectorAll(sel)); }

  /* ── Поиск: подсветка выбранной вкладки (радио на главной) ── */
  function markTabs(form) {
    all('.find__tab input[type=radio]', form).forEach(function (r) {
      r.closest('.find__tab').classList.toggle('is-on', r.checked);
    });
  }
  all('.find').forEach(function (form) {
    form.addEventListener('change', function (e) {
      if (e.target.name === 'tab') markTabs(form);
    });
    markTabs(form);
  });

  /* ── Состав группы: числа <-> одно поле pax вида 2a+1k ── */
  function clamp(el) {
    var lo = parseInt(el.min, 10) || 0, hi = parseInt(el.max, 10) || 9, n = parseInt(el.value, 10);
    return isNaN(n) ? lo : Math.min(hi, Math.max(lo, n));
  }
  all('[data-pax]').forEach(function (box) {
    var adults = box.querySelector('[data-pax-num="adults"]');
    var kids = box.querySelector('[data-pax-num="kids"]');
    var out = box.querySelector('input[name="pax"]');
    if (!adults || !kids || !out) return;

    // значение из адреса: «2a+1k», «2a 1k» (плюс пришёл пробелом) или просто «2»
    var m = /^(\d+)(?:a(?:[+ ](\d+)k)?)?$/.exec(String(out.value || '').trim());
    if (m) { adults.value = m[1]; kids.value = m[2] || 0; }

    function compose() {
      var a = clamp(adults), k = clamp(kids);
      out.value = a + 'a' + (k > 0 ? '+' + k + 'k' : '');
    }
    box.addEventListener('click', function (e) {
      var b = e.target.closest('[data-pax-step]');
      if (!b) return;
      var el = b.getAttribute('data-pax-for') === 'adults' ? adults : kids;
      el.value = clamp(el) + parseInt(b.getAttribute('data-pax-step'), 10);
      el.value = clamp(el);
      compose();
    });
    box.addEventListener('input', compose);
    box.addEventListener('change', function () { adults.value = clamp(adults); kids.value = clamp(kids); compose(); });
    if (out.form) out.form.addEventListener('submit', compose);
    compose();
  });

  /* ── Формы data-clean: пустые поля в адрес не отправляем ── */
  doc.addEventListener('submit', function (e) {
    var form = e.target;
    if (!form.matches || !form.matches('form[data-clean]')) return;
    all('input[name],select[name]', form).forEach(function (el) { if (!el.value) el.disabled = true; });
  });
  window.addEventListener('pageshow', function () {
    all('form[data-clean] [name]:disabled').forEach(function (el) { el.disabled = false; });
  });

  /* ── Каталог ── */
  if (!doc.getElementById('cat')) return;

  var mobile = window.matchMedia('(max-width: 899px)');
  var lastFocus = null;
  var countTimer = null;
  var countSeq = 0;

  function cat() { return doc.getElementById('cat'); }
  function sheet() { return doc.getElementById('filters'); }
  function form() { return doc.getElementById('filters-form'); }

  // строка запроса из формы без пустых значений
  function query(f) {
    var pairs = [];
    all('input[name],select[name]', f).forEach(function (el) {
      if (el.disabled || !el.value) return;
      if ((el.type === 'radio' || el.type === 'checkbox') && !el.checked) return;
      pairs.push(encodeURIComponent(el.name) + '=' + encodeURIComponent(el.value));
    });
    return pairs.join('&');
  }
  function formUrl(f) {
    var qs = query(f);
    return f.getAttribute('action') + (qs ? '?' + qs : '');
  }

  // шторка фильтров (только телефон)
  function isOpen() { var s = sheet(); return !!s && s.classList.contains('is-open'); }
  function setSheet(open, restoreFocus) {
    var s = sheet(); if (!s) return;
    var veil = cat().querySelector('.veil');
    var btn = cat().querySelector('[data-sheet-open]');
    s.classList.toggle('is-open', open);
    if (veil) veil.hidden = !open;
    if (btn) btn.setAttribute('aria-expanded', open ? 'true' : 'false');
    doc.documentElement.classList.toggle('is-locked', open);
    if (open) {
      s.setAttribute('role', 'dialog');
      s.setAttribute('aria-modal', 'true');
      var first = s.querySelector('select, input:not([type=hidden]), button');
      if (first) first.focus();
    } else {
      s.removeAttribute('role');
      s.removeAttribute('aria-modal');
      if (restoreFocus && lastFocus && doc.contains(lastFocus)) lastFocus.focus();
    }
  }

  // «Показать N отелей»: спрашиваем сервер, сколько отелей даст текущий набор фильтров
  function refreshCount() {
    var f = form(); if (!f || !window.fetch) return;
    var btn = f.querySelector('[data-count-btn]');
    var base = f.getAttribute('data-count-url');
    if (!btn || !base) return;
    var seq = ++countSeq;
    var qs = query(f);
    fetch(base + (qs ? '?' + qs : ''), { credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error(); return r.json(); })
      .then(function (data) { if (seq === countSeq && data && data.label) btn.textContent = data.label; })
      .catch(function () { if (seq === countSeq) btn.textContent = 'Показать'; });
  }
  function scheduleCount() {
    clearTimeout(countTimer);
    countTimer = setTimeout(refreshCount, 250);
  }

  // смена фильтров без перезагрузки: забираем страницу и подменяем блок #cat
  function go(url, opts) {
    opts = opts || {};
    var root = cat();
    if (!window.fetch || !window.DOMParser || !window.history.pushState) { location.href = url; return; }
    root.setAttribute('aria-busy', 'true');
    fetch(url, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) { if (!r.ok) throw new Error(); return r.text(); })
      .then(function (html) {
        var next = new DOMParser().parseFromString(html, 'text/html').getElementById('cat');
        if (!next) throw new Error();
        doc.documentElement.classList.remove('is-locked');
        root.replaceWith(next);
        if (next.getAttribute('data-title')) doc.title = next.getAttribute('data-title');
        if (opts.push !== false) history.pushState({ cat: true }, '', url);
        if (opts.keepSheet && mobile.matches) {
          setSheet(true);
          var again = doc.getElementById(opts.focusId || '');
          if (again) again.focus();
        } else {
          var count = doc.getElementById('cat-count');
          if (count) count.focus({ preventScroll: !opts.top });
          if (opts.top) next.scrollIntoView({ block: 'start' });
        }
      })
      .catch(function () { location.href = url; });
  }

  doc.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var t = e.target;
    if (!t.closest) return;

    var opener = t.closest('[data-sheet-open]');
    if (opener) { lastFocus = opener; setSheet(true); return; }
    if (t.closest('[data-sheet-close]')) { setSheet(false, true); return; }

    // чипы фильтров, сортировка, страницы, кнопки «снять фильтр»
    var link = t.closest('a[data-live]');
    if (link && cat().contains(link)) {
      e.preventDefault();
      go(link.getAttribute('href'), { top: link.hasAttribute('data-top') });
    }
  });

  doc.addEventListener('submit', function (e) {
    if (e.target.id !== 'filters-form') return;
    e.preventDefault();
    go(formUrl(e.target), { top: mobile.matches });
  });

  doc.addEventListener('change', function (e) {
    var f = form();
    if (!f || !f.contains(e.target)) return;
    if (e.target.hasAttribute('data-reload')) {
      // сменили страну — курорт прежней страны сбрасываем и перечитываем список курортов
      var region = f.querySelector('select[name="region"]');
      if (region) region.value = '';
      go(formUrl(f), { keepSheet: isOpen(), focusId: e.target.id });
      return;
    }
    scheduleCount();
  });
  doc.addEventListener('input', function (e) {
    var f = form();
    if (f && f.contains(e.target) && e.target.type === 'number') scheduleCount();
  });

  doc.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && isOpen()) setSheet(false, true);
  });

  // «назад» и «вперёд» в браузере
  window.addEventListener('popstate', function () {
    go(location.pathname + location.search, { push: false });
  });

  // повернули телефон или растянули окно — шторка на широком экране не нужна
  var onMedia = function () { if (!mobile.matches && isOpen()) setSheet(false); };
  if (mobile.addEventListener) mobile.addEventListener('change', onMedia);
  else if (mobile.addListener) mobile.addListener(onMedia);
})();
