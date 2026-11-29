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
    if not refresh_existing:
        audit = json.dumps({'date': today, **AUDIT}, ensure_ascii=False, indent=2) + '\n'
        archive = DATA.parent / 'audits'
        archive.mkdir(exist_ok=True)
        (archive / f'{today}.json').write_text(audit, encoding='utf-8')
        (DATA.parent / 'latest_audit.json').write_text(audit, encoding='utf-8')
    print(f'{today}: {len(candidates)} candidates, {len(papers)} selected')


if __name__ == '__main__':
    main()
