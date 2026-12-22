// A small on-screen keyboard for the Pi's own touchscreen, which has no other
// way to type a camera's address or password. It opens when a text field is
// touched, never for a mouse or a real keyboard, and is only loaded there.
(function () {
  const LETTERS = ['1234567890', 'qwertyuiop', 'asdfghjkl', 'zxcvbnm.-'];
  const SYMBOLS = ['1234567890', '!@#$%^&*()', '_+=/\\:;"\'', '?,<>[]{}~`|'];
  const TYPED = /^(text|password|url|search|number|)$/;
  let field = null;
  let shift = false;
  let symbols = false;

  const board = document.createElement('div');
  board.className = 'osk';
  board.hidden = true;
  board.setAttribute('role', 'group');
  board.setAttribute('aria-label', 'Keyboard');
  document.body.append(board);

  function key(label, press, wide) {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn' + (wide ? ' osk-wide' : '');
    b.textContent = label;
    // Keep the field focused: the press must not move focus to the key.
    b.addEventListener('pointerdown', (e) => { e.preventDefault(); press(); });
    return b;
  }

  function type(text) {
    if (!field) return;
    if (field.type === 'number') field.value += text;
    else field.setRangeText(text, field.selectionStart, field.selectionEnd, 'end');
    field.dispatchEvent(new Event('input', { bubbles: true }));
    if (shift) { shift = false; draw(); }
  }

  function erase() {
    if (!field) return;
    if (field.type === 'number') field.value = field.value.slice(0, -1);
    else {
      const end = field.selectionEnd;
      const start = field.selectionStart === end ? Math.max(0, end - 1) : field.selectionStart;
      field.setRangeText('', start, end, 'end');
    }
    field.dispatchEvent(new Event('input', { bubbles: true }));
  }

  function draw() {
    const rows = (symbols ? SYMBOLS : LETTERS).map((keys) => {
      const row = document.createElement('div');
      row.className = 'osk-row';
      row.append(...[...keys].map((k) => {
        const label = shift ? k.toUpperCase() : k;
        return key(label, () => type(label));
      }));
      return row;
    });
    const last = document.createElement('div');
    last.className = 'osk-row';
    last.append(
      key('Shift', () => { shift = !shift; draw(); }, true),
      key(symbols ? 'abc' : '#+=', () => { symbols = !symbols; draw(); }, true),
      key('Space', () => type(' '), true),
      key('Delete', erase, true),
      key('Done', close, true));
    board.replaceChildren(...rows, last);
    board.classList.toggle('osk-shift', shift);
  }

  function close() {
    board.hidden = true;
    document.body.style.paddingBottom = '';
    if (field) field.blur();
    field = null;
  }

  document.addEventListener('pointerup', (e) => {
    const target = e.target;
    if (e.pointerType !== 'touch' || !target.matches) return;
    const typed = (target.matches('input') && TYPED.test(target.getAttribute('type') || '')) || target.matches('textarea');
    if (typed && !target.disabled) {
      field = target;
      shift = symbols = false;
      draw();
      board.hidden = false;
      document.body.style.paddingBottom = `${board.offsetHeight}px`;
      field.scrollIntoView({ block: 'center' });
    } else if (!board.hidden && !board.contains(target)) close();
  });
  document.addEventListener('submit', () => { if (!board.hidden) close(); }, true);

  // The DDT launcher brings a keyboard of its own to every page it shows, and
  // marks the page while that is open. Two would cover the field.
  new MutationObserver(() => {
    if (!document.documentElement.hasAttribute('data-ddt-keyboard')) return;
    board.remove();
    board.hidden = true;
    document.body.style.paddingBottom = '';
  }).observe(document.documentElement, { attributes: true, attributeFilter: ['data-ddt-keyboard'] });
})();
