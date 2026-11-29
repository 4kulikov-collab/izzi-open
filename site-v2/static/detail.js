/* Карточка отеля: галерея, блок цены, диаграмма, номера, заявка, липкая полоса, «поделиться».
   Данные приходят готовыми (script#price-data и /api/price): здесь ничего не склоняется
   и не считается, кроме суммы «тур + страховка» и высоты столбцов. */
(function () {
  'use strict';

  var doc = document;
  var root = doc.documentElement;
  root.classList.add('js');

  var one = function (sel, ctx) { return (ctx || doc).querySelector(sel); };
  var all = function (sel, ctx) { return Array.prototype.slice.call((ctx || doc).querySelectorAll(sel)); };
  var calm = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);

  function readJSON(id) {
    var el = doc.getElementById(id);
    if (!el) return null;
    try { return JSON.parse(el.textContent); } catch (err) { return null; }
  }
  function rub(v) {
    return String(Math.round(v)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0') + '\u00a0₽';
  }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (ch) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch];
    });
  }
  function setText(sel, text, ctx) {
    all(sel, ctx).forEach(function (el) { el.textContent = text; });
  }

  /* utm читаем один раз при входе: дальше адрес меняется под выбранные параметры */
  var UTM = (function () {
    var out = {}, saved = {};
    try { saved = JSON.parse(window.sessionStorage.getItem('utm') || '{}') || {}; } catch (err) { saved = {}; }
    try {
      new URLSearchParams(window.location.search).forEach(function (v, k) {
        if (k.indexOf('utm_') === 0 && v) out[k] = v;
      });
    } catch (err) { /* старый браузер: остаёмся с сохранённым */ }
    if (Object.keys(out).length) {
      try { window.sessionStorage.setItem('utm', JSON.stringify(out)); } catch (err) { /* приватный режим */ }
      return out;
    }
    return saved;
  })();

  /* ══ Галерея: нативная прокрутка со snap, счётчик, миниатюры, лайтбокс ══ */
  (function () {
    var gal = one('[data-gal]');
    var track = gal && one('[data-gal-track]', gal);
    if (!gal || !track) return;

    var main = one('.gal__main', gal);
    var counter = one('[data-gal-count]', gal);
    var thumbs = one('.gal__thumbs', gal);
    var none = one('[data-gal-none]', gal);
    var lb = one('[data-lb]', gal);
    var lbImg = lb && one('[data-lb-img]', lb);
    var lbCount = lb && one('[data-lb-count]', lb);
    var cur = 0, lbAt = 0, raf = 0, touchX = null;

    // живые слайды — те, у которых фото не сломалось
    function live() {
      return all('.gal__slide', track).filter(function (s) { return !s.hidden; });
    }
    function posOf(id, list) {
      for (var k = 0; k < list.length; k++) {
        if (list[k].getAttribute('data-i') === String(id)) return k;
      }
      return 0;
    }
    function paint() {
      var list = live();
      if (!list.length) {               // все фото битые — честная заглушка
        if (main) main.hidden = true;
        if (thumbs) thumbs.hidden = true;
        if (none) none.hidden = false;
        return;
      }
      cur = Math.max(0, Math.min(list.length - 1, Math.round(track.scrollLeft / (track.clientWidth || 1))));
      if (counter) counter.textContent = (cur + 1) + ' / ' + list.length;
      var id = list[cur].getAttribute('data-i');
      all('.gal__thumb', gal).forEach(function (t) {
        t.classList.toggle('is-on', t.getAttribute('data-i') === id);
      });
      if (main) all('.gal__arrow', main).forEach(function (a) { a.hidden = list.length < 2; });
    }
    function go(k, instant) {
      var list = live();
      if (!list.length) return;
      k = (k + list.length) % list.length;
      var left = list[k].offsetLeft;
      if (track.scrollTo) track.scrollTo({ left: left, behavior: (instant || calm) ? 'auto' : 'smooth' });
      else track.scrollLeft = left;
    }
    function show(k) {
      var list = live();
      if (!list.length || !lbImg) return;
      lbAt = (k + list.length) % list.length;
      var img = one('img', list[lbAt]);
      if (img) { lbImg.src = img.currentSrc || img.src; lbImg.alt = img.alt; }
      if (lbCount) lbCount.textContent = (lbAt + 1) + ' / ' + list.length;
      all('.gal__arrow', lb).forEach(function (a) { a.hidden = list.length < 2; });
    }
    function lbDone() {
      root.style.overflow = '';
      go(lbAt, true);
    }
    function openLb(k) {
      if (!lb) return;
      show(k);
      if (lb.open) return;
      if (typeof lb.showModal === 'function') lb.showModal(); else lb.setAttribute('open', '');
      root.style.overflow = 'hidden';
    }
    function closeLb() {
      if (!lb) return;
      if (typeof lb.close === 'function') lb.close();
      else { lb.removeAttribute('open'); lbDone(); }
    }

    track.addEventListener('scroll', function () {
      if (raf) return;
      raf = window.requestAnimationFrame(function () { raf = 0; paint(); });
    }, { passive: true });

    // битое фото: прячем слайд и пересчитываем счётчик
    track.addEventListener('error', function (e) {
      var s = e.target && e.target.closest ? e.target.closest('.gal__slide') : null;
      if (s) s.hidden = true;
      paint();
    }, true);

    window.addEventListener('resize', function () { go(cur, true); paint(); });

    gal.addEventListener('click', function (e) {
      var t = e.target;
      if (!t || !t.closest || (lb && lb.contains(t))) return;
      var el;
      if (t.closest('[data-gal-prev]')) { go(cur - 1); return; }
      if (t.closest('[data-gal-next]')) { go(cur + 1); return; }
      if ((el = t.closest('.gal__more'))) { openLb(posOf(el.getAttribute('data-i'), live())); return; }
      if ((el = t.closest('.gal__thumb'))) { go(posOf(el.getAttribute('data-i'), live())); return; }
      if (t.closest('[data-gal-zoom]') || t.closest('.gal__slide')) openLb(cur);
    });

    track.addEventListener('keydown', function (e) {
      var k = e.key;
      if (k === 'ArrowLeft') { e.preventDefault(); go(cur - 1); }
      else if (k === 'ArrowRight') { e.preventDefault(); go(cur + 1); }
      else if (k === 'Home') { e.preventDefault(); go(0); }
      else if (k === 'End') { e.preventDefault(); go(live().length - 1); }
      else if (k === 'Enter' || k === ' ') { e.preventDefault(); openLb(cur); }
    });

    if (lb) {
      lb.addEventListener('close', lbDone);
      lb.addEventListener('click', function (e) {
        var t = e.target;
        if (!t || !t.closest) return;
        if (t.closest('[data-lb-prev]')) { show(lbAt - 1); return; }
        if (t.closest('[data-lb-next]')) { show(lbAt + 1); return; }
        if (t === lb || t.closest('[data-lb-close]')) closeLb();
      });
      lb.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowLeft') { e.preventDefault(); show(lbAt - 1); }
        else if (e.key === 'ArrowRight') { e.preventDefault(); show(lbAt + 1); }
        else if (e.key === 'Escape' && typeof lb.showModal !== 'function') closeLb();
      });
      lb.addEventListener('touchstart', function (e) {
        touchX = e.touches && e.touches.length === 1 ? e.touches[0].clientX : null;
      }, { passive: true });
      lb.addEventListener('touchend', function (e) {
        if (touchX === null || !e.changedTouches || !e.changedTouches.length) return;
        var dx = e.changedTouches[0].clientX - touchX;
        touchX = null;
        if (Math.abs(dx) > 40) show(lbAt + (dx < 0 ? 1 : -1));
      }, { passive: true });
    }

    paint();
  })();

  /* ══ Блок цены ══ */
  var buy = one('[data-buy]');
  var P = readJSON('price-data');        // объект PRICE
  var C = readJSON('price-calendar');    // переключатели: cities, groups, lengths
  var cur = { date: P ? P.date : '', idx: 0 };
  var insBox = buy && one('[data-ins]', buy);
  var pickForm = buy && one('[data-pick]', buy);
  var path = buy ? buy.getAttribute('data-path') : window.location.pathname;
  var hotelName = buy ? buy.getAttribute('data-hotel') : doc.title;

  function pool() { return (P && P.d[cur.date]) || []; }
  function pack() { var list = pool(); return list[Math.min(cur.idx, list.length - 1)] || null; }
  function insOn() { return !!(insBox && insBox.checked); }
  function lenLabel() {
    var hit = ((C && C.lengths) || []).filter(function (o) { return String(o.value) === String(P.nights); })[0];
    return hit ? hit.label : '';
  }
  function query(iso) {
    var q = new URLSearchParams();
    q.set('city', P.city); q.set('pax', P.pax); q.set('nights', P.nights);
    if (iso) q.set('date', iso);
    return q.toString();
  }
  function note() { return P.from_note + ' · вылет ' + P.dates[cur.date]; }

  /* Сводка выбора одной строкой: уходит в заявку и в «поделиться» */
  function summary() {
    if (!P) return 'цена по запросу';
    var p = pack();
    var parts = ['вылет ' + P.dates[cur.date], P.from_note, 'вылет из: ' + P.city];
    if (p) parts.push(p.room, p.meal, 'цена на сайте ' + rub(p.price));
    if (insOn()) parts.push('страховка от невыезда: да');
    return parts.join(' · ');
  }

  function renderDates() {
    var box = one('[data-dates]', buy);
    if (!box) return;
    // первые пять дат по календарю и выбранная, если она дальше
    var list = P.chart.filter(function (row, i) { return i < 5 || row[0] === cur.date; });
    box.innerHTML = list.map(function (row) {
      var on = row[0] === cur.date;
      return '<a class="buy__date' + (on ? ' is-on' : '') + '" href="' + esc(path + '?' + query(row[0])) + '#offer"' +
        ' data-d="' + esc(row[0]) + '" role="button"' + (on ? ' aria-current="true"' : '') + '>' +
        '<b>' + esc(P.dates[row[0]]) + '</b><i>' + rub(row[1]) + '</i></a>';
    }).join('');
  }

  function bestOf() {
    var best = P.chart[0];
    P.chart.forEach(function (row) { if (row[1] < best[1]) best = row; });
    return best;
  }

  function renderBars() {
    var box = one('[data-bars]', buy);
    if (!box) return;
    var max = Math.max.apply(null, P.chart.map(function (row) { return row[1]; })) || 1;
    var best = bestOf(), prevMonth = '';
    box.innerHTML = P.chart.map(function (row) {
      var label = P.dates[row[0]], parts = label.split(' ');
      var month = parts[1] !== prevMonth ? (parts[1] || '').slice(0, 3) : '';
      prevMonth = parts[1];
      var on = row[0] === cur.date, isBest = row[0] === best[0];
      var title = label + ' — ' + rub(row[1]);
      return '<a class="pchart__bar' + (on ? ' is-on' : '') + (isBest ? ' is-best' : '') + '"' +
        ' href="' + esc(path + '?' + query(row[0])) + '#offer" data-d="' + esc(row[0]) + '" role="button"' +
        ' title="' + esc(title) + '" aria-label="' + esc(title + (isBest ? ', самая низкая цена' : '')) + '"' +
        (on ? ' aria-current="true"' : '') + '>' +
        '<i style="--h:' + Math.max(6, Math.round(row[1] / max * 100)) + '"></i>' +
        '<b>' + esc(parts[0]) + '</b><small>' + esc(month) + '</small></a>';
    }).join('');
    var foot = one('[data-chart-best]', buy);
    if (foot) foot.innerHTML = 'Дешевле всего <b>' + rub(best[1]) + '</b> — ' + esc(P.dates[best[0]]);
    setText('[data-chart-sub]', 'Вылет: ' + P.city + ' · ' + P.from_note, buy);
  }

  function markBars() {
    all('.pchart__bar', buy).forEach(function (b) {
      var on = b.getAttribute('data-d') === cur.date;
      b.classList.toggle('is-on', on);
      if (on) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current');
    });
  }

  function renderRooms() {
    var box = one('[data-rooms]', buy);
    if (!box) return;
    // варианты уже отсортированы сервером по цене: первый в группе — её минимум
    var order = [], map = Object.create(null);
    pool().forEach(function (it, i) {
      if (!map[it.room]) { map[it.room] = []; order.push(it.room); }
      map[it.room].push({ i: i, it: it });
    });
    var at = Math.min(cur.idx, pool().length - 1);
    box.innerHTML = order.map(function (room) {
      var rows = map[room];
      var open = rows.some(function (r) { return r.i === at; });
      return '<details class="rooms__row" name="rooms"' + (open ? ' open' : '') + '>' +
        '<summary class="rooms__head"><span class="rooms__name">' + esc(room) + '</span>' +
        '<span class="rooms__from">от ' + rub(rows[0].it.price) + '</span>' +
        '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>' +
        '</summary><div class="rooms__body">' +
        rows.map(function (r) {
          var on = r.i === at;
          return '<button type="button" class="rooms__meal' + (on ? ' is-on' : '') + '" data-i="' + r.i + '"' +
            ' aria-pressed="' + (on ? 'true' : 'false') + '"><span>' + esc(r.it.meal) + '</span><b>' + rub(r.it.price) + '</b></button>';
        }).join('') + '</div></details>';
    }).join('');
    setText('[data-rooms-note]', 'Вариантов на ' + P.dates[cur.date] + ': ' + pool().length +
      '. Нажмите на номер, чтобы увидеть питание и цены.', buy);
  }

  function paintTotal() {
    var p = pack(), el = one('[data-total]', buy);
    if (!el || !p) return;
    el.innerHTML = insOn() ? 'Итого со страховкой: <b>' + rub(p.price + P.ins) + '</b>' : '';
  }

  function paintCheaper() {
    var el = one('[data-cheaper]', buy);
    if (!el) return;
    var ch = (P.cheaper || {})[cur.date];
    el.hidden = !ch;
    el.innerHTML = ch
      ? 'Есть дешевле на эту дату: <a href="/hotel/' + esc(ch.slug) + '?' + esc(query(cur.date)) + '">' +
        esc(ch.name) + '</a> — <b>' + rub(ch.price) + '</b>'
      : '';
  }

  function paint() {
    var p = pack();
    if (!P || !p) return;
    setText('[data-price]', rub(p.price), buy);
    setText('[data-note]', note(), buy);
    setText('[data-room]', p.room, buy);
    setText('[data-meal]', p.meal, buy);
    setText('[data-len]', lenLabel(), buy);
    // авиакомпанию показываем, только если она есть в данных; рейс и время не выдумываем
    setText('[data-flight-note]', (p.air ? p.air + ' · ' : '') + 'рейс и время подтвердит менеджер', buy);
    setText('[data-ins-sum]', rub(P.ins), buy);
    setText('[data-tl-city]', P.city, buy);
    setText('[data-tl-date]', P.dates[cur.date], buy);
    renderDates();
    markBars();
    renderRooms();
    paintCheaper();
    paintTotal();
    setText('[data-dock-price]', rub(p.price + (insOn() ? P.ins : 0)));
    setText('[data-dock-note]', note() + (insOn() ? ' · со страховкой' : ''));
    syncLead();
  }

  function syncUrl() {
    if (!P || !window.history || !window.history.replaceState) return;
    window.history.replaceState(null, '', path + '?' + query(cur.date));
  }

  function pick(iso) {
    if (!P || !P.d[iso]) return;
    cur.date = iso; cur.idx = 0;
    paint();
    syncUrl();
  }

  function fill(select, items, value) {
    if (!select) return;
    select.textContent = '';
    (items || []).forEach(function (o) {
      var op = doc.createElement('option');
      op.value = o.value; op.textContent = o.label;
      op.selected = String(o.value) === String(value);
      select.appendChild(op);
    });
  }

  /* Смена города, состава или ночей: новые данные с сервера, страница не перезагружается */
  function reload() {
    if (!pickForm) return;
    var q = new URLSearchParams();
    ['city', 'pax', 'nights'].forEach(function (k) { q.set(k, pickForm.elements[k].value); });
    if (!window.fetch) { pickForm.submit(); return; }
    buy.classList.add('is-busy');
    window.fetch(buy.getAttribute('data-api') + '?' + q.toString(), {
      headers: { Accept: 'application/json' }, credentials: 'same-origin'
    }).then(function (r) {
      if (!r.ok) throw new Error(String(r.status));
      return r.json();
    }).then(function (data) {
      if (!data || !data.price || !data.calendar) throw new Error('empty');
      P = data.price; C = data.calendar;
      cur.date = P.date; cur.idx = 0;
      // сервер мог подменить выбор ближайшим существующим — показываем то, что реально выбрано
      fill(pickForm.elements.city, C.cities, P.city);
      fill(pickForm.elements.pax, C.groups, P.pax);
      fill(pickForm.elements.nights, C.lengths, P.nights);
      renderBars();
      paint();
      syncUrl();
      buy.classList.remove('is-busy');
    }).catch(function () {
      // не получилось без перезагрузки — открываем то же состояние обычным запросом
      pickForm.submit();
    });
  }

  if (buy && P) {
    buy.addEventListener('click', function (e) {
      var t = e.target && e.target.closest ? e.target : null;
      if (!t) return;
      var d = t.closest('[data-d]');
      if (d && buy.contains(d)) { e.preventDefault(); pick(d.getAttribute('data-d')); return; }
      var m = t.closest('[data-i]');
      if (m && buy.contains(m)) { cur.idx = parseInt(m.getAttribute('data-i'), 10) || 0; paint(); }
    });
    // ссылка с ролью кнопки должна срабатывать и по пробелу (Enter работает сам)
    buy.addEventListener('keydown', function (e) {
      if (e.key !== ' ' && e.key !== 'Spacebar') return;
      var d = e.target && e.target.closest ? e.target.closest('[data-d]') : null;
      if (!d) return;
      e.preventDefault();
      pick(d.getAttribute('data-d'));
      var again = one('.pchart__bar[data-d="' + cur.date + '"]', buy);
      if (again && d.classList.contains('pchart__bar')) again.focus();
    });
    if (pickForm) pickForm.addEventListener('change', reload);
    if (insBox) insBox.addEventListener('change', paint);
  }

  /* ══ Заявка: модальное окно, POST /lead ══ */
  var dlg = one('[data-lead]');
  var form = dlg && one('[data-lead-form]', dlg);
  var done = dlg && one('[data-lead-done]', dlg);
  var msgEl = dlg && one('[data-lead-msg]', dlg);

  function syncLead() {
    if (!form) return;
    var p = P ? pack() : null;
    form.elements.dates.value = summary();
    form.elements.price.value = p ? String(p.price) : '';
    form.elements.page.value = window.location.pathname + window.location.search;
    setText('[data-lead-ctx]', p ? note() + ' · ' + rub(p.price) + (insOn() ? ' + страховка ' + rub(P.ins) : '') : 'цена по запросу', dlg);
  }
  function say(text) {
    if (!msgEl) return;
    msgEl.textContent = text || '';
    msgEl.hidden = !text;
  }
  function openLead() {
    if (!dlg) return;
    syncLead();
    say('');
    if (done && !done.hidden) { done.hidden = true; form.hidden = false; }
    if (typeof dlg.showModal === 'function') { if (!dlg.open) dlg.showModal(); }
    else dlg.setAttribute('open', '');
    var f = form && form.elements.name;
    if (f) window.setTimeout(function () { try { f.focus(); } catch (err) { /* не критично */ } }, 50);
  }
  function closeLead() {
    if (!dlg) return;
    if (typeof dlg.close === 'function') dlg.close(); else dlg.removeAttribute('open');
  }

  all('[data-open-lead]').forEach(function (a) {
    a.addEventListener('click', function (e) { e.preventDefault(); openLead(); });
  });

  if (dlg) {
    dlg.addEventListener('click', function (e) {
      var t = e.target;
      // клик по подложке приходит на сам <dialog>
      if (t === dlg || (t.closest && t.closest('[data-lead-close]'))) closeLead();
    });
  }

  if (form) {
    // utm, которых не было в адресе этой страницы, но с которыми человек пришёл на сайт
    Object.keys(UTM).forEach(function (k) {
      if (form.elements[k]) return;
      var inp = doc.createElement('input');
      inp.type = 'hidden'; inp.name = k; inp.value = UTM[k];
      form.appendChild(inp);
    });

    form.addEventListener('submit', function (e) {
      if (!window.fetch) return;                    // старый браузер: обычная отправка формы
      e.preventDefault();
      var btn = one('button[type="submit"]', form);
      if (btn && btn.disabled) return;
      var phone = form.elements.phone.value;
      if (phone.replace(/\D/g, '').length < 10) {
        say('Проверьте номер телефона: в нём должно быть не меньше 10 цифр.');
        form.elements.phone.focus();
        return;
      }
      syncLead();
      say('');
      if (btn) btn.disabled = true;
      var body = {
        name: form.elements.name.value.trim(),
        phone: phone.trim(),
        hotel: form.elements.hotel.value,
        dates: form.elements.dates.value,
        comment: form.elements.comment.value.trim(),
        source: 'otel-card',
        agree: (form.elements.agree && form.elements.agree.checked) ? '1' : '',
        price: (form.elements.price && form.elements.price.value) ? form.elements.price.value : '',
        utm: UTM
      };
      window.fetch(form.getAttribute('action'), {
        method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: JSON.stringify(body)
      }).then(function (r) {
        if (r.ok) {
          form.hidden = true;
          if (done) done.hidden = false;
          form.reset();
          if (btn) btn.disabled = false;
          return;
        }
        // сервер не принял JSON — отправляем те же поля обычной формой, заявка не теряется
        if (r.status === 415 || r.status === 422) { form.submit(); return; }
        throw new Error(String(r.status));
      }).catch(function () {
        if (btn) btn.disabled = false;
        say('Не получилось отправить заявку. Проверьте связь и попробуйте ещё раз.');
      });
    });
  }

  /* ══ Липкая полоса на телефоне прячется, пока на экране сам блок цены ══ */
  (function () {
    var dock = one('[data-dock]');
    var card = buy && one('.buy__card', buy);
    if (!dock || !card || !('IntersectionObserver' in window)) return;
    new IntersectionObserver(function (entries) {
      dock.classList.toggle('is-off', !!(entries[0] && entries[0].isIntersecting));
    }, { rootMargin: '-15% 0px -15% 0px' }).observe(card);
  })();

  /* ══ Поделиться: ссылка с текущими параметрами ══ */
  (function () {
    var btn = one('[data-share]');
    if (!btn) return;
    var label = one('[data-share-text]', btn);
    var base = label ? label.textContent : '';
    var timer = 0;

    function flash(text) {
      if (!label) return;
      label.textContent = text;
      window.clearTimeout(timer);
      timer = window.setTimeout(function () { label.textContent = base; }, 2200);
    }
    function copyOld(url) {
      var ta = doc.createElement('textarea');
      ta.value = url; ta.setAttribute('readonly', '');
      ta.style.position = 'fixed'; ta.style.opacity = '0';
      doc.body.appendChild(ta);
      ta.select();
      var ok = false;
      try { ok = doc.execCommand('copy'); } catch (err) { ok = false; }
      doc.body.removeChild(ta);
      flash(ok ? 'Ссылка скопирована' : 'Скопируйте адрес из строки браузера');
    }
    function copy(url) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(url).then(function () { flash('Ссылка скопирована'); }, function () { copyOld(url); });
      } else copyOld(url);
    }

    btn.addEventListener('click', function () {
      var p = P ? pack() : null;
      var url = window.location.origin + path + (P ? '?' + query(cur.date) : '');
      var text = hotelName + (p ? ' — ' + rub(p.price) + ', ' + note() : '');
      if (navigator.share) {
        navigator.share({ title: hotelName, text: text, url: url }).catch(function (err) {
          // закрытое окно «поделиться» — не ошибка, ссылку в буфер не подсовываем
          if (!err || err.name !== 'AbortError') copy(url);
        });
      } else copy(url);
    });
  })();

  if (buy && P) { paintTotal(); syncLead(); }
})();
===END===

Важно перед выкладкой: код написан вслепую и не запускался — доступа к проекту и базе из этой сессии не было.

- **Шестой файл.** В списке было пять файлов, но `price_block` и `offer_calendar` должны жить в `service.py`, поэтому я отдал его целиком шестым. Старые функции перенесены без изменений, кроме `search`: в неё добавлен параметр `tag=''` последним аргументом. Без этого файла `routes.py` упадёт.
- **`routes.py` написан без текста прежнего.** Угаданы объект `core.templating.templates`, имена шаблонов главной и каталога (`index.html`, `list.html`) и их контекст, определение сотрудника в `_b2b`, запись клика `/go` в `data/go_clicks.jsonl`. Все четыре шва перечислены в шапке файла — сверьте их до замены, иначе главная и каталог могут не открыться.
- **Схема `offers` неизвестна.** Имена колонок подбираются из коротких списков по `PRAGMA table_info`. Если обязательной колонки нет, блок цены покажет «цена по запросу», страница не упадёт. Принято, что `offers.price` — цена продажи туристу, а даты хранятся в ISO.
- **Каталог.** Плашка «снять фильтр» появится после добавления в шаблон каталога строки `{% include "_tags.html" %}` и подключения `/theme/card.css`, где лежат стили плашек. `tag_active` роут уже передаёт.
- **`/lead`.** Скрипт шлёт JSON, как в задании. Если обработчик принимает только форму и отвечает 415 или 422, те же поля уйдут обычной отправкой формы.
- **Теги** выводятся из фактов выгрузки (море до 300 м, питание AI, 5 звёзд, темы отзывов, оценка), отдельного поля тегов в данных я не видел.
- **Отступления от эталона:**
  - вместо «из Самары» везде «Вылет: Самара», чтобы не склонять город без словаря;
  - «только прямые рейсы» не пишу — в данных этого нет;
  - в PRICE добавлен ключ `cheaper` для строки «Есть дешевле на эту дату»;
  - переключатели лежат вторым JSON, `#price-calendar`.
