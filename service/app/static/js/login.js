(function () {
  const form = document.getElementById('login-form');
  const error = document.getElementById('login-error');
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    GC.show(error, '');
    const resp = await fetch('/api/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ password: form.elements.password.value }),
    }).catch(() => null);
    if (resp && resp.ok) { location.href = form.dataset.next; return; }
    GC.show(error, resp ? 'That password did not match.' : 'GlanceCam did not answer. Try again.');
    form.elements.password.select();
  });
})();
