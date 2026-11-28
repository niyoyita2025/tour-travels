// Add-many-dates form on the booking calendar. It shows what will be created before the form is submitted.
// The server checks everything again; this only helps the administrator see the result.
(function () {
  'use strict';

  var form = document.getElementById('acal-form');
  if (!form) return;

  var start = form.querySelector('[name="start_date"]');
  var end = form.querySelector('[name="end_date"]');
  var seats = form.querySelector('[name="capacity"]');
  var summary = document.getElementById('acal-summary');
  var dayBoxes = Array.prototype.slice.call(form.querySelectorAll('[name="weekdays"]'));
  var timeBoxes = Array.prototype.slice.call(form.querySelectorAll('[name="start_times"]'));
  var MAX_DATES = 1000;

  function pad(n) { return (n < 10 ? '0' : '') + n; }

  function formatDate(d) {
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  function parseDate(value) {
    if (!value) return null;
    var parts = value.split('-');
    return new Date(Number(parts[0]), Number(parts[1]) - 1, Number(parts[2]));
  }

  function today() {
    var now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate());
  }

  function setRange(days) {
    var first = today();
    var last = new Date(first);
    last.setDate(last.getDate() + days - 1);
    start.value = formatDate(first);
    end.value = formatDate(last);
    update();
  }

  function setDays(which) {
    dayBoxes.forEach(function (box) {
      var day = Number(box.value); // 0 = Monday ... 6 = Sunday
      if (which === 'all') box.checked = true;
      else if (which === 'weekdays') box.checked = day <= 4;
      else if (which === 'weekend') box.checked = day >= 5;
    });
    update();
  }

  function describe() {
    var first = parseDate(start.value);
    var last = parseDate(end.value);
    var days = dayBoxes.filter(function (box) { return box.checked; }).map(function (box) { return Number(box.value); });
    var times = timeBoxes.filter(function (box) { return box.checked; }).length;

    if (!first || !last) return { ok: false, text: 'Choose the first and last dates.' };
    if (last < first) return { ok: false, text: 'The last date is before the first date.' };
    if (!days.length) return { ok: false, text: 'Choose at least one day of the week.' };
    if (!times) return { ok: false, text: 'Choose at least one start time.' };

    var matchingDays = 0;
    for (var d = new Date(first); d <= last; d.setDate(d.getDate() + 1)) {
      if (days.indexOf((d.getDay() + 6) % 7) !== -1) matchingDays += 1;
    }
    var total = matchingDays * times;
    if (total === 0) return { ok: false, text: 'No chosen day falls inside this range.' };
    if (total > MAX_DATES) {
      return { ok: false, text: 'That would add ' + total + ' dates. The limit is ' + MAX_DATES + ' at a time: use a shorter range or fewer start times.' };
    }
    var seatText = seats && seats.value ? ' with ' + seats.value + ' seats each' : '';
    return {
      ok: true,
      text: 'This adds ' + total + (total === 1 ? ' date' : ' dates') + ': ' + matchingDays +
        (matchingDays === 1 ? ' day' : ' days') + ' × ' + times + (times === 1 ? ' start time' : ' start times') + seatText + '.'
    };
  }

  function update() {
    var result = describe();
    summary.textContent = result.text;
    summary.setAttribute('data-state', result.ok ? 'ok' : 'warn');
  }

  form.addEventListener('change', update);
  form.addEventListener('input', update);

  Array.prototype.forEach.call(form.querySelectorAll('[data-range]'), function (button) {
    button.addEventListener('click', function () { setRange(Number(button.getAttribute('data-range'))); });
  });
  Array.prototype.forEach.call(form.querySelectorAll('[data-days]'), function (button) {
    button.addEventListener('click', function () { setDays(button.getAttribute('data-days')); });
  });

  update();
})();
