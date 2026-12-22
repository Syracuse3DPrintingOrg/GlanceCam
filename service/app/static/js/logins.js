(function () {
  const { api, problem, h, toast, busy } = GC;

  // One list with its form: saved logins, and added factory logins.
  function list(box, form, { path, items, row, words }) {
    async function load() {
      const r = await api('GET', path);
      const all = r.ok ? items(r.data) : [];
      box.hidden = !all.length;
      box.querySelector('tbody').replaceChildren(...all.map((entry) => h('tr', {}, row(entry),
        h('td', { class: 'actions-cell' }, h('div', { class: 'actions' },
          GC.confirmRemove('Remove Login', async () => {
            const gone = await api('DELETE', `${path}/${entry.id}`);
            if (!gone.ok) toast(problem(gone, `The ${words} was not removed.`));
            load();
          }))))));
    }
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const r = await busy(form.querySelector('[type=submit]'), 'Saving',
        () => api('POST', path, Object.fromEntries(new FormData(form))));
      if (!r) return;
      if (r.ok) { form.reset(); load(); } else toast(problem(r, `The ${words} was not saved.`));
    });
    load();
  }

  const $ = (id) => document.getElementById(id);
  list($('logins'), $('login-form'), { path: '/api/credentials', words: 'login',
    items: (d) => d, row: (e) => [h('td', {}, e.name), h('td', { class: 'mono' }, e.username || '-')] });
  list($('added'), $('added-form'), { path: '/api/service/factory-logins', words: 'login',
    items: (d) => d.added, row: (e) => [h('td', {}, e.maker || 'Any'), h('td', { class: 'mono' }, e.username)] });

  $('maker-filter').addEventListener('input', (e) => {
    const words = e.target.value.toLowerCase().trim();
    $('makers').querySelectorAll('tbody tr').forEach((tr) => { tr.hidden = !tr.dataset.maker.includes(words); });
  });
})();
