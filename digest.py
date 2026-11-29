#!/usr/bin/env python3
"""Daily arXiv digest with original-PDF grounded reviews."""
import datetime as dt
import html
import json
import os
import re
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
DATA = ROOT / 'data' / 'history.json'
SITE = ROOT / 'site' / 'index.html'
NS = {'a': 'http://www.w3.org/2005/Atom'}
QUERIES = [
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI OR cat:stat.ML OR cat:stat.ME) AND (all:"counterfactual" OR all:"uplift" OR all:"treatment effect" OR all:"online experiment" OR all:"off-policy evaluation" OR all:"causal inference") AND (all:"user" OR all:"engagement" OR all:"conversion" OR all:"retention" OR all:"advertising" OR all:"online experiment")',
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI) AND (all:recommendation OR all:recommender)',
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI) AND (all:ranking OR all:reranking OR all:re-ranking)',
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI) AND (all:"information retrieval" OR all:"search engine" OR all:"search ranking")',
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI) AND (all:"lifetime value" OR all:"conversion rate prediction" OR all:"click-through rate" OR all:"multi-objective recommendation")',
    '(cat:cs.IR OR cat:cs.LG OR cat:cs.AI) AND (all:LLM4Rec OR all:"generative recommendation" OR all:"causal recommendation" OR all:"daily active users" OR all:DAU OR all:"user retention" OR all:"user engagement")',
]


def request(url, payload=None, headers=None):
    req = urllib.request.Request(url, data=payload, headers={'User-Agent': 'arxiv-recs-digest/1.0 (daily research digest)', **(headers or {})})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                return response.read()
        except (urllib.error.URLError, TimeoutError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(f'HTTP {exc.code} from {urllib.parse.urlsplit(url).hostname}') from None
            if attempt == 2:
                raise RuntimeError(f'Request failed for {urllib.parse.urlsplit(url).hostname}') from None
            time.sleep(3 * (attempt + 1))


def title_key(title):
    return re.sub(r'[^a-z0-9]+', '', title.lower())


def fetch_candidates(seen, now, seen_titles=None):
    # A rolling window catches weekends, delayed announcements and transient failures.
    start = (now - dt.timedelta(days=7)).strftime('%Y%m%d%H%M')
    end = now.strftime('%Y%m%d%H%M')
    found, collected = [], set()
    seen_titles = seen_titles or set()
    collected_titles = set()
    for index, query in enumerate(QUERIES):
        if index:
            time.sleep(3)  # arXiv API asks clients to pause between requests.
        query = f'{query} AND submittedDate:[{start} TO {end}]'
        params = urllib.parse.urlencode({'search_query': query, 'start': 0, 'max_results': 200, 'sortBy': 'submittedDate', 'sortOrder': 'descending'})
        root = ET.fromstring(request('https://export.arxiv.org/api/query?' + params))
        for entry in root.findall('a:entry', NS):
            url = entry.findtext('a:id', '', NS)
            versioned_id = url.rsplit('/', 1)[-1]
            paper_id = re.sub(r'v\d+$', '', versioned_id)
            if not re.fullmatch(r'\d{4}\.\d{4,5}v\d+', versioned_id) or paper_id in seen or paper_id in collected:
                continue
            title = ' '.join(entry.findtext('a:title', '', NS).split())
            abstract = ' '.join(entry.findtext('a:summary', '', NS).split())
            key = title_key(title)
            if not title or not abstract or key in seen_titles or key in collected_titles:
                continue
            collected_titles.add(key)
            authors = [' '.join(author.findtext('a:name', '', NS).split()) for author in entry.findall('a:author', NS)]
            collected.add(paper_id)
            found.append({'id': paper_id, 'title': title, 'abstract': abstract, 'authors': [name for name in authors if name], 'published': entry.findtext('a:published', '', NS), 'url': 'https://arxiv.org/abs/' + versioned_id, 'pdf_url': 'https://arxiv.org/pdf/' + versioned_id})
    return found


def save_reviews(cache):
    path = DATA.with_name('review_cache.json')
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_suffix('.tmp')
    pending.write_text(json.dumps(cache, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    pending.replace(path)
    if os.environ.get('PUSH_REVIEW_CHECKPOINTS') == 'true':
        relative = str(path.relative_to(ROOT))
        subprocess.run(['git', 'add', '--', relative], cwd=ROOT, check=True)
        subprocess.run(['git', 'commit', '-m', 'Checkpoint completed PDF review', '--', relative], cwd=ROOT, check=True)
        subprocess.run(['git', 'push', 'origin', 'HEAD:main'], cwd=ROOT, check=True)


def select(candidates, cache, recent_topics):
    from research import select as select_research
    return select_research(candidates, cache, recent_topics, save_reviews)


def blog_page(title, body, prefix):
    page_class = 'single' if prefix == '../' else 'list'
    return f'''<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(title)}</title>
<link rel="icon" href="{prefix}radar.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="{prefix}apple-touch-icon.png"><link rel="stylesheet" href="{prefix}theme/papermod.css"><link rel="stylesheet" href="{prefix}digest.css"><script>if(matchMedia("(prefers-color-scheme: dark)").matches)document.documentElement.dataset.theme="dark"</script></head>
<body class="{page_class}"><header><nav class="nav"><div class="logo"><img src="{prefix}radar.svg" width="32" height="32" alt=""><a class="brand" href="{prefix}index.html">论文雷达</a></div><a href="{prefix}index.html#archive">按月归档</a></nav></header><main class="main">{body}</main></body></html>'''


# Navigation topics stay stable as the model generates new paper-specific keywords.
BLOG_TOPICS = {
    '精排与价值建模': {'ranking', 'value'},
    '召回与搜索': {'retrieval', 'search'},
    '重排与生成式推荐': {'llm4rec'},
    '因果、实验与增长': {'causal', 'growth'},
    '系统与效率': {'systems', 'training'},
    '推荐建模': {'recommendation'},
}


def blog_topic(paper):
    title = paper.get('title', '').lower()
    for pattern, topic in (
        (r'offline evaluation|causal|counterfactual', '因果、实验与增长'),
        (r'reranking|whole.page|generative recommendation', '重排与生成式推荐'),
        (r'\bsearch\b', '召回与搜索'),
        (r'ml engineering', '系统与效率'),
        (r'\bctr\b', '精排与价值建模'),
    ):
        if re.search(pattern, title):
            return topic
    if '推荐流水线编排' in paper.get('tags', []):
        return '系统与效率'
    return next((label for label, keys in BLOG_TOPICS.items() if paper.get('primary_topic') in keys), '推荐建模')


def render(history):
    esc = lambda value: html.escape(str(value), quote=True)
    by_date = {day["date"]: day for day in history["days"]}
    posts = SITE.parent / "papers"
    posts.mkdir(parents=True, exist_ok=True)
    all_tags = set()
    months = {}
    records = []
    sections = []
    for day in reversed(history['days']):
        cards = []
        for p in day['papers']:
            paper_tags = [blog_topic(p)]
            all_tags.update(paper_tags)
            tags = ''.join(f'<a class="tag" href="../index.html?{esc(urllib.parse.urlencode({"tag": t}))}">{esc(t)}</a>' for t in paper_tags)
            author_list = p.get('authors', [])
            authors = '、'.join(author_list[:3]) + (' 等' if len(author_list) > 3 else '') if author_list else '未记录'
            institutions = '、'.join(p.get('institutions', [])) or '未记录'
            title_zh = p.get('title_zh') or '中文标题未记录'
            summary = p.get('summary') or p.get('method', '未记录')
            reason = p.get('reason', '未记录')
            score = p.get('score')
            rating = (Decimal(str(score)) / 20).quantize(Decimal('0.1'), rounding=ROUND_HALF_UP) if isinstance(score, (int, float)) and not isinstance(score, bool) and 0 <= score <= 100 else None
            score_label = f'<span class="score">推荐评分 {rating} / 5</span>' if rating is not None else '<span class="score">暂无评分</span>'
            published = str(p.get('published', ''))[:10] or '未记录'
            explanation = p.get('explanation')
            if isinstance(explanation, dict) and all(explanation.get(k) for k in ('problem', 'method', 'application', 'caveat')):
                expl_blocks = ''.join(f'<div class="analysis-block"><h4>{label}</h4><p>{esc(explanation[key])}</p></div>' for label, key in [('研究问题', 'problem'), ('方法怎么做', 'method'), ('业务启发 · 推测', 'application'), ('阅读时注意', 'caveat')])
                evidence = p.get('evidence')
                if evidence:
                    href = esc(p['pdf_url']) + '#page=' + str(int(evidence['page']))
                    expl_blocks += f'<div class="analysis-block"><h4>原文证据</h4><p>{esc(evidence["finding"])} <a href="{href}">PDF 第 {int(evidence["page"])} 页 ↗</a></p></div>'
                expl_html = f'<details class="analysis"><summary><span class="show-label">点击查看文章解析</span><span class="hide-label">收起文章解析</span></summary><div class="analysis-body">{expl_blocks}<p class="analysis-note">基于论文原文生成，具体细节请结合原文核对。</p></div></details>'
            else:
                expl_html = '<p class="analysis-unavailable">这篇历史论文暂无详细解析。</p>'
            paper_id = p['id']
            if not re.fullmatch(r'\d{4}\.\d{4,5}', paper_id):
                raise ValueError(f'Unexpected arXiv ID: {paper_id}')
            post = f'''<nav><a href="../index.html">← 全部论文</a></nav><article><h1>{esc(title_zh)}</h1><p class="english" lang="en">{esc(p['title'])}</p><div class="meta">{score_label}{tags}</div><p class="authors">作者：{esc(authors)}<br>机构：{esc(institutions)}<br>arXiv 首次提交：{esc(published)}（UTC）</p>{expl_html}<div class="details"><div><h4>主要内容</h4><p>{esc(summary)}</p></div><div><h4>推荐理由</h4><p>{esc(reason)}</p></div></div><p class="paper-link"><a href="{esc(p.get('pdf_url', p['url']))}" target="_blank" rel="noopener noreferrer">阅读论文 PDF</a> · <a href="{esc(p['url'])}">arXiv</a></p></article>'''
            (posts / f'{paper_id}.html').write_text(blog_page(title_zh, post, '../'), encoding='utf-8')
            search = ' '.join([title_zh, p['title'], *author_list, institutions, summary, reason, *paper_tags, *p.get('tags', []), paper_id])
            records.append(dict(id=paper_id, title=title_zh, date=day['date'], topic=paper_tags[0], text=search))
            index_tags = tags.replace('href="../index.html?', 'href="index.html?')
            cards.append(f'''<article class="post-entry"><h3><a href="papers/{paper_id}.html">{esc(title_zh)}</a></h3><p class="english" lang="en">{esc(p['title'])}</p><p class="entry-content">{esc(summary)}</p><div class="entry-footer">{score_label}{index_tags}</div></article>''')
        content = ''.join(cards) or '<div class="empty">当天没有达到筛选标准的新论文。</div>'
        runs = day.get('usage_runs', [])
        if runs:
            latest = runs[-1]
            amounts = '、'.join(f'{esc(b["currency"])} {esc(b["total_balance"])}' for b in latest.get('balance_after', [])) or '查询失败'
            total = sum(run.get('total_tokens', 0) for run in runs)
            prompt = sum(run.get('prompt_tokens', 0) for run in runs)
            completion = sum(run.get('completion_tokens', 0) for run in runs)
            yesterday = (dt.date.fromisoformat(day['date']) - dt.timedelta(days=1)).isoformat()
            previous_runs = by_date.get(yesterday, {}).get('usage_runs', [])
            baseline = previous_runs[-1].get('balance_after', []) if previous_runs else []
            period = '较昨日最后一次记录'
            if not baseline:
                baseline = runs[0].get('balance_before', [])
                period = '自当日首次运行开始'
                if not baseline and len(runs) > 1:
                    baseline = runs[0].get('balance_after', [])
                    period = '自当日首次运行结束'
            changes = []
            for item in balance_changes(baseline, latest.get('balance_after', [])):
                value = Decimal(item['decrease'])
                direction = '减少' if value > 0 else '增加'
                change = f'{direction} {esc(item["currency"])} {abs(value)}' if value else f'{esc(item["currency"])} 余额持平'
                changes.append(change)
            change = period + '，' + '、'.join(changes) if changes else '缺少可比较的余额记录'
            incomplete = '；此前运行未记录，用量不完整' if day.get('usage_incomplete') else ''
            usage_text = f'<details class="usage-detail"><summary>查看当日用量与余额</summary><p class="usage">本任务已记录 {len(runs)} 次运行，共 {total} tokens（输入 {prompt} / 输出 {completion}）；{change}；当次查询余额 {amounts}{incomplete}。账户变化受结算时间、其他调用和充值影响；失败运行可能未计入。</p></details>'
        else:
            usage_text = '<p class="usage">该日期的用量和余额未记录。</p>'
        sections.append(f'<section><div class="date"><h2>{esc(day["date"])}</h2><span>{len(day["papers"])} 篇精选 · {esc(day.get("candidates", 0))} 篇候选</span></div>{usage_text}{content}</section>')
        months.setdefault(day['date'][:7], []).append(sections[-1])
    (SITE.parent / 'paper-index.json').write_text(json.dumps(records, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    month_links = ' · '.join(f'<a href="archive-{month}.html">{month}</a>' for month in months)
    archive = f'<nav id="archive" aria-label="按月归档"><details><summary>按月归档</summary>{month_links}</details></nav>' if months else ''
    for month, entries in months.items():
        month_body = f'<nav><a href="index.html">← 返回论文归档</a></nav><h1>{month} 论文</h1>' + ''.join(entries)
        (SITE.parent / f'archive-{month}.html').write_text(blog_page(month, month_body, './'), encoding='utf-8')
    options = ''.join(f'<option>{esc(t)}</option>' for t in BLOG_TOPICS if t in all_tags)
    controls = f'''<h1 class="index-title">论文归档</h1><form id="filters" hidden><label>搜索论文<input type="search" name="q" placeholder="标题、作者、关键词" /></label><label>主题<select name="tag"><option value="">全部主题</option>{options}</select></label><button type="reset">清除</button></form><p id="matches" role="status"></p>'''
    body = ''.join(sections[:3]) or '<p>尚无论文。</p>'
    SITE.write_text(blog_page('论文归档 · 论文雷达', controls + '<div id="results" hidden></div><button id="more" hidden>查看更多结果</button><div id="recent">' + body + '</div>' + archive + '<script src="search.js" defer></script>', './'), encoding='utf-8')


def get_balance():
    key = os.environ.get('DEEPSEEK_API_KEY')
    if not key:
        return []
    try:
        data = json.loads(request('https://api.deepseek.com/user/balance', headers={'Authorization': 'Bearer ' + key}))
        return [{'currency': b['currency'], 'total_balance': b['total_balance']} for b in data.get('balance_infos', []) if isinstance(b.get('currency'), str) and isinstance(b.get('total_balance'), str)]
    except (RuntimeError, ValueError, KeyError, TypeError):
        print('Balance unavailable; continuing without it.')
        return []


def balance_changes(before, after):
    previous = {b['currency']: b['total_balance'] for b in before}
    changes = []
    for b in after:
        try:
            if b['currency'] in previous:
                amount = Decimal(previous[b['currency']]) - Decimal(b['total_balance'])
                if amount.is_finite():
                    changes.append({'currency': b['currency'], 'decrease': str(amount)})
        except (InvalidOperation, KeyError):
            continue
    return changes

def main():
    now = dt.datetime.now(dt.timezone.utc)
    today = now.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
    history = json.loads(DATA.read_text(encoding='utf-8')) if DATA.exists() else {'days': []}
    # Explicitly refresh today after a prompt change, preserving all earlier days.
    previous_today = next((day for day in history['days'] if day['date'] == today), None)
    refresh_existing = os.environ.get('REFRESH_EXISTING') == 'true'
    if refresh_existing or os.environ.get('REFRESH_TODAY') == 'true':
        history['days'] = [day for day in history['days'] if day['date'] != today]
    # Reruns on the same day must be idempotent, including days with zero results.
    if any(day['date'] == today for day in history['days']):
        print('Already processed today; regenerating site.')
        render(history)
        return
    seen = set(history.get('recommended_ids', [])) | {p['id'] for day in history['days'] for p in day['papers']}
    # Same-day manual refresh can re-review its own papers, never older results.
    if previous_today and not any(day['date'] == today for day in history['days']):
        previous_ids = {p['id'] for p in previous_today['papers']}
        older_ids = {p['id'] for day in history['days'] for p in day['papers']}
        seen -= previous_ids - older_ids
    seen_titles = set(history.get('recommended_titles', [])) | {title_key(p.get('title', '')) for day in history['days'] for p in day['papers']}
    if previous_today and not any(day['date'] == today for day in history['days']):
        older_titles = {title_key(p.get('title', '')) for day in history['days'] for p in day['papers']}
        seen_titles -= {title_key(p.get('title', '')) for p in previous_today['papers']} - older_titles
    if refresh_existing:
        if not previous_today or not previous_today.get('papers'):
            raise RuntimeError('No existing papers for today to update')
        candidates = previous_today['papers']
    else:
        candidates = fetch_candidates(seen, now, seen_titles)
    from research import AUDIT, USAGE, coverage_topic, review
    before = get_balance()
    if refresh_existing:
        papers = []
        for paper in candidates:
            result = review(paper)
            if result is None:
                raise RuntimeError('Existing paper no longer meets review criteria')
            papers.append(result)
    else:
        cache_path = DATA.parent / 'review_cache.json'
        cache = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        recent_topics = [coverage_topic(p) for day in history['days']
                         if 0 < (dt.date.fromisoformat(today) - dt.date.fromisoformat(day['date'])).days <= 7
                         for p in day['papers']]
        papers = select(candidates, cache, recent_topics)
    after = get_balance()
    current = {**USAGE, 'balance_before': before, 'balance_after': after, 'balance_change': balance_changes(before, after)}
    # Preserve completed earlier runs on the same date; old runs were not metered.
    previous_runs = previous_today.get('usage_runs', []) if previous_today else []
    runs = previous_runs + [current]
    history['days'].append({'date': today, 'candidates': previous_today.get('candidates', len(candidates)) if refresh_existing else len(candidates), 'papers': papers, 'usage_runs': runs, 'usage': current, 'usage_incomplete': bool(previous_today and (previous_today.get('usage_incomplete') or not previous_runs))})
    ever_recommended = set(history.get('recommended_ids', []))
    ever_recommended.update(p['id'] for day in history['days'] for p in day['papers'])
    if previous_today:
        ever_recommended.update(p['id'] for p in previous_today['papers'])
    history['recommended_ids'] = sorted(ever_recommended)
    ever_titles = set(history.get('recommended_titles', []))
    ever_titles.update(title_key(p.get('title', '')) for day in history['days'] for p in day['papers'])
    if previous_today:
        ever_titles.update(title_key(p.get('title', '')) for p in previous_today['papers'])
    history['recommended_titles'] = sorted(t for t in ever_titles if t)
    DATA.parent.mkdir(parents=True, exist_ok=True)
    DATA.write_text(json.dumps(history, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    render(history)
    if not refresh_existing:
        audit = json.dumps({'date': today, **AUDIT}, ensure_ascii=False, indent=2) + '\n'
        archive = DATA.parent / 'audits'
        archive.mkdir(exist_ok=True)
        (archive / f'{today}.json').write_text(audit, encoding='utf-8')
        (DATA.parent / 'latest_audit.json').write_text(audit, encoding='utf-8')
    print(f'{today}: {len(candidates)} candidates, {len(papers)} selected')


if __name__ == '__main__':
    main()
