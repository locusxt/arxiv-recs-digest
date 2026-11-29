import re
import datetime as dt
import json
import os
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from digest import DATA, balance_changes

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


def prepare(history):
    days = []
    posts = []
    months = {}
    by_date = {d['date']: d for d in history['days']}
    for date in sorted(by_date, reverse=True):
        day = by_date[date]
        entries = []
        for p in day['papers']:
            authors = p.get('authors', [])
            score = p.get('score')
            topic = blog_topic(p)
            entry = dict(p, day=date, heading=p.get('title_zh') or p['title'], topic=topic,
                         topic_id=list(BLOG_TOPICS).index(topic)+1,
                         authors_short='、'.join(authors[:3]) + (' 等' if len(authors)>3 else ''),
                         rating=str((Decimal(str(score))/20).quantize(Decimal('.1'), rounding=ROUND_HALF_UP)) if score is not None else '')
            entries.append(entry)
            posts.append(entry)
        runs = day.get('usage_runs', [])
        if runs:
            latest = runs[-1]
            amounts = '、'.join(f'{str(b["currency"])} {str(b["total_balance"])}' for b in latest.get('balance_after', [])) or '查询失败'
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
                change = f'{direction} {str(item["currency"])} {abs(value)}' if value else f'{str(item["currency"])} 余额持平'
                changes.append(change)
            change = period + '，' + '、'.join(changes) if changes else '缺少可比较的余额记录'
            incomplete = '；此前运行未记录，用量不完整' if day.get('usage_incomplete') else ''
            usage_text = f'本任务已记录 {len(runs)} 次运行，共 {total} tokens（输入 {prompt} / 输出 {completion}）；{change}；当次查询余额 {amounts}{incomplete}。账户变化受结算时间、其他调用和充值影响；失败运行可能未计入。'
        else:
            usage_text = '该日期的用量和余额未记录。'
        issue = dict(date=date, papers=entries, usage=usage_text, candidates=day.get('candidates', 0))
        days.append(issue)
        months.setdefault(date[:7], []).append(issue)
    return dict(posts=posts, recent=days[:3], latest=days[0]['date'] if days else '',
                months=[dict(key=k, days=v) for k,v in months.items()],
                topics=[dict(id=i, name=t, posts=[p for p in posts if p['topic']==t]) for i,t in enumerate(BLOG_TOPICS, 1)])

if __name__ == '__main__':
    history = json.loads(Path(os.environ.get('BLOG_HISTORY', DATA)).read_text())
    print(json.dumps(prepare(history), ensure_ascii=False))
