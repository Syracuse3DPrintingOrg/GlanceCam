(function () {
  const { api, problem, h, show, busy, toast } = GC;
  const $ = (id) => document.getElementById(id);
  const connection = (n) => (n.connected ? `This device${n.interface ? ` (${n.interface})` : ''}` : 'Through the router');

  async function load() {
    const r = await api('GET', '/api/networks');
    if (!r.ok) { toast(problem(r, 'The networks could not be read.')); return; }
    $('networks').hidden = !r.data.length;
    $('no-networks').hidden = !!r.data.length;
    $('networks').querySelector('tbody').replaceChildren(...r.data.map((n) => h('tr', {},
      h('td', {}, h('input', { type: 'checkbox', checked: n.search, 'aria-label': `Search ${n.cidr}`,
        onchange: (e) => change(n.cidr, { search: e.target.checked }) })),
      h('td', { class: 'mono' }, n.cidr),
      h('td', {}, h('input', { value: n.name, maxlength: 80, 'aria-label': `Name of ${n.cidr}`,
        onchange: (e) => change(n.cidr, { name: e.target.value }) })),
      h('td', {}, connection(n)),
      h('td', {}, String(n.cameras)),
      h('td', { class: 'actions-cell' }, n.connected ? null : h('div', { class: 'actions' },
        GC.confirmRemove('Remove Network', async () => {
          const gone = await api('DELETE', `/api/networks?cidr=${encodeURIComponent(n.cidr)}`);
          if (!gone.ok) toast(problem(gone, 'The network was not removed.'));
          load();
        }))))));
  }

  async function change(cidr, body) {
    const r = await api('PATCH', '/api/networks', { cidr, ...body });
    if (!r.ok) { toast(problem(r, 'The network was not changed.')); load(); }
  }

  async function add(cidr, name) {
    const r = await api('POST', '/api/networks', { cidr, name });
    if (r.ok) load();
    return r;
  }

  $('add-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const form = e.target;
    busy(form.querySelector('[type=submit]'), 'Adding', async () => {
      const r = await add(form.elements.cidr.value, form.elements.name.value);
      show($('add-error'), r.ok ? '' : problem(r, 'The network was not added.'));
      if (r.ok) form.reset();
    });
  });

  $('find').addEventListener('click', (e) => busy(e.target, 'Finding', async () => {
    const status = $('find-status');
    $('found').hidden = true;
    status.textContent = 'Asking.';
    try {
      const started = await api('POST', '/api/networks/find');
      if (!started.ok && !(started.data && started.data.job_id)) throw new Error(problem(started, 'The search did not start.'));
      const got = await GC.follow(`/api/networks/find/${started.data.job_id}`, (job) => {
        const p = job.progress;
        if (p && p.total) status.textContent = `Asked ${p.done} of ${p.total} addresses.`;
      });
      const found = got.found;
      status.textContent = found.length
        ? `Found ${found.length} more network${found.length > 1 ? 's' : ''}.`
        : 'No other networks answered. A network that is closed off from this one does not.';
      $('found').hidden = !found.length;
      $('found').querySelector('tbody').replaceChildren(...found.map((cidr) => h('tr', {},
        h('td', { class: 'mono' }, cidr),
        h('td', { class: 'actions-cell' }, h('div', { class: 'actions' }, h('button', {
          class: 'btn btn-sm', type: 'button', onclick: async (ev) => {
            const row = ev.target.closest('tr');
            const r = await add(cidr, '');
            if (r.ok) row.remove(); else toast(problem(r, 'The network was not added.'));
          } }, 'Add'))))));
    } catch (err) { status.textContent = err.message; }
  }));

  load();
})();
