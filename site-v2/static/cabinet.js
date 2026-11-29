/* Кабинеты и страницы услуг. Без библиотек и без запросов в сеть.
   Без этого скрипта всё работает: формы обычные, ссылку можно выделить и скопировать руками. */
(function () {
  'use strict';

  function each(selector, fn) {
    Array.prototype.forEach.call(document.querySelectorAll(selector), fn);
  }

  function say(text) {
    each('[data-copy-status]', function (el) { el.textContent = text; });
  }

  function init() {
    /* «Сохранить ссылку»: копируем личную ссылку в буфер обмена */
    each('[data-copy]', function (btn) {
      var input = document.getElementById(btn.getAttribute('data-copy'));
      if (!input) { return; }
      btn.hidden = false;
      btn.addEventListener('click', function () {
        function done() { say('Ссылка скопирована. Вставьте её в заметки или отправьте себе в мессенджер.'); }
        function fallback() {
          input.focus();
          input.select();
          try {
            if (document.execCommand('copy')) { done(); return; }
          } catch (e) {}
          say('Не получилось скопировать автоматически. Ссылка выделена — скопируйте её вручную.');
        }
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(input.value).then(done, fallback);
        } else {
          fallback();
        }
      });
    });

    /* «Отправить себе»: системное окно «Поделиться», если оно есть на устройстве */
    each('[data-share]', function (btn) {
      var input = document.getElementById(btn.getAttribute('data-share'));
      if (!input || !navigator.share) { return; }
      btn.hidden = false;
      btn.addEventListener('click', function () {
        navigator.share({ title: 'Мои заявки', url: input.value }).catch(function () {});
      });
    });

    /* Счётчик символов под полем сообщения */
    each('textarea[data-count]', function (area) {
      var max = parseInt(area.getAttribute('maxlength'), 10);
      if (!max) { return; }
      var note = document.createElement('div');
      note.className = 'cab-count';
      area.parentNode.appendChild(note);
      function update() { note.textContent = area.value.length + ' из ' + max; }
      area.addEventListener('input', update);
      update();
    });

    /* Дата окончания не раньше даты начала */
    each('input[name="date_from"]', function (from) {
      var to = from.form && from.form.elements.date_to;
      if (!to) { return; }
      from.addEventListener('change', function () {
        if (from.value) { to.min = from.value; }
      });
    });

    /* Сотрудник: переспрашиваем перед отменой заявки — турист сразу увидит новый статус */
    each('form.cab-leadform', function (form) {
      form.addEventListener('submit', function (event) {
        var select = form.elements.status;
        if (select && select.value === 'cancelled' && form.getAttribute('data-current') !== 'cancelled') {
          var ok = window.confirm('Отменить заявку № ' + form.getAttribute('data-lead-id') +
            '? Клиент увидит статус «Отменена» в своём кабинете.');
          if (!ok) { event.preventDefault(); }
        }
      });
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
