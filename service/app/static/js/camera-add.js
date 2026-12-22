// Camera setup. Three ways in (a network search, a stream address, Home
// Assistant) end in the same table: each picture with a name and what to use it
// as, a new camera or the replacement for a saved one.
(function () {
  const { api, problem, h, show, busy, login, badge } = GC;
  const page = document.getElementById('add-page');
  const replaceId = page.dataset.replace;
  const $ = (id) => document.getElementById(id);
  let saved = [];
  const loaded = api('GET', '/api/cameras').then((r) => { saved = r.ok && Array.isArray(r.data) ? r.data : []; });

  // ---- The "use as" table --------------------------------------------------

  let rows = [];

  function useAs(first) {
    const select = h('select', { 'aria-label': 'Use as' },
      h('option', { value: 'new' }, 'New camera'),
      h('option', { value: '' }, 'Not used'),
      saved.length ? h('optgroup', { label: 'Replace' },
        saved.map((c) => h('option', { value: c.id }, c.name))) : null);
    select.value = replaceId ? (first ? replaceId : '') : 'new';
    return select;
  }

  // items: [{camera, detail, known, picture}]; picture(img) starts loading one.
  function listChannels(title, items) {
    $('channels-title').textContent = title;
    show($('save-error'), '');
    let firstFree = items.findIndex((i) => !i.known);
    if (firstFree < 0) firstFree = 0;
    rows = items.map((item, index) => {
      const img = h('img', { class: 'shot', alt: '' });
      GC.watchShot(img);
      const select = useAs(index === firstFree);
      if (item.known && !replaceId) select.value = '';
      const name = h('input', { value: item.camera.name || '', maxlength: 120, 'aria-label': 'Name' });
      // A replacement keeps the saved camera's name unless a new one is typed.
      const suggested = name.value;
      const rename = () => {
        const target = saved.find((c) => c.id === select.value);
        if (name.value === suggested || saved.some((c) => c.name === name.value)) name.value = target ? target.name : suggested;
        name.disabled = !select.value;
      };
      select.addEventListener('change', rename);
      rename();
      const tr = h('tr', {}, h('td', {}, img), h('td', {}, name),
        h('td', {}, item.detail || '-', item.known ? [' ', h('span', { class: 'badge badge-info' }, 'Saved')] : null),
        h('td', {}, select));
      item.picture(img);
      return { tr, name, select, item };
    });
    $('channels').querySelector('tbody').replaceChildren(...rows.map((r) => r.tr));
    $('channels').hidden = false;
    // Saving is the main action from here on.
    page.querySelectorAll('#search-form .btn-primary').forEach((b) => b.classList.remove('btn-primary'));
    $('channels').scrollIntoView({ block: 'nearest' });
  }

  async function saveChannels(extra) {
    show($('save-error'), '');
    const wanted = rows.filter((r) => r.select.value);
    if (!wanted.length) { show($('save-error'), 'Choose what to use at least one camera as.'); return; }
    const targets = wanted.map((r) => r.select.value).filter((v) => v !== 'new');
    if (new Set(targets).size !== targets.length) {
      show($('save-error'), 'Two cameras are set to replace the same one.');
      return;
    }
    if (wanted.some((r) => !r.name.value.trim())) { show($('save-error'), 'Every camera needs a name.'); return; }
    for (const row of wanted) {
      const body = { ...row.item.camera, ...extra(), name: row.name.value.trim() };
      const target = row.select.value;
      const r = await api('POST', target === 'new' ? '/api/cameras' : `/api/cameras/${target}/replace`, body);
      if (!r.ok) {
        // Those already saved stay saved; leave only the rest to try again.
        show($('save-error'), `${row.name.value.trim()}: ${problem(r, 'the camera was not saved.')}`);
        return;
      }
      row.select.value = '';
      GC.gridChanged();
    }
    location.href = '/cameras';
  }

  // Load a picture through the server, which holds the login.
  function preview(img, tries, extra) {
    (async () => {
      for (const url of tries.filter(Boolean)) {
        const resp = await fetch('/api/discovery/preview', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ url, ...extra }),
        }).catch(() => null);
        if (resp && resp.ok && (resp.headers.get('content-type') || '').startsWith('image/')) {
          img.src = URL.createObjectURL(await resp.blob());
          return;
        }
      }
      img.classList.add('shot-missing');
    })();
  }

  // ---- Network search ------------------------------------------------------

  function setupNetwork() {
    const search = $('search-form');
    const connect = $('connect-form');
    const status = $('search-status');
    let hint = '';
    let known = '';  // the service log entry whose login fits this camera
    let connectedLogin = {};
    let lastJob = '';

    api('GET', '/api/discovery/scan/default').then((r) => {
      if (!r.ok || !r.data) return;
      if (!search.elements.cidr.value) search.elements.cidr.value = r.data.dockerish ? '' : r.data.cidr;
      if (r.data.dockerish) status.textContent = 'Enter your network\'s range, for example 192.168.1.0/24.';
    });

    search.addEventListener('submit', (e) => {
      e.preventDefault();
      busy(search.querySelector('button'), 'Searching', async () => {
        show($('search-error'), '');
        $('no-results').hidden = true;
        status.textContent = 'Searching.';
        try {
          const started = await api('POST', '/api/discovery/scan', { cidr: search.elements.cidr.value });
          if (!started.ok) throw new Error(problem(started, 'The search did not start.'));
          lastJob = started.data.job_id;
          const found = await GC.follow(`/api/discovery/scan/${lastJob}`, (job) => {
            const p = job.progress;
            if (p && p.total) status.textContent = `Checked ${p.done} of ${p.total} addresses.`;
          });
          status.textContent = `Checked ${found.scanned} addresses.`;
          list(found.cameras);
        } catch (err) {
          status.textContent = '';
          show($('search-error'), err.message);
        }
      });
    });

    const names = (cams) => cams.map((c) => c.name).join(', ');

    function deviceRow(d) {
      const guess = d.brand_hint ? d.brand_hint[0].toUpperCase() + d.brand_hint.slice(1) : '';
      const title = [...new Set([d.brand || guess, d.name || d.model])].filter(Boolean).join(' ') || 'Unknown device';
      const choose = (label, primary) => h('button', {
        class: `btn btn-sm${primary ? '' : ' btn-ghost'}`, type: 'button', onclick: () => pick(d, title),
      }, label);
      let state; let note = ''; const actions = [];
      if (d.kind === 'outside') {
        state = badge('warning', 'Not reachable');
        note = `Set to an address outside this network.${d.sharing > 1 ? ` ${d.sharing} cameras have this address.` : ''}`
          + ' Plug it into the camera port to set it up.';
        actions.push(h('a', { class: 'btn btn-sm', href: '/camera-port' }, 'Camera Port'));
      } else if (d.moved.length) {
        state = badge('warning', 'Moved');
        note = `${names(d.moved)} was at another address.`;
        d.moved.forEach((cam) => actions.push(h('button', {
          class: 'btn btn-sm', type: 'button', onclick: (e) => follow(e.target, cam, d.ip),
        }, d.moved.length > 1 ? `Update ${cam.name}` : 'Update Address')));
      } else if (d.cameras.length) {
        state = badge('success', 'Saved');
        note = names(d.cameras);
        actions.push(choose('Set Up Again'));
      } else if (d.state === 'new') {
        state = badge('warning', 'No password');
        note = d.sharing > 1 ? `${d.sharing} cameras have this address. Connect one at a time.`
          : 'This camera is new and waits for its first password.';
        actions.push(h('a', { class: 'btn btn-sm', href: `/commissioning?host=${d.ip}` }, 'Commission'));
      } else if (d.commissioned) {
        state = badge('success', 'Commissioned');
        note = d.commissioned.name || 'Set up here before. Its login is known.';
        actions.push(h('button', { class: 'btn btn-sm', type: 'button', onclick: () => {
          pick(d, d.commissioned.name || title); known = d.commissioned.id; connect.requestSubmit();
        } }, 'Add'));
      } else if (d.kind === 'nostream') {
        state = badge('', 'No stream');
        note = 'This camera offers no stream on the network. Turn on RTSP or ONVIF in its own app if it has them.';
        actions.push(choose('Try Anyway'));
      } else {
        state = d.kind === 'possible' ? badge('', 'Possible') : badge('info', 'New');
        if (d.replaced.length) note = `At the address ${names(d.replaced)} used.`;
        actions.push(choose('Set Up', true));
      }
      return h('tr', {},
        h('td', { class: 'mono' }, d.ip),
        h('td', {}, title, note ? h('div', { class: 'hint' }, note) : null),
        h('td', {}, state),
        h('td', { class: 'actions-cell' }, h('div', { class: 'actions' }, actions)));
    }

    function list(devices) {
      const order = { camera: 0, possible: 1, nostream: 2, outside: 3 };
      const sorted = [...devices].sort((a, b) => order[a.kind] - order[b.kind]);
      $('results').querySelector('tbody').replaceChildren(...sorted.map(deviceRow));
      $('results').hidden = !sorted.length;
      $('no-results').hidden = !!sorted.length;
    }

    function follow(button, cam, host) {
      busy(button, 'Updating', async () => {
        const r = await api('POST', `/api/cameras/${cam.id}/address`, { host });
        GC.toast(r.ok ? `${cam.name} now uses ${host}.` : problem(r, 'The address was not updated.'));
        if (!r.ok) return;
        GC.gridChanged();
        const again = await api('GET', `/api/discovery/scan/${lastJob}`);
        if (again.ok && again.data.results) list(again.data.results.cameras);
      });
    }

    function pick(device, title) {
      hint = device.brand || device.brand_hint || '';
      known = '';
      connect.elements.host.value = device.ip;
      connect.dataset.host = device.ip;
      $('setup-title').textContent = title;
      $('channels').hidden = true;
      show($('connect-error'), '');
      $('setup').scrollIntoView({ block: 'start' });
      const field = connect.elements.credential_id && connect.elements.credential_id.value
        ? connect.querySelector('[type=submit]') : connect.elements.username;
      field.focus({ preventScroll: true });
    }

    connect.addEventListener('submit', (e) => {
      e.preventDefault();
      busy(connect.querySelector('[type=submit]'), 'Connecting', async () => {
        show($('connect-error'), '');
        $('channels').hidden = true;
        const host = connect.elements.host.value.trim();
        if (host !== connect.dataset.host) { hint = ''; known = ''; }
        connectedLogin = known ? { log_id: known } : login(connect);
        const r = await api('POST', '/api/discovery/identify', { host, hint, ...connectedLogin });
        if (!r.ok || !r.data.ok) {
          show($('connect-error'), problem(r, 'The camera could not be read.'));
          return;
        }
        if (connect.elements.save_login.checked && connectedLogin.username) {
          const kept = await api('POST', '/api/credentials', {
            name: `${r.data.brand || 'Camera'} (${connectedLogin.username})`, ...connectedLogin });
          if (kept.ok) connect.elements.save_login.checked = false;
        }
        await loaded;
        const known = new Set(saved.map((c) => c.main_url).filter(Boolean));
        const used = { ...connectedLogin };
        listChannels([r.data.brand, r.data.model].filter(Boolean).join(' ') || 'Streams',
          r.data.channels.map((ch) => ({
            camera: { ...ch, model: [r.data.brand, r.data.model].filter(Boolean).join(' ').slice(0, 120) },
            detail: [ch.main_codec, (ch.main_resolution || []).join('x')].filter(Boolean).join(' ')
              || (ch.main_url ? 'Video' : ''),
            known: known.has(ch.main_url),
            picture: (img) => preview(img, [ch.snapshot_url, ch.sub_url, ch.main_url], used),
          })));
      });
    });

    $('save-channels').addEventListener('click', (e) => busy(e.target, 'Saving', () => saveChannels(() => connectedLogin)));
  }

  // ---- Stream address ------------------------------------------------------

  function setupAddress() {
    const form = $('address-form');
    const value = (name) => form.elements[name].value.trim();

    form.addEventListener('submit', (e) => {
      e.preventDefault();
      busy(form.querySelector('[type=submit]'), 'Saving', async () => {
        show($('address-error'), '');
        const body = { source: 'manual', name: value('name'), main_url: value('main_url') || null,
          sub_url: value('sub_url') || null, snapshot_url: value('snapshot_url') || null, ...login(form) };
        const r = await api('POST', replaceId ? `/api/cameras/${replaceId}/replace` : '/api/cameras', body);
        if (!r.ok) { show($('address-error'), problem(r, 'The camera was not saved.')); return; }
        GC.gridChanged();
        location.href = '/cameras';
      });
    });

    $('test-address').addEventListener('click', (e) => busy(e.target, 'Testing', async () => {
      $('test-result').textContent = '';
      const r = await api('POST', '/api/cameras/test', { url: value('main_url'), ...login(form) });
      $('test-result').textContent = r.ok && r.data.ok
        ? `The camera answered${r.data.codec ? ` with ${r.data.codec} video` : ''}.`
        : problem(r, 'The stream could not be read.');
    }));
  }

  // ---- Home Assistant ------------------------------------------------------

  function setupHomeAssistant() {
    const form = $('ha-form');
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      busy(form.querySelector('[type=submit]'), 'Listing', async () => {
        show($('ha-error'), '');
        $('channels').hidden = true;
        const r = await api('POST', '/api/discovery/homeassistant', {
          base_url: form.elements.base_url.value.trim(), token: form.elements.token.value, save: true });
        if (!r.ok || !r.data.ok) { show($('ha-error'), problem(r, 'Home Assistant could not be read.')); return; }
        await loaded;
        const known = new Set(saved.map((c) => c.ha_entity).filter(Boolean));
        if (!r.data.proposals.length) { show($('ha-error'), 'Home Assistant has no cameras.'); return; }
        listChannels('Cameras', r.data.proposals.map((cam) => ({
          camera: cam, detail: cam.ha_entity, known: known.has(cam.ha_entity),
          picture: (img) => { img.src = `/api/discovery/homeassistant/${cam.ha_entity}/picture`; },
        })));
        // A long list starts unused: choose the few that belong on the display.
        if (!replaceId) rows.forEach((row) => { row.select.value = ''; row.name.disabled = true; });
      });
    });
    $('save-channels').addEventListener('click', (e) => busy(e.target, 'Saving', () => saveChannels(() => ({}))));
  }

  ({ network: setupNetwork, address: setupAddress, homeassistant: setupHomeAssistant })[page.dataset.method]();
})();
