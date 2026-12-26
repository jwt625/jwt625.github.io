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

  function reorder() {
    const { key, dir } = sort;
    const other = key === 'year' ? 'cites' : 'year';
    rows.slice()
      .sort((a, b) => dir * (a.dataset[key] - b.dataset[key]) || b.dataset[other] - a.dataset[other])
      .forEach((r) => body.appendChild(r));
    root.querySelectorAll('th[aria-sort]').forEach((th) => {
      const on = th.querySelector('button').dataset.sort === key;
      th.setAttribute('aria-sort', on ? (dir < 0 ? 'descending' : 'ascending') : 'none');
    });
  }

  buttons.forEach((b) => b.addEventListener('click', () => { type = b.dataset.type; render(); }));
  search.addEventListener('input', render);
  root.querySelectorAll('[data-sort]').forEach((b) => b.addEventListener('click', () => {
    sort = { key: b.dataset.sort, dir: sort.key === b.dataset.sort ? -sort.dir : -1 };
    reorder();
  }));
  reorder();
  render();
})();
