/* UIBroker 0.13.0: the Web and Kiosk layout for a device panel.
   Load in <head> without defer, after theme-switcher.js, so the layout is set
   before the first paint. "web" is the full interface with the sidebar;
   "kiosk" is the large-target one for a wall panel or a tablet.

   The choice belongs to the device and the app, so it is kept in
   localStorage (ui_layout), not in a cookie. A link with ?layout=kiosk or
   ?layout=web sets it on that device. With no choice yet, a touch screen
   starts in kiosk.

   Controls: any element with data-ui-layout="web" or "kiosk" sets the layout
   when pressed and carries aria-pressed. The page hears "uibroker:layout" on
   document, with detail.layout. */
(function () {
  'use strict';
  var KEY = 'ui_layout';
  var LAYOUTS = ['web', 'kiosk'];
  var root = document.documentElement;

  function valid(v) { return LAYOUTS.indexOf(v) !== -1; }
  function stored() {
    try { return localStorage.getItem(KEY); } catch (e) { return null; }
  }
  function mark() {
    var els = document.querySelectorAll('[data-ui-layout]');
    for (var i = 0; i < els.length; i++) {
      els[i].setAttribute('aria-pressed', String(els[i].getAttribute('data-ui-layout') === root.dataset.layout));
    }
  }
  function set(layout, keep) {
    if (!valid(layout)) return;
    root.dataset.layout = layout;
    if (keep !== false) { try { localStorage.setItem(KEY, layout); } catch (e) { /* private mode */ } }
    mark();
    document.dispatchEvent(new CustomEvent('uibroker:layout', { detail: { layout: layout } }));
  }

  var asked = null;
  try { asked = new URLSearchParams(location.search).get('layout'); } catch (e) { /* old browser */ }
  var first = valid(asked) ? asked : stored();
  if (valid(asked)) { try { localStorage.setItem(KEY, asked); } catch (e) { /* private mode */ } }
  if (!valid(first)) {
    first = window.matchMedia && matchMedia('(pointer: coarse)').matches ? 'kiosk' : 'web';
  }
  root.dataset.layout = first;

  document.addEventListener('click', function (ev) {
    var el = ev.target.closest && ev.target.closest('[data-ui-layout]');
    if (el) set(el.getAttribute('data-ui-layout'));
  });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mark); else mark();

  window.UIBrokerLayout = { get: function () { return root.dataset.layout; }, set: set, layouts: LAYOUTS };
})();
