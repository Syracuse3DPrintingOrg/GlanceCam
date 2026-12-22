/* UIBroker 0.13.0: theme and mode switching without a framework.

   Load it in <head> without defer, so the page is themed before first paint:
     <script src="/static/uibroker/theme-switcher.js"></script>
   It is a plain external file, so it runs under a strict CSP (script-src 'self').

   The server should still render <html data-theme data-mode> from the
   ui_theme and ui_mode cookies; this script then only keeps them in step.

   Controls it wires up, anywhere on the page:
     <select data-ui-theme></select>        filled with the theme list if empty
     <select data-ui-mode></select>         System, Light, Dark
     <input type="radio" name="ui_theme" value="clay" data-ui-theme>
     <button data-ui-mode-toggle>           flips between light and dark
     <select data-ui-finish></select>       Flat, Liquid Glass and the other finishes
                                            (needs finishes.css on the page)
   Script API: window.UIBroker.setTheme(id), .setMode(mode), .setFinish(id),
   .toggleMode(), .state(). Each change fires a "uibroker:change" event on
   document. */
(function () {
  'use strict';
  var THEMES = ["ink", "titanium", "carbon", "slate", "primer", "fjord", "spruce", "paper", "brass", "foundry", "ion", "helios", "phosphor", "monolith", "nord", "solarized", "tokyo-night", "one", "catppuccin", "rose-pine", "modern-minimal", "graphite", "amber-minimal", "astro-vista", "perpetuity", "bold-tech", "sunset-horizon", "starry-night", "doom-64", "jade", "teal"];
  var DEFAULT_THEME = 'ink';
  var MODES = ['system', 'light', 'dark'];
  var NAMES = {"ink": "Ink", "titanium": "Titanium", "carbon": "Carbon", "slate": "Slate", "primer": "Primer", "fjord": "Fjord", "spruce": "Spruce", "paper": "Paper", "brass": "Brass", "foundry": "Foundry", "ion": "Ion", "helios": "Helios", "phosphor": "Phosphor", "monolith": "Monolith", "nord": "Nord", "solarized": "Solarized", "tokyo-night": "Tokyo Night", "one": "One", "catppuccin": "Catppuccin", "rose-pine": "Ros\u00e9 Pine", "modern-minimal": "Modern Minimal", "graphite": "Graphite", "amber-minimal": "Amber Minimal", "astro-vista": "Astro Vista", "perpetuity": "Perpetuity", "bold-tech": "Bold Tech", "sunset-horizon": "Sunset Horizon", "starry-night": "Starry Night", "doom-64": "Doom 64", "jade": "Jade", "teal": "Teal"};
  var FINISHES = ["flat", "technical", "tactical", "glass", "glass-clear", "glass-sharp", "soft", "bold", "material"];
  var FINISH_NAMES = {"flat": "Flat", "technical": "Technical", "tactical": "Tactical HUD", "glass": "Liquid Glass", "glass-clear": "Liquid Glass Clear", "glass-sharp": "Liquid Glass Sharp", "soft": "Soft", "bold": "Bold", "material": "Material"};
  var DEFAULT_FINISH = 'flat';
  var root = document.documentElement;
  var media = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;

  // A sandboxed frame throws on document.cookie; the page still themes.
  function readCookie(name) {
    try {
      var m = document.cookie.match(new RegExp('(?:^|; )' + name + '=([^;]*)'));
      return m ? decodeURIComponent(m[1]) : null;
    } catch (e) { return null; }
  }

  function writeCookie(name, value) {
    var secure = location.protocol === 'https:' ? '; Secure' : '';
    try {
      document.cookie = name + '=' + encodeURIComponent(value) +
        '; Path=/; Max-Age=31536000; SameSite=Lax' + secure;
    } catch (e) { /* no cookies here: the choice lasts for this page */ }
  }

  function valid(list, value, fallback) {
    return list.indexOf(value) >= 0 ? value : fallback;
  }

  function resolved(mode) {
    if (mode === 'system') return media && media.matches ? 'dark' : 'light';
    return mode;
  }

  function apply(theme, mode, finish) {
    root.setAttribute('data-theme', theme);
    root.setAttribute('data-mode', mode);
    if (finish === undefined) finish = current.finish;
    if (finish && finish !== 'flat') root.setAttribute('data-finish', finish);
    else root.removeAttribute('data-finish');
    var dark = resolved(mode) === 'dark';
    root.classList.toggle('dark', dark);
    var scheme = document.querySelector('meta[name="color-scheme"]');
    if (scheme) scheme.setAttribute('content', mode === 'system' ? 'light dark' : mode);
    syncThemeColor();
    syncControls(theme, mode, finish);
  }

  function syncThemeColor() {
    if (!document.body) return;
    var metas = document.querySelectorAll('meta[name="theme-color"]');
    if (!metas.length) return;
    // Reading the computed colour forces the new style to resolve first.
    var colour = getComputedStyle(document.body).backgroundColor;
    for (var i = 0; i < metas.length; i++) {
      metas[i].removeAttribute('media');
      metas[i].setAttribute('content', colour);
    }
  }

  function syncControls(theme, mode, finish) {
    var els = document.querySelectorAll('[data-ui-theme]');
    for (var i = 0; i < els.length; i++) {
      if (els[i].type === 'radio') els[i].checked = els[i].value === theme;
      else els[i].value = theme;
    }
    els = document.querySelectorAll('[data-ui-mode]');
    for (i = 0; i < els.length; i++) {
      if (els[i].type === 'radio') els[i].checked = els[i].value === mode;
      else els[i].value = mode;
    }
    els = document.querySelectorAll('[data-ui-finish]');
    for (i = 0; i < els.length; i++) {
      if (els[i].type === 'radio') els[i].checked = els[i].value === finish;
      else els[i].value = finish;
    }
    els = document.querySelectorAll('[data-ui-mode-toggle]');
    for (i = 0; i < els.length; i++) {
      var next = resolved(mode) === 'dark' ? 'light' : 'dark';
      els[i].setAttribute('aria-label', 'Switch to ' + next + ' mode');
      els[i].setAttribute('title', 'Switch to ' + next + ' mode');
    }
  }

  // The chosen state, kept here because a view transition applies the
  // attributes a frame later and a second call must not read stale ones.
  var current = {
    theme: valid(THEMES, root.getAttribute('data-theme') || readCookie('ui_theme'), DEFAULT_THEME),
    mode: valid(MODES, root.getAttribute('data-mode') || readCookie('ui_mode'), 'system'),
    // An app may set its own finish on <html>; the reader's cookie wins over it.
    finish: valid(FINISHES, readCookie('ui_finish') || root.getAttribute('data-finish'), DEFAULT_FINISH)
  };

  function state() {
    return { theme: current.theme, mode: current.mode, finish: current.finish };
  }

  // A circular reveal from the pointer, as in the upstream dashboard. Skipped
  // when the browser lacks View Transitions or the reader asks for less motion.
  function transition(change, event) {
    var still = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (!document.startViewTransition || still || root.hasAttribute('data-ui-no-transition')) {
      change();
      return;
    }
    if (event && event.clientX !== undefined) {
      root.style.setProperty('--ui-reveal-x', event.clientX + 'px');
      root.style.setProperty('--ui-reveal-y', event.clientY + 'px');
    }
    var t = document.startViewTransition(change);
    // A second change before the first finishes skips the first; that is fine.
    if (t && t.ready) t.ready.catch(function () {});
    if (t && t.finished) t.finished.catch(function () {});
  }

  function set(theme, mode, event, finish) {
    theme = valid(THEMES, theme, DEFAULT_THEME);
    mode = valid(MODES, mode, 'system');
    finish = valid(FINISHES, finish === undefined ? current.finish : finish, DEFAULT_FINISH);
    var finishChanged = finish !== current.finish;
    current = { theme: theme, mode: mode, finish: finish };
    writeCookie('ui_theme', theme);
    writeCookie('ui_mode', mode);
    if (finishChanged) writeCookie('ui_finish', finish);
    transition(function () { apply(theme, mode, finish); }, event);
    document.dispatchEvent(new CustomEvent('uibroker:change', { detail: { theme: theme, mode: mode, finish: finish } }));
  }

  var api = {
    themes: THEMES.slice(),
    finishes: FINISHES.slice(),
    state: state,
    setFinish: function (finish, event) { var s = state(); set(s.theme, s.mode, event, finish); },
    setTheme: function (theme, event) { set(theme, state().mode, event); },
    setMode: function (mode, event) { set(state().theme, mode, event); },
    toggleMode: function (event) {
      var now = resolved(state().mode);
      set(state().theme, now === 'dark' ? 'light' : 'dark', event);
    }
  };
  window.UIBroker = api;

  // First paint: runs before <body> exists.
  var first = state();
  apply(first.theme, first.mode, first.finish);

  if (media && media.addEventListener) {
    media.addEventListener('change', function () {
      var s = state();
      if (s.mode === 'system') apply(s.theme, s.mode, s.finish);
    });
  }

  function fill(select) {
    if (select.tagName !== 'SELECT' || select.options.length) return;
    for (var i = 0; i < THEMES.length; i++) {
      var opt = document.createElement('option');
      opt.value = THEMES[i];
      opt.textContent = NAMES[THEMES[i]] || THEMES[i].replace(/-/g, ' ').replace(/\b\w/g, function (c) { return c.toUpperCase(); });
      select.appendChild(opt);
    }
  }

  function wire() {
    var selects = document.querySelectorAll('select[data-ui-theme]');
    for (var i = 0; i < selects.length; i++) fill(selects[i]);
    var modes = document.querySelectorAll('select[data-ui-mode]');
    for (i = 0; i < modes.length; i++) {
      if (!modes[i].options.length) {
        ['system', 'light', 'dark'].forEach(function (m) {
          var opt = document.createElement('option');
          opt.value = m;
          opt.textContent = m === 'system' ? 'Match device' : m.charAt(0).toUpperCase() + m.slice(1);
          modes[i].appendChild(opt);
        });
      }
    }
    var fins = document.querySelectorAll('select[data-ui-finish]');
    for (i = 0; i < fins.length; i++) {
      if (!fins[i].options.length) {
        for (var j = 0; j < FINISHES.length; j++) {
          var o = document.createElement('option');
          o.value = FINISHES[j];
          o.textContent = FINISH_NAMES[FINISHES[j]] || FINISHES[j];
          fins[i].appendChild(o);
        }
      }
    }
    document.addEventListener('change', function (e) {
      var t = e.target;
      if (t.hasAttribute && t.hasAttribute('data-ui-finish')) api.setFinish(t.value);
      else if (t.hasAttribute && t.hasAttribute('data-ui-theme')) api.setTheme(t.value);
      else if (t.hasAttribute && t.hasAttribute('data-ui-mode')) api.setMode(t.value);
    });
    document.addEventListener('click', function (e) {
      var b = e.target.closest && e.target.closest('[data-ui-mode-toggle]');
      if (b) {
        e.preventDefault();
        api.toggleMode(e);
      }
    });
    var s = state();
    apply(s.theme, s.mode, s.finish);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', wire);
  else wire();
})();
