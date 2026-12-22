// Shared by every setup page: API calls, building elements, the toast, and
// reading a camera login out of a form. Text always goes in as text, since
// names and models come from devices on the network.
window.GC = (function () {
  async function api(method, path, body) {
    try {
      const resp = await fetch(path, {
        method,
        headers: body === undefined ? {} : { 'Content-Type': 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body),
      });
      const data = await resp.json().catch(() => null);
      if (resp.status === 401) {
        location.href = '/login?next=' + encodeURIComponent(location.pathname);
      }
      return { ok: resp.ok, status: resp.status, data };
    } catch (e) {
      return { ok: false, status: 0, data: null };
    }
  }

  // The reason a call failed, for the reader.
  function problem(result, fallback) {
    if (result.status === 0) return 'GlanceCam did not answer. Check the connection and try again.';
    const d = result.data;
    return (d && (d.detail || d.error)) || fallback;
  }

  // h('td', {class: 'mono'}, 'text', node, null)
  function h(tag, attrs, ...children) {
    const el = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === false || value == null) continue;
      if (key.startsWith('on')) el.addEventListener(key.slice(2), value);
      else el.setAttribute(key, value === true ? '' : value);
    }
    el.append(...children.flat().filter((c) => c != null && c !== false));
    return el;
  }

  let toastTimer = 0;
  function toast(text) {
    const el = document.getElementById('toast');
    if (!el) return;
    el.textContent = text;
    el.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
  }

  function show(el, text) {
    if (!el) return;
    el.textContent = text || '';
    el.hidden = !text;
  }

  // Run a button's work with the button off, so a second tap does nothing.
  async function busy(button, label, work) {
    if (button.disabled) return undefined;
    const before = button.textContent;
    button.disabled = true;
    button.textContent = label;
    try { return await work(); } finally {
      button.disabled = false;
      button.textContent = before;
    }
  }

  // What a login section asks for: a saved login, a typed one, or nothing.
  function login(form) {
    const saved = form.elements.credential_id;
    if (saved && saved.value) return { credential_id: saved.value };
    const out = {};
    if (form.elements.username && form.elements.username.value) out.username = form.elements.username.value;
    if (form.elements.password && form.elements.password.value) out.password = form.elements.password.value;
    return out;
  }

  // The typed fields only matter while no saved login is chosen.
  document.querySelectorAll('select[name="credential_id"]').forEach((select) => {
    const typed = select.form.querySelectorAll('[data-typed-login]');
    const sync = () => typed.forEach((el) => { el.hidden = !!select.value; });
    select.addEventListener('change', sync);
    sync();
  });

  // A picture that does not load leaves its frame empty, not a broken icon.
  function watchShot(img) {
    const done = (ok) => { img.classList.toggle('shot-missing', !ok); };
    img.addEventListener('load', () => done(true));
    img.addEventListener('error', () => done(false));
    if (img.complete && img.src) done(img.naturalWidth > 0);
  }
  document.querySelectorAll('img.shot').forEach(watchShot);

  // Tell a live view in another tab to look again now.
  function gridChanged() {
    try { localStorage.setItem('gc-layout-changed', String(Date.now())); } catch (e) { /* private mode */ }
  }

  const wait = (ms) => new Promise((resolve) => { setTimeout(resolve, ms); });

  // Follow a job until it ends. each(job) sees every state on the way. A few
  // missed answers are forgiven: Wi-Fi in a plant room is what it is.
  async function follow(path, each, every) {
    let misses = 0;
    for (;;) {
      const r = await api('GET', path);
      if (r.status === 0 && ++misses < 6) { await wait(1500); continue; }
      if (!r.ok) throw new Error(problem(r, 'The job stopped. Run it again.'));
      misses = 0;
      if (each) each(r.data);
      if (r.data.status === 'error') throw new Error(r.data.error || 'The job failed.');
      if (r.data.status === 'done') return r.data.results;
      await wait(every || 700);
    }
  }

  const badge = (kind, text) => h('span', { class: `badge${kind ? ` badge-${kind}` : ''}` }, text);

  // A remove button that asks first, as details.confirm does everywhere.
  const confirmRemove = (label, run) => h('details', { class: 'confirm' },
    h('summary', { class: 'btn btn-sm btn-ghost' }, 'Remove'),
    h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: run }, label));

  const when = (iso) => {
    const at = new Date(iso);
    return Number.isNaN(at.getTime()) ? '' : at.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
  };

  const out = document.getElementById('sign-out');
  if (out) out.addEventListener('click', async () => { await api('POST', '/api/logout'); location.href = '/'; });

  return { api, problem, h, toast, show, busy, login, watchShot, gridChanged, wait, follow, badge, confirmRemove, when };
})();
