const form = document.querySelector('#filters');
const query = form.elements.q;
const tag = form.elements.tag;
const results = document.querySelector('#results');
const more = document.querySelector('#more');
const status = document.querySelector('#matches');
let index;
let revision = 0;
let matches = [];
let shown = 0;

function showPage() {
  for (const record of matches.slice(shown, shown + 20)) {
    const article = document.createElement('article');
    article.className = 'post-entry';
    const title = document.createElement('h3');
    const link = document.createElement('a');
    link.href = 'papers/' + encodeURIComponent(record.id) + '.html';
    link.textContent = record.title;
    title.append(link);
    const meta = document.createElement('p');
    meta.textContent = record.date + ' · ' + record.topic;
    article.append(title, meta);
    results.append(article);
  }
  shown = results.childElementCount;
  more.hidden = shown >= matches.length;
}
more.addEventListener('click', showPage);

async function filter() {
  const version = ++revision;
  const words = query.value.normalize('NFKC').toLowerCase().split(/\s+/).filter(Boolean);
  const active = Boolean(words.length || tag.value);
  document.querySelector('#recent').hidden = active;
  results.replaceChildren();
  results.hidden = !active;
  more.hidden = true;
  status.textContent = active ? '正在搜索全部论文…' : '';
  if (!active) return;
  try {
    index ??= fetch('paper-index.json').then(response => {
      if (!response.ok) throw new Error('Index unavailable');
      return response.json();
    }).then(rows => rows.map(row => ({...row, text: row.text.normalize('NFKC').toLowerCase()})))
      .catch(error => { index = undefined; throw error; });
    const rows = await index;
    if (version !== revision) return;
    matches = rows.filter(row => (!tag.value || row.topic === tag.value) && words.every(word => row.text.includes(word)));
    shown = 0;
    showPage();
    status.textContent = matches.length ? '找到 ' + matches.length + ' 篇论文' : '没有匹配的论文，请调整搜索词或主题。';
  } catch {
    if (version === revision) status.textContent = '搜索索引加载失败，可重新搜索或按月浏览。';
  }
}

function update() {
  const url = new URL(location.href);
  for (const field of [query, tag]) {
    if (field.value) url.searchParams.set(field.name, field.value);
    else url.searchParams.delete(field.name);
  }
  history.replaceState(null, '', url);
  filter();
}

const params = new URLSearchParams(location.search);
query.value = params.get('q') || '';
tag.value = params.get('tag') || '';
// Older shared URLs used the original paper keywords as tags.
if (params.get('tag') && !tag.value) {
  query.value = [query.value, params.get('tag')].filter(Boolean).join(' ');
  update();
}
form.hidden = false;
form.addEventListener('input', update);
form.addEventListener('submit', event => { event.preventDefault(); update(); });
form.addEventListener('reset', () => setTimeout(update, 0));
filter();
