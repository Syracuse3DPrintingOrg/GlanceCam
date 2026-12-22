(function () {
  const { api, problem, h, show, busy, badge } = GC;
  const $ = (id) => document.getElementById(id);
  const form = $('commission-form');
  if (!form) return;
  const asked = new URLSearchParams(location.search);
  const status = $('search-status');
  const rows = new Map();   // host -> {tr, tick, name, address, maker}

  const profile = form.elements.profile_id;
  if (asked.get('profile')) profile.value = asked.get('profile');
  if (!profile.value) profile.selectedIndex = 0;
  const login = form.elements.login;
  function sync() {
    $('typed').hidden = login.value !== 'typed';
    const fixed = profile.selectedOptions[0].dataset.addressing === 'static';
    document.querySelectorAll('[data-new-address]').forEach((el) => { el.hidden = !fixed; });
    const count = [...rows.values()].filter((r) => r.tick.checked).length;
    $('go').textContent = count > 1 ? `Commission ${count} Cameras` : 'Commission';
  }
  form.addEventListener('change', sync);

  const STATES = { new: ['warning', 'No password'], ready: ['', 'Has a password'] };

  // One camera in the list. A second mention of the same address updates it.
  function put(d) {
    const old = rows.get(d.host);
    const [kind, words] = d.saved ? ['success', 'Saved'] : d.commissioned ? ['success', 'Commissioned']
      : STATES[d.state] || ['', 'Unknown'];
    const tick = h('input', { type: 'checkbox', checked: old ? old.tick.checked : !!d.tick, 'aria-label': `Commission ${d.address}` });
    const name = h('input', { value: old ? old.name.value : (d.name || ''), maxlength: 120, placeholder: 'Front door', 'aria-label': 'Name' });
    const address = h('input', { class: 'mono', value: old ? old.address.value : '', placeholder: 'Next free', inputmode: 'decimal', 'aria-label': 'New address' });
    const tr = h('tr', {},
      h('td', {}, tick), h('td', { class: 'mono' }, d.address, d.port ? h('div', { class: 'hint' }, 'Camera port') : null),
      h('td', {}, [d.maker, d.model].filter(Boolean).join(' ') || 'Unknown device',
        d.sharing > 1 ? h('div', { class: 'hint' }, `${d.sharing} cameras have this address. Connect one at a time.`) : null),
      h('td', {}, badge(kind, words)), h('td', {}, name), h('td', { 'data-new-address': true, hidden: true }, address));
    if (old) old.tr.replaceWith(tr); else $('pick').querySelector('tbody').append(tr);
    rows.set(d.host, { tr, tick, name, address, maker: d.maker || '' });
    $('pick').hidden = false;
    $('nothing').hidden = true;
    sync();
  }

  async function addOne(host, extra) {
    const r = await api('POST', '/api/service/assess', { host, ...extra });
    if (!r.ok) { status.textContent = problem(r, 'That address could not be asked.'); return; }
    if (!r.data.ports.length) { status.textContent = `Nothing answered at ${r.data.address}.`; return; }
    status.textContent = '';
    put({ ...r.data, tick: true, ...extra });
  }

  $('add-one').addEventListener('click', (e) => busy(e.target, 'Asking', async () => {
    if (!$('one-host').value.trim()) return;
    await addOne($('one-host').value.trim());
    $('one-host').value = '';
  }));
  $('one-host').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); $('add-one').click(); }
  });

  $('search').addEventListener('click', (e) => busy(e.target, 'Searching', async () => {
    try {
      const started = await api('POST', '/api/discovery/scan', {});
      if (!started.ok) throw new Error(problem(started, 'The search did not start.'));
      const found = await GC.follow(`/api/discovery/scan/${started.data.job_id}`, (job) => {
        const p = job.progress;
        status.textContent = p && p.total ? `Checked ${p.done} of ${p.total} addresses.` : 'Searching.';
      });
      const usable = found.cameras.filter((d) => d.kind === 'camera');
      const outside = found.cameras.filter((d) => d.kind === 'outside').length;
      usable.forEach((d) => put({ host: d.ip, address: d.ip, maker: d.brand, model: d.model || d.name,
        state: d.state, saved: d.cameras.length > 0, commissioned: !!d.commissioned, sharing: d.sharing,
        name: d.cameras.length ? d.cameras[0].name : '', tick: d.state === 'new' && d.sharing < 2 }));
      status.textContent = `Found ${usable.length} camera${usable.length === 1 ? '' : 's'}.`
        + (outside ? ` ${outside} more announced an address outside this network: use the camera port for ${outside > 1 ? 'those' : 'that'}.` : '');
      // Ask those that did not announce it whether they have a password yet.
      const quiet = usable.filter((d) => !d.state && !d.cameras.length && !d.commissioned);
      await Promise.all([0, 1, 2, 3].map(async () => {
        for (let d = quiet.shift(); d; d = quiet.shift()) {
          const r = await api('POST', '/api/service/assess', { host: d.ip, maker: d.brand });
          if (r.ok && r.data.ports.length) {
            put({ ...r.data, maker: r.data.maker || d.brand, model: r.data.model || d.model || d.name });
            if (r.data.state === 'new') rows.get(d.ip).tick.checked = true;
          }
        }
      }));
      sync();
    } catch (err) { status.textContent = err.message; }
  }));

  // ---- The run -------------------------------------------------------------

  const STEP = { done: ['success', 'Done'], failed: ['danger', 'Failed'], skipped: ['', 'Skipped'], running: ['info', 'Working'] };
  const RESULT = { Complete: 'success', Incomplete: 'warning', Failed: 'danger' };

  function draw(runs) {
    $('runs').replaceChildren(...runs.map((r) => h('div', { class: 'run' },
      h('div', { class: 'run-head' },
        h('strong', {}, r.name || [r.maker, r.model].filter(Boolean).join(' ') || r.address),
        h('span', { class: 'mono muted' }, r.address),
        r.result ? badge(RESULT[r.result], r.result) : badge('info', r.steps.length ? 'Working' : 'Waiting')),
      h('ul', { class: 'steps' }, r.steps.map((s) => h('li', {}, badge(...STEP[s.status]),
        h('span', {}, h('strong', {}, s.label), s.detail ? ` ${s.detail}` : '')))))));
  }

  async function watch(job) {
    $('progress').hidden = false;
    $('after').hidden = true;
    $('progress-title').textContent = 'Progress';
    $('progress').scrollIntoView({ block: 'start' });
    const done = await GC.follow(`/api/service/commission/${job}`, (j) => { if (Array.isArray(j.results)) draw(j.results); }, 900);
    draw(done);
    const good = done.filter((r) => r.result === 'Complete').length;
    $('progress-title').textContent = `${good} of ${done.length} complete`;
    $('after').hidden = false;
    GC.gridChanged();
    done.forEach((r) => { const row = rows.get(r.host); if (row && r.result === 'Complete') row.tick.checked = false; });
    sync();
  }

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    busy($('go'), 'Working', async () => {
      show($('commission-error'), '');
      const cameras = [...rows].filter(([, r]) => r.tick.checked).map(([host, r]) => ({
        host, name: r.name.value.trim(), address: r.address.value.trim(), maker: r.maker }));
      if (!cameras.length) { show($('commission-error'), 'Tick at least one camera.'); return; }
      const body = { profile_id: profile.value, cameras };
      if (login.value === 'factory') body.login = 'factory';
      else if (login.value === 'typed') Object.assign(body, { username: form.elements.username.value, password: form.elements.password.value });
      else body.credential_id = login.value;
      const r = await api('POST', '/api/service/commission', body);
      if (!r.ok) { show($('commission-error'), problem(r, 'Commissioning did not start.')); return; }
      try { await watch(r.data.job_id); } catch (err) { show($('commission-error'), err.message); }
    }).then(sync);
  });

  // Cameras on the camera port are listed without asking.
  api('GET', '/api/camera-port').then((r) => {
    const found = (r.ok && r.data.session && r.data.session.devices) || [];
    found.forEach((d) => addOne(d.alias, { maker: d.maker, port: true, commissioned: !!d.commissioned,
      tick: found.length === 1 && !d.commissioned }));
  });
  if (asked.get('host')) addOne(asked.get('host'), {});
  sync();
})();
