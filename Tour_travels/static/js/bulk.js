// Delete tools above a list (templates/_bulk_bar.html): select all, select the newest N, count, enable Delete.
(function () {
  var form = document.querySelector('[data-bulk]');
  if (!form) return;
  var all = form.querySelector('[data-bulk-all]');
  var count = form.querySelector('[data-bulk-count]');
  var del = form.querySelector('[data-bulk-delete]');
  var nInput = form.querySelector('[data-bulk-n]');
  var first = form.querySelector('[data-bulk-first-value]');
  var noun = form.getAttribute('data-noun');
  var boxes = function () { return Array.prototype.slice.call(document.querySelectorAll('[data-bulk-item]')); };

  function update() {
    var list = boxes();
    var ticked = list.filter(function (b) { return b.checked; }).length;
    var n = parseInt(first.value, 10) || 0;
    var chosen = n > list.length ? n : ticked;
    count.textContent = chosen + ' selected' + (n > list.length ? ' (newest ' + n + ', across pages)' : '');
    del.disabled = chosen === 0;
    del.textContent = chosen ? '🗑 Delete ' + chosen + ' ' + noun : '🗑 Delete selected';
    all.checked = list.length > 0 && ticked === list.length;
    all.indeterminate = ticked > 0 && ticked < list.length;
    list.forEach(function (b) { b.closest('[data-bulk-row]') && b.closest('[data-bulk-row]').classList.toggle('is-picked', b.checked); });
  }

  all.addEventListener('change', function () {
    first.value = '';
    boxes().forEach(function (b) { b.checked = all.checked; });
    update();
  });
  form.querySelector('[data-bulk-take]').addEventListener('click', function () {
    var n = Math.max(0, parseInt(nInput.value, 10) || 0);
    var list = boxes();
    list.forEach(function (b, i) { b.checked = i < n; });
    first.value = n > list.length ? String(n) : '';   // more than this page: the server takes the newest n
    update();
  });
  nInput.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') { e.preventDefault(); form.querySelector('[data-bulk-take]').click(); }
  });
  document.addEventListener('change', function (e) {
    if (e.target.hasAttribute && e.target.hasAttribute('data-bulk-item')) { first.value = ''; update(); }
  });
  form.addEventListener('submit', function (e) {
    var button = e.submitter;
    if (button && button.value === 'selected') {
      var label = del.textContent.replace('🗑 ', '');
      if (!confirm(label + '? This cannot be undone.')) e.preventDefault();
    }
  });
  update();
})();
