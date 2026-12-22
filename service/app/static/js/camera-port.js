(function () {
  const { api, problem, h, show, busy, badge } = GC;
  const $ = (id) => document.getElementById(id);
  let drawn = '';

  const STATE = {
    waiting: 'Waiting for a cable. Plug the camera in and switch it on.',
    checking: 'Making sure this is a camera and not a network.',
    ready: 'Ready.',
  };

  function portRow(p, here) {
    const used = p.network ? `A network (${p.addresses.join(', ') || 'no address'})` : 'Nothing';
    const start = (force) => async (e) => {
      await busy(e.target, 'Starting', async () => {
        const r = await api('POST', '/api/camera-port/start', { port: p.name, force });
        show($('port-error'), r.ok ? '' : problem(r, 'The port was not set aside.'));
      });
      load();
    };
    let action;
    if (here) action = h('span', { class: 'hint' }, 'You are connected through this port. Use this device\'s own screen or another connection.');
    else if (p.network) {
      action = h('details', { class: 'confirm' }, h('summary', { class: 'btn btn-sm' }, 'Use for Camera'),
        h('button', { class: 'btn btn-sm btn-danger', type: 'button', onclick: start(true) }, 'Disconnect Network'));
    } else action = h('button', { class: 'btn btn-sm', type: 'button', onclick: start(false) }, 'Use for Camera');
    return h('tr', {},
      h('td', {}, p.label, h('div', { class: 'hint mono' }, p.name)),
      h('td', {}, p.cable ? 'Connected' : 'None'),
      h('td', {}, used, p.only_network ? h('div', { class: 'hint' }, 'The only connection of this device. Everything on it that needs the network stops until the port is given back.') : null),
      h('td', { class: 'actions-cell' }, h('div', { class: 'actions' }, action)));
  }

  function deviceRow(d) {
    const title = [d.maker, d.hostname].filter(Boolean).join(' ') || 'Unknown device';
    const open = h('button', { class: 'btn btn-sm btn-ghost', type: 'button', onclick: async (e) => {
      const tab = window.open('', '_blank');
      const r = await busy(e.target, 'Opening', () => api('POST', '/api/camera-port/page', { host: d.alias }));
      if (r && r.ok && tab) tab.location = r.data.url; else if (tab) tab.close();
      show($('port-error'), !r || r.ok ? '' : problem(r, 'The camera\'s page could not be opened.'));
    } }, 'Web Page');
    return h('tr', {},
      h('td', { class: 'mono' }, d.ip, h('div', { class: 'hint' }, d.dhcp ? 'Given by this device' : 'Set in the camera')),
      h('td', {}, title), h('td', { class: 'mono' }, d.mac),
      h('td', {}, d.commissioned ? badge('success', 'Commissioned') : d.online ? badge('info', 'Connected') : badge('', 'Quiet')),
      h('td', { class: 'actions-cell' }, h('div', { class: 'actions' },
        h('a', { class: 'btn btn-sm', href: `/commissioning?host=${d.alias}` }, 'Commission'),
        h('a', { class: 'btn btn-sm', href: `/diagnostics?host=${d.alias}` }, 'Diagnose'), open)));
  }

  function draw(data) {
    const s = data.session;
    $('unavailable').hidden = data.available;
    $('choose').hidden = !data.available || !!s;
    $('session').hidden = !s;
    $('session-actions').hidden = !s;
    if (data.error) show($('port-error'), data.error);
    if (!s) {
      $('ports').querySelector('tbody').replaceChildren(...data.ports.map((p) => portRow(p, p.name === data.here)));
      $('ports').closest('.table-wrap').hidden = !data.ports.length;
      $('no-ports').hidden = !!data.ports.length;
      $('devices').hidden = true;
      return;
    }
    $('session-title').textContent = s.label;
    const found = s.devices || [];
    $('session-state').textContent = s.state === 'failed' ? s.error
      : s.state === 'ready' && !found.length ? 'Ready. Looking for the camera, which can take a minute to start.' : STATE[s.state];
    const link = s.link || {};
    $('session-cable').textContent = !link.cable ? 'Not connected'
      : [link.speed ? `${link.speed} Mb/s` : 'Connected', link.duplex ? `${link.duplex} duplex` : ''].filter(Boolean).join(', ');
    $('give-back').textContent = s.state === 'failed' ? 'Choose Again' : 'Give Port Back';
    $('search-again').hidden = s.state !== 'ready';
    $('devices').hidden = !found.length;
    $('devices').querySelector('tbody').replaceChildren(...found.map(deviceRow));
  }

  async function load() {
    const r = await api('GET', '/api/camera-port');
    if (!r.ok) return;
    // Redrawn only when something changed, so an open button stays open.
    const text = JSON.stringify(r.data);
    if (text !== drawn) { drawn = text; draw(r.data); }
  }

  $('give-back').addEventListener('click', async (e) => {
    const r = await busy(e.target, 'Giving back', () => api('POST', '/api/camera-port/stop'));
    show($('port-error'), !r || r.ok ? '' : problem(r, 'The port was not given back.'));
    drawn = '';
    load();
  });
  $('search-again').addEventListener('click', (e) => busy(e.target, 'Searching', async () => {
    const r = await api('POST', '/api/camera-port/search');
    show($('port-error'), r.ok ? '' : problem(r, 'The search did not start.'));
    await GC.wait(4000);
    load();
  }));

  load();
  setInterval(() => { if (!document.hidden) load(); }, 2500);
})();
