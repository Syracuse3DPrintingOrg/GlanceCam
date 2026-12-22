/* UIBroker 0.13.0: touch panel. Keeps each input.tp-range's fill (--tp-fill)
   at its value, on load and as it moves, including after the page's script
   sets .value and fires an input event. */
(function () {
  function fill(el) {
    var min = parseFloat(el.min || 0), max = parseFloat(el.max || 100), v = parseFloat(el.value);
    var pct = max > min ? ((v - min) / (max - min)) * 100 : 0;
    el.style.setProperty('--tp-fill', Math.max(0, Math.min(100, pct)) + '%');
  }
  function all() {
    var list = document.querySelectorAll('input.tp-range');
    for (var i = 0; i < list.length; i++) fill(list[i]);
  }
  document.addEventListener('input', function (e) {
    if (e.target && e.target.matches && e.target.matches('input.tp-range')) fill(e.target);
  });
  document.addEventListener('change', function (e) {
    if (e.target && e.target.matches && e.target.matches('input.tp-range')) fill(e.target);
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', all);
  else all();
  window.UIBroker = window.UIBroker || {};
  window.UIBroker.refreshRanges = all;
})();
