const form = document.querySelector('#filters');
const query = form.elements.q;
const tag = form.elements.tag;
const groups = Array.from(document.querySelectorAll('main section'), section => ({
  section,
  entries: Array.from(section.querySelectorAll('.entry'), node => ({
    node,
    text: node.dataset.search.normalize('NFKC').toLowerCase(),
    tags: JSON.parse(node.dataset.tags)
  }))
}));

function filter() {
  const words = query.value.normalize('NFKC').toLowerCase().split(/\s+/).filter(Boolean);
  const active = Boolean(words.length || tag.value);
  let count = 0;
  for (const {section, entries} of groups) {
    let visible = 0;
    for (const {node, text, tags} of entries) {
      node.hidden = !words.every(word => text.includes(word)) || Boolean(tag.value && !tags.includes(tag.value));
      if (!node.hidden) visible++;
    }
    section.hidden = active && !visible;
    count += visible;
  }
  document.querySelector('#matches').textContent = active ? (count ? '找到 ' + count + ' 篇论文' : '没有匹配的论文，请调整搜索词或标签。') : '';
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
