// Destination page behaviour. The page works without it; this adds the sticky-bar title, the active
// section tab, "Read more", the Save button (kept in this browser only) and the questions box.
(function () {
  'use strict';

  // Sticky section bar: show the title once the bar is stuck, and mark the section in view.
  var bar = document.getElementById('attrBar');
  if (bar) {
    var tabs = Array.prototype.slice.call(bar.querySelectorAll('.attr-tabs a'));
    var sections = tabs.map(function (a) { return document.querySelector(a.getAttribute('href')); });
    var onScroll = function () {
      bar.classList.toggle('is-stuck', bar.getBoundingClientRect().top <= 80);
      var current = 0;
      sections.forEach(function (section, i) {
        if (section && section.getBoundingClientRect().top < 170) current = i;
      });
      tabs.forEach(function (a, i) { a.classList.toggle('is-active', i === current); });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  // Other places for the same visit: each one switched on is added to every booking link on the page.
  var extras = document.querySelector('[data-extras]');
  if (extras) {
    extras.hidden = false;
    var max = Number(extras.getAttribute('data-max'));
    var note = extras.querySelector('[data-extras-note]');
    var places = Array.prototype.slice.call(extras.querySelectorAll('[data-place]'));
    var links = Array.prototype.slice.call(document.querySelectorAll('[data-book]'));
    var refresh = function () {
      var on = places.filter(function (b) { return b.getAttribute('aria-pressed') === 'true'; });
      places.forEach(function (b) { b.disabled = on.length >= max && on.indexOf(b) === -1; });
      links.forEach(function (link) {
        var url = new URL(link.href);
        url.searchParams.delete('extra_places');
        on.forEach(function (b) { url.searchParams.append('extra_places', b.getAttribute('data-place')); });
        link.href = url.toString();
      });
      note.textContent = on.length
        ? 'Added: ' + on.map(function (b) { return b.textContent; }).join(', ') + '. Now pick an hour below.' : '';
    };
    places.forEach(function (button) {
      button.addEventListener('click', function () {
        button.setAttribute('aria-pressed', button.getAttribute('aria-pressed') === 'true' ? 'false' : 'true');
        refresh();
      });
    });
    refresh();
  }

  // Booking calendar: one month at a time; picking a date shows that date's hours below it.
  var cal = document.querySelector('[data-book-cal]');
  if (cal) {
    var months = Array.prototype.slice.call(cal.querySelectorAll('[data-cal-month]'));
    var picks = Array.prototype.slice.call(cal.querySelectorAll('[data-pick]'));
    var days = Array.prototype.slice.call(document.querySelectorAll('[data-day]'));
    var showMonth = function (index) {
      months.forEach(function (month, i) {
        month.hidden = i !== index;
        month.querySelector('[data-cal-prev]').disabled = i === 0;
        month.querySelector('[data-cal-next]').disabled = i === months.length - 1;
      });
    };
    var pick = function (iso) {
      days.forEach(function (day) { day.hidden = day.getAttribute('data-day') !== iso; });
      picks.forEach(function (link) {
        var on = link.getAttribute('data-pick') === iso;
        link.classList.toggle('is-selected', on);
        link.setAttribute('aria-current', on ? 'date' : 'false');
      });
    };
    document.querySelector('[data-hour-days]').classList.add('is-picked');
    months.forEach(function (month, i) {
      month.querySelector('[data-cal-prev]').addEventListener('click', function () { showMonth(i - 1); });
      month.querySelector('[data-cal-next]').addEventListener('click', function () { showMonth(i + 1); });
    });
    picks.forEach(function (link) {
      link.addEventListener('click', function (event) {
        event.preventDefault();
        pick(link.getAttribute('data-pick'));
        var hours = document.querySelector('[data-hour-days]');
        if (hours.getBoundingClientRect().top > window.innerHeight - 120) {
          hours.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
      });
    });
    if (picks.length) {
      var first = picks[0];
      showMonth(months.indexOf(first.closest('[data-cal-month]')));
      pick(first.getAttribute('data-pick'));
    } else {
      showMonth(0);
    }
  }

  // Long texts (the description and each review): show a few lines, then "Read more".
  Array.prototype.forEach.call(document.querySelectorAll('[data-clamp]'), function (text) {
    var more = text.nextElementSibling;
    if (!more || !more.hasAttribute('data-more')) return;
    var label = more.textContent;
    text.classList.add('is-clamped');
    if (text.scrollHeight > text.clientHeight + 4) {
      more.hidden = false;
      more.addEventListener('click', function () {
        var closed = text.classList.toggle('is-clamped');
        more.textContent = closed ? label : 'Read less';
      });
    } else {
      text.classList.remove('is-clamped');
    }
  });

  // "About your guide": the arrows scroll the row of review cards.
  var rail = document.querySelector('[data-rail]');
  if (rail) {
    var prev = document.querySelector('[data-rail-prev]');
    var next = document.querySelector('[data-rail-next]');
    var step = function () { return Math.max(rail.clientWidth * 0.8, 240); };
    var update = function () {
      prev.hidden = rail.scrollLeft < 8;
      next.hidden = rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 8;
    };
    prev.addEventListener('click', function () { rail.scrollBy({ left: -step(), behavior: 'smooth' }); });
    next.addEventListener('click', function () { rail.scrollBy({ left: step(), behavior: 'smooth' }); });
    rail.addEventListener('scroll', update, { passive: true });
    window.addEventListener('resize', update);
    update();
  }

  // Save: remembered in this browser only.
  var save = document.querySelector('[data-save]');
  if (save) {
    var key = 'er-saved-destinations';
    var read = function () {
      try { return JSON.parse(localStorage.getItem(key) || '[]'); } catch (e) { return []; }
    };
    var slug = save.getAttribute('data-save');
    var paint = function (saved) {
      save.setAttribute('aria-pressed', saved ? 'true' : 'false');
      save.querySelector('[data-save-label]').textContent = saved ? 'Saved' : 'Save';
      save.querySelector('[aria-hidden]').textContent = saved ? '♥' : '♡';
    };
    paint(read().indexOf(slug) !== -1);
    save.addEventListener('click', function () {
      var list = read();
      var at = list.indexOf(slug);
      if (at === -1) { list.push(slug); } else { list.splice(at, 1); }
      try { localStorage.setItem(key, JSON.stringify(list)); } catch (e) { /* storage blocked */ }
      paint(at === -1);
    });
  }

  // Questions box: hands the question to the site's travel assistant, when it is switched on.
  var ask = document.querySelector('[data-ask]');
  var assistant = document.getElementById('assistant');
  if (ask && assistant) {
    ask.hidden = false;
    var send = function (question) {
      var panel = document.getElementById('assistantPanel');
      var toggle = document.getElementById('assistantToggle');
      var input = document.getElementById('assistantInput');
      var form = document.getElementById('assistantForm');
      if (!input || !form || !question) return;
      if (panel && panel.hidden && toggle) toggle.click();
      input.value = question;
      if (form.requestSubmit) { form.requestSubmit(); } else { form.dispatchEvent(new Event('submit', { cancelable: true })); }
    };
    ask.querySelectorAll('[data-question]').forEach(function (button) {
      button.addEventListener('click', function () { send(button.getAttribute('data-question')); });
    });
    var askForm = ask.querySelector('[data-ask-form]');
    askForm.addEventListener('submit', function (event) {
      event.preventDefault();
      var field = askForm.querySelector('input');
      send(field.value.trim());
      field.value = '';
    });
  }
})();
