(function () {
  const { api, problem, h, show, busy, badge, toast } = GC;
  const $ = (id) => document.getElementById(id);
  const form = $('diagnose-form');
  const camera = form.elements.camera_id;
  const asked = new URLSearchParams(location.search);
  let body = {};
  let text = '';

  if (asked.get('camera')) camera.value = asked.get('camera');
  if (asked.get('host')) { camera.value = ''; form.elements.host.value = asked.get('host'); }
  const sync = () => { $('other').hidden = !!camera.value; };
  camera.addEventListener('change', sync);
  sync();

  const STATUS = { ok: ['success', 'OK'], warn: ['warning', 'Check'], fail: ['danger', 'Problem'], info: ['', 'Note'] };
  const FACTS = [['address', 'Address'], ['serial', 'Serial number'], ['firmware', 'Firmware'], ['mac', 'MAC address']];

  function draw(r) {
    $('report').hidden = false;
    $('report-title').textContent = [r.maker, r.model].filter(Boolean).join(' ') || 'Camera';
    $('report-facts').replaceChildren(...FACTS.filter(([key]) => r[key]).flatMap(([key, label]) => [
      h('dt', {}, label), h('dd', { class: 'mono' }, r[key])]));
    $('report-lines').replaceChildren(...r.lines.map((line) => h('tr', {},
      h('td', {}, badge(...STATUS[line.status])), h('td', {}, line.label),
      h('td', {}, line.found, line.advice ? h('div', { class: 'hint' }, line.advice) : null))));
  }

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    busy(form.querySelector('[type=submit]'), 'Running', async () => {
      show($('diagnose-error'), '');
      for (const id of ['copy-report', 'print-report', 'restart-box']) $(id).hidden = true;
      body = camera.value ? { camera_id: camera.value }
        : { host: form.elements.host.value.trim(), self_signed: form.elements.self_signed.checked, ...GC.login(form) };
      const started = await api('POST', '/api/service/diagnose', { ...body, try_factory: form.elements.try_factory.checked });
      if (!started.ok) { show($('diagnose-error'), problem(started, 'The diagnosis did not start.')); return; }
      $('report-status').textContent = 'Checking.';
      try {
        const result = await GC.follow(`/api/service/diagnose/${started.data.job_id}`, (job) => {
          if (job.results && job.results.lines) draw(job.results);
        });
        draw(result);
        text = result.text;
        const bad = result.lines.filter((l) => l.status === 'fail').length;
        const look = result.lines.filter((l) => l.status === 'warn').length;
        $('report-status').textContent = bad || look
          ? [bad ? `${bad} problem${bad > 1 ? 's' : ''}` : '', look ? `${look} to check` : ''].filter(Boolean).join(', ') + '.'
          : 'No problems found.';
        $('copy-report').hidden = false;
        $('print-report').hidden = false;
        $('restart-box').hidden = !(camera.value || body.username || body.credential_id);
        $('report').scrollIntoView({ block: 'start' });
      } catch (err) {
        $('report-status').textContent = '';
        show($('diagnose-error'), err.message);
      }
    });
  });

  $('copy-report').addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(text); } catch (err) {
      // Browsers keep the clipboard from pages opened by plain address.
      const area = h('textarea', { class: 'sr-only' });
      area.value = text;
      document.body.append(area);
      area.select();
      document.execCommand('copy');
      area.remove();
    }
    toast('Report copied.');
  });
  $('print-report').addEventListener('click', () => window.print());
  $('restart').addEventListener('click', (e) => busy(e.target, 'Restarting', async () => {
    const r = await api('POST', '/api/service/restart', body);
    toast(r.ok ? 'The camera is restarting.' : problem(r, 'The camera was not restarted.'));
    if (r.ok) $('restart-box').open = false;
  }));

  if (asked.get('camera')) form.requestSubmit();
})();
