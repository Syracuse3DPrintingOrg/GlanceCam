(function () {
  const table = document.getElementById('camera-table');
  if (!table) return;
  const body = table.tBodies[0];

  // A camera is online when it gives a picture.
  body.querySelectorAll('tr').forEach((row) => {
    const img = row.querySelector('img.shot');
    const badge = row.querySelector('[data-state]');
    if (!badge) return;
    const set = (ok) => {
      badge.textContent = ok ? 'Online' : 'No picture';
      badge.className = 'badge ' + (ok ? 'badge-success' : 'badge-warning');
    };
    img.addEventListener('load', () => set(true));
    img.addEventListener('error', () => set(false));
    if (img.complete) set(img.naturalWidth > 0);
  });

  function edges() {
    const rows = [...body.rows];
    rows.forEach((row, i) => {
      row.querySelector('[data-move="-1"]').disabled = i === 0;
      row.querySelector('[data-move="1"]').disabled = i === rows.length - 1;
    });
  }
  edges();

  body.addEventListener('click', async (e) => {
    const button = e.target.closest('button');
    if (!button) return;
    const row = button.closest('tr');
    if (button.dataset.move) {
      const other = button.dataset.move === '-1' ? row.previousElementSibling : row.nextElementSibling;
      if (!other) return;
      if (button.dataset.move === '-1') other.before(row); else other.after(row);
      edges();
      const ids = [...body.rows].map((r) => r.dataset.id);
      const result = await GC.api('POST', '/api/cameras/reorder', { ids });
      if (result.ok) GC.gridChanged();
      else GC.toast(GC.problem(result, 'The order was not saved.'));
    } else if ('remove' in button.dataset) {
      button.disabled = true;
      const result = await GC.api('DELETE', `/api/cameras/${row.dataset.id}`);
      if (!result.ok) {
        button.disabled = false;
        GC.toast(GC.problem(result, 'The camera was not removed.'));
        return;
      }
      GC.gridChanged();
      if (body.rows.length === 1) location.reload();
      else { row.remove(); edges(); }
    }
  });
})();
