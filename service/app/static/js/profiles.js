(function () {
  const { api, problem, h, show, busy, toast } = GC;
  const $ = (id) => document.getElementById(id);
  const form = $('profile-form');
  let editing = '';

  const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf('timeZone') : [];
  $('zones').append(...zones.map((z) => h('option', { value: z })));
  const here = Intl.DateTimeFormat().resolvedOptions().timeZone || '';

  const fixed = () => form.querySelectorAll('[data-fixed]').forEach((el) => {
    el.hidden = form.elements.addressing.value !== 'static';
  });
  form.elements.addressing.addEventListener('change', fixed);

  function start(profile) {
    editing = profile ? profile.id : '';
    $('form-title').textContent = profile ? `Edit ${profile.name}` : 'New Profile';
    $('cancel-edit').hidden = !profile;
    show($('profile-error'), '');
    if (profile) {
      for (const [key, value] of Object.entries(profile)) {
        const field = form.elements[key];
        if (field) { if (field.type === 'checkbox') field.checked = value; else field.value = value; }
      }
      form.scrollIntoView({ block: 'start' });
    } else form.elements.zone.value = here;
    fixed();
  }
  form.addEventListener('reset', () => setTimeout(() => start(null)));

  const ADDRESS = { keep: 'Left as it is', dhcp: 'Automatic' };
  async function load() {
    const r = await api('GET', '/api/service/profiles');
    const all = r.ok ? r.data : [];
    $('profiles').hidden = !all.length;
    $('profiles').querySelector('tbody').replaceChildren(...all.map((p) => h('tr', {},
      h('td', {}, p.name),
      h('td', {}, ADDRESS[p.addressing] || `Fixed, from ${p.first}`),
      h('td', {}, [p.ntp || 'This device\'s time', p.zone].filter(Boolean).join(', ')),
      h('td', { class: 'actions-cell' }, h('div', { class: 'actions' },
        h('a', { class: 'btn btn-sm', href: `/commissioning?profile=${p.id}` }, 'Use'),
        h('button', { class: 'btn btn-sm btn-ghost', type: 'button', onclick: () => start(p) }, 'Edit'),
        GC.confirmRemove('Remove Profile', async () => {
          const gone = await api('DELETE', `/api/service/profiles/${p.id}`);
          if (!gone.ok) toast(problem(gone, 'The profile was not removed.'));
          load();
        }))))));
  }

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    busy(form.querySelector('[type=submit]'), 'Saving', async () => {
      const body = {};
      for (const field of form.elements) {
        if (field.name) body[field.name] = field.type === 'checkbox' ? field.checked : field.value;
      }
      const r = await api(editing ? 'PUT' : 'POST', `/api/service/profiles${editing ? `/${editing}` : ''}`, body);
      show($('profile-error'), r.ok ? '' : problem(r, 'The profile was not saved.'));
      if (!r.ok) return;
      toast(`${r.data.name} saved.`);
      form.reset();
      load();
    });
  });

  start(null);
  load();
})();
