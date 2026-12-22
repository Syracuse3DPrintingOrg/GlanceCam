(function () {
  const { api, problem, h, badge, toast } = GC;
  const $ = (id) => document.getElementById(id);
  const RESULT = { Complete: 'success', 'No problems': 'success', Incomplete: 'warning', 'To check': 'warning', Failed: 'danger', Problems: 'danger' };
  const STEP = { done: ['success', 'Done'], failed: ['danger', 'Failed'], skipped: ['', 'Skipped'] };

  function row(e) {
    const device = [e.maker, e.model].filter(Boolean).join(' ');
    const lines = [e.name && device, e.serial && `Serial number ${e.serial}`, e.firmware && `Firmware ${e.firmware}`,
      e.mac, e.profile && `Profile ${e.profile}`, e.login && `Login ${e.login}`, e.viewer && `Viewer ${e.viewer}`];
    return h('tr', {},
      h('td', {}, GC.when(e.time)), h('td', {}, e.action),
      h('td', {}, h('strong', {}, e.name || device || 'Camera'), lines.filter(Boolean).map((t) => h('div', { class: 'hint' }, t))),
      h('td', { class: 'mono' }, e.address, e.previous_address ? h('div', { class: 'hint' }, `was ${e.previous_address}`) : null),
      h('td', {}, badge(RESULT[e.result], e.result), e.notes ? h('div', { class: 'hint' }, e.notes) : null,
        (e.steps || []).length ? h('details', { class: 'no-print' }, h('summary', {}, 'Steps'),
          h('ul', { class: 'steps' }, e.steps.map((s) => h('li', {}, badge(...(STEP[s.status] || ['', s.status])),
            h('span', {}, h('strong', {}, s.label), s.detail ? ` ${s.detail}` : ''))))) : null),
      h('td', { class: 'actions-cell' }, h('div', { class: 'actions' }, GC.confirmRemove('Remove Entry', async () => {
        const gone = await api('DELETE', `/api/service/log/${e.id}`);
        if (!gone.ok) toast(problem(gone, 'The entry was not removed.'));
        load();
      }))));
  }

  async function load() {
    const q = `?q=${encodeURIComponent($('filter').value)}`;
    const r = await api('GET', `/api/service/log${q}`);
    if (!r.ok) { toast(problem(r, 'The log could not be read.')); return; }
    $('export').href = `/api/service/log.csv${q}`;
    $('log').hidden = !r.data.length;
    $('no-log').hidden = !!r.data.length;
    $('log').querySelector('tbody').replaceChildren(...r.data.map(row));
  }

  let timer = 0;
  $('filter').addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(load, 250); });
  $('print').addEventListener('click', () => window.print());
  load();
})();
