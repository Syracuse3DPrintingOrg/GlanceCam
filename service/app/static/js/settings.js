(function () {
  const { api, problem, toast, busy } = GC;

  async function save(button, body, done, failed) {
    const r = await busy(button, 'Saving', () => api('POST', '/api/settings', body));
    if (r) toast(r.ok ? done : problem(r, failed));
    return r && r.ok;
  }

  const display = document.getElementById('display-form');
  display.addEventListener('submit', (e) => {
    e.preventDefault();
    save(display.querySelector('[type=submit]'), {
      fullscreen_uses_main: display.elements.fullscreen_uses_main.checked,
      snapshot_refresh_seconds: display.elements.snapshot_refresh_seconds.value,
    }, 'Display settings saved.', 'The settings were not saved.');
  });

  const access = document.getElementById('access-form');
  access.addEventListener('submit', async (e) => {
    e.preventDefault();
    const ok = await save(access.querySelector('[type=submit]'),
      { settings_password: access.elements.settings_password.value },
      'Password saved.', 'The password was not saved.');
    if (ok) location.reload();
  });
  const clear = document.getElementById('clear-password');
  if (clear) clear.addEventListener('click', async () => {
    if (await save(clear, { settings_password_clear: true }, 'Password removed.', 'The password was not removed.')) location.reload();
  });
})();
