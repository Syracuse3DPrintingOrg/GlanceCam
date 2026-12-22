(function () {
  const form = document.getElementById('camera-form');
  const id = form.dataset.id;
  const error = document.getElementById('camera-error');
  const result = document.getElementById('test-result');
  const field = (name) => form.elements[name];

  // Only what changed is sent, so a login that was left alone stays stored.
  const original = {};
  for (const name of ['name', 'main_url', 'sub_url', 'snapshot_url']) {
    if (field(name)) original[name] = field(name).value;
  }

  function changes() {
    const out = {
      enabled: field('enabled').checked,
      fullscreen_uses_main: { true: true, false: false }[field('fullscreen_uses_main').value] ?? null,
      ...GC.login(form),
    };
    for (const name of Object.keys(original)) {
      const value = field(name).value.trim();
      if (value !== original[name]) out[name] = value || null;
    }
    if (field('allow_self_signed')) out.allow_self_signed = field('allow_self_signed').checked;
    if (field('clear_login') && field('clear_login').checked) Object.assign(out, { username: '', password: '' });
    return out;
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    GC.show(error, '');
    const saved = await GC.busy(e.submitter || form.querySelector('[type=submit]'), 'Saving',
      () => GC.api('PATCH', `/api/cameras/${id}`, changes()));
    if (!saved) return;
    if (saved.ok) { GC.gridChanged(); location.href = '/cameras'; } else GC.show(error, GC.problem(saved, 'The camera was not saved.'));
  });

  const test = document.getElementById('test-address');
  if (test) test.addEventListener('click', () => GC.busy(test, 'Testing', async () => {
    result.textContent = '';
    const typed = GC.login(form);
    const r = await GC.api('POST', '/api/cameras/test', {
      camera_id: id, url: field('main_url').value.trim(),
      ...(Object.keys(typed).length ? typed : { username: '__set__', password: '__set__' }),
    });
    result.textContent = r.ok && r.data.ok
      ? `The camera answered${r.data.codec ? ` with ${r.data.codec} video` : ''}.`
      : GC.problem(r, 'The stream could not be read.');
  }));

  document.getElementById('remove-camera').addEventListener('click', async (e) => {
    const r = await GC.busy(e.target, 'Removing', () => GC.api('DELETE', `/api/cameras/${id}`));
    if (r && r.ok) { GC.gridChanged(); location.href = '/cameras'; } else if (r) GC.show(error, GC.problem(r, 'The camera was not removed.'));
  });
})();
