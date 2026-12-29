(function () {
  const root = document.getElementById('pubs');
  if (!root) return;
  const body = root.querySelector('tbody');
  const rows = Array.from(body.rows);
  const buttons = Array.from(root.querySelectorAll('.pubs-btn'));
  const search = root.querySelector('.pubs-search');
  const empty = root.querySelector('.pubs-empty');
  const papers = ['journal', 'preprint', 'thesis'];
  let type = 'papers';
  let sort = { key: 'year', dir: -1 };

  const inType = (row, t) => t === 'all' || (t === 'papers' ? papers.includes(row.dataset.type) : row.dataset.type === t);
  const text = new Map(rows.map((r) => [r, r.textContent.toLowerCase()]));

  function render() {
    const words = search.value.toLowerCase().split(/\s+/).filter(Boolean);
    const hit = (r) => words.every((w) => text.get(r).includes(w));
    let shown = 0;
    rows.forEach((r) => {
      r.hidden = !(inType(r, type) && hit(r));
      if (!r.hidden) shown++;
    });
    buttons.forEach((b) => {
      const on = b.dataset.type === type;
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on);
      b.querySelector('.pubs-n').textContent = rows.filter((r) => inType(r, b.dataset.type) && hit(r)).length;
    });
    empty.hidden = shown > 0;
  }

  const titles = new Map(rows.map((r) => [r, r.querySelector('.pubs-title').textContent.trim()]));
  const compare = (key, a, b) => key === 'title'
    ? titles.get(a).localeCompare(titles.get(b), 'en', { sensitivity: 'base', numeric: true })
    : a.dataset[key] - b.dataset[key];

  function reorder() {
    const { key, dir } = sort;
    const other = key === 'year' ? 'cites' : 'year';
    rows.slice()
      .sort((a, b) => dir * compare(key, a, b) || b.dataset[other] - a.dataset[other])
      .forEach((r) => body.appendChild(r));
    root.querySelectorAll('th[aria-sort]').forEach((th) => {
      const on = th.querySelector('button').dataset.sort === key;
      th.setAttribute('aria-sort', on ? (dir < 0 ? 'descending' : 'ascending') : 'none');
    });
  }

  buttons.forEach((b) => b.addEventListener('click', () => { type = b.dataset.type; render(); }));
  search.addEventListener('input', render);
  root.querySelectorAll('[data-sort]').forEach((b) => b.addEventListener('click', () => {
    sort = { key: b.dataset.sort, dir: sort.key === b.dataset.sort ? -sort.dir : b.dataset.sort === 'title' ? 1 : -1 };
    reorder();
  }));
  reorder();
  render();

  // Detail card: opens on hovering a title; the Abstract button (or a click on the card) pins it.
  const card = document.createElement('div');
  card.className = 'pubs-card';
  card.hidden = true;
  card.setAttribute('role', 'dialog');
  card.setAttribute('aria-label', 'Publication details');
  document.body.appendChild(card);
  let openRow = null;
  let pinned = false;
  let timer = 0;

  function place(x, y) {
    const gap = 18;
    const edge = 12;
    const w = card.offsetWidth;
    const h = card.offsetHeight;
    const vw = document.documentElement.clientWidth;
    const left = x + gap + w <= vw - edge ? x + gap : x - gap - w >= edge ? x - gap - w : vw - edge - w;
    card.style.left = Math.max(edge, left) + 'px';
    card.style.top = Math.max(edge, Math.min(y - 40, window.innerHeight - edge - h)) + 'px';
  }

  function close() {
    clearTimeout(timer);
    if (openRow) openRow.querySelector('.pubs-more').setAttribute('aria-expanded', 'false');
    openRow = null;
    pinned = false;
    card.hidden = true;
  }

  function pin() {
    clearTimeout(timer);
    pinned = true;
    card.classList.add('pinned');
    openRow.querySelector('.pubs-more').setAttribute('aria-expanded', 'true');
  }

  function open(row, x, y) {
    close();
    openRow = row;
    const shut = document.createElement('button');
    shut.type = 'button';
    shut.className = 'pubs-card-close';
    shut.setAttribute('aria-label', 'Close');
    shut.textContent = '\u00d7';
    shut.addEventListener('click', (e) => { e.stopPropagation(); close(); });
    card.classList.remove('pinned');
    card.replaceChildren(shut, row.querySelector('.pubs-detail').content.cloneNode(true));
    card.hidden = false;
    card.scrollTop = 0;
    place(x, y);
  }

  const hideSoon = () => { clearTimeout(timer); if (!pinned) timer = setTimeout(close, 250); };

  rows.filter((r) => r.querySelector('.pubs-detail')).forEach((row) => {
    const more = row.querySelector('.pubs-more');
    const title = row.querySelector('.pubs-title').firstElementChild || row.querySelector('.pubs-title');
    let at = [0, 0];
    [title, more].forEach((el) => {
      el.addEventListener('pointermove', (e) => { at = [e.clientX, e.clientY]; });
      el.addEventListener('pointerenter', (e) => {
        if (e.pointerType !== 'mouse' || pinned) return;
        clearTimeout(timer);
        at = [e.clientX, e.clientY];
        if (openRow !== row) timer = setTimeout(() => open(row, ...at), 150);
      });
      el.addEventListener('pointerleave', hideSoon);
    });
    more.addEventListener('click', () => {
      if (openRow === row && pinned) { close(); return; }
      if (openRow !== row) {
        const r = more.getBoundingClientRect();
        open(row, r.right, r.top);
      }
      pin();
    });
  });

  card.addEventListener('pointerenter', () => clearTimeout(timer));
  card.addEventListener('pointerleave', hideSoon);
  card.addEventListener('click', () => { if (openRow) pin(); });
  document.addEventListener('pointerdown', (e) => {
    if (openRow && !card.contains(e.target) && !e.target.closest('.pubs-more')) close();
  });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') close(); });
  window.addEventListener('scroll', () => { if (!pinned) close(); }, { passive: true });
})();
