"""Collect 20 real queries, export blind judgments, then score both rankings.

Run from the repository: python -m tools.evaluate collect|score DIRECTORY
No API keys are written to artifacts. Blank judgments must be filled by a reviewer.
"""
import asyncio
import csv
import hashlib
import json
import math
import os
from pathlib import Path
import resource
import statistics
import sys
import time

import httpx

from app.search.providers import Arxiv, SemanticScholar
from app.search.ranking import fuse
from app.search.service import SearchService
from app.search.store import Store
from app.search.types import Paper, SearchQuery


def paper_key(p):
    return ('doi:' + p.doi if p.doi else 'arxiv:' + p.arxiv_id if p.arxiv_id else p.source + ':' + p.source_id)


def quality(ranking, judgments):
    grades = [judgments.get(key, 0) for key in ranking[:10]]
    dcg = sum((2**grade - 1) / math.log2(i+2) for i, grade in enumerate(grades))
    ideal = sorted(judgments.values(), reverse=True)[:10]
    idcg = sum((2**grade - 1) / math.log2(i+2) for i, grade in enumerate(ideal))
    return {'precision_at_10': sum(g > 0 for g in grades) / 10,
            'ndcg_at_10': dcg / idcg if idcg else 0}


async def collect(directory):
    queries = json.loads(Path('evaluation/queries.json').read_text())
    measurements, rows = [], []
    start_cpu = time.process_time()
    async with httpx.AsyncClient(timeout=httpx.Timeout(12, connect=4)) as client:
        providers = [Arxiv(client), SemanticScholar(client)]
        service = SearchService(Store(directory / 'cache.sqlite'), providers)
        for i, q in enumerate(queries):
            began = time.perf_counter()
            state, _ = await service.start(SearchQuery(q=q), owner=1)
            first_ms = (time.perf_counter() - began) * 1000
            if state['id'] in service.jobs:
                await service.jobs[state['id']]
            state = service.store.load(state['id'], 1)
            lists = {name: [Paper(**p) for p in papers] for name, papers in state['lists'].items()}
            fused = fuse(lists, SearchQuery(q=q))
            # Use merged IDs on the S2 baseline too, so equivalent papers get the same judgment.
            s2 = sorted((p for p in fused if 'semantic_scholar' in p.ranks), key=lambda p: p.ranks['semantic_scholar'])
            rankings = {'rrf': [paper_key(p) for p in fused[:10]], 'semantic_scholar': [paper_key(p) for p in s2[:10]]}
            measurements.append({'query_id': i, 'query': q, 'first_ms': round(first_ms, 2),
                'complete_ms': round((time.perf_counter()-began)*1000, 2), 'errors': state['errors'],
                'candidates': sum(len(ps) for ps in lists.values()), 'rankings': rankings})
            pool = {paper_key(p): p for p in fused[:10] + s2[:10]}
            # Hash order conceals which ranking supplied each result.
            for key in sorted(pool, key=lambda key: hashlib.sha256(key.encode()).hexdigest()):
                p = pool[key]
                rows.append({'query_id': i, 'query': q, 'paper_id': key, 'title': p.title,
                             'abstract': p.abstract or '', 'url': p.url, 'relevance_0_1_2': ''})
            began = time.perf_counter()
            _, hit = await service.start(SearchQuery(q=q), 1)
            measurements[-1]['warm_ms'] = round((time.perf_counter()-began)*1000, 2)
            measurements[-1]['cache_hit'] = hit
            print(f'{i+1}/{len(queries)}: candidates={measurements[-1]["candidates"]}, errors={list(state["errors"])}', flush=True)
        await service.close()
        usage = resource.getrusage(resource.RUSAGE_SELF)
        perf = {'queries': len(queries), 'cpu_seconds': time.process_time()-start_cpu,
                'peak_rss_mib': usage.ru_maxrss / (1024**2 if sys.platform == 'darwin' else 1024),
                'cache_hit_ratio': sum(m['cache_hit'] for m in measurements)/len(measurements),
                'providers': service.metrics()['providers']}
        for name in ['first_ms', 'complete_ms', 'warm_ms']:
            values = sorted(m[name] for m in measurements)
            perf[name] = {'p50': statistics.median(values), 'p95': values[math.ceil(len(values)*.95)-1]}
        (directory/'performance.json').write_text(json.dumps(perf, indent=2))
    (directory/'rankings.json').write_text(json.dumps(measurements, indent=2))
    with (directory/'judgments.csv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['query_id','query','paper_id','title','abstract','url','relevance_0_1_2'])
        writer.writeheader()
        writer.writerows(rows)


def score(directory):
    rankings = json.loads((directory/'rankings.json').read_text())
    judgments = {}
    with (directory/'judgments.csv').open() as f:
        for row in csv.DictReader(f):
            if row['relevance_0_1_2'] not in ('0','1','2'):
                raise SystemExit('Every pooled paper needs an independent 0/1/2 judgment before scoring.')
            judgments.setdefault(int(row['query_id']), {})[row['paper_id']] = int(row['relevance_0_1_2'])
    if any(row['errors'] for row in rankings):
        raise SystemExit('A fair comparison needs both providers on every query. Resolve provider errors and collect a fresh run.')
    scores = {method: [quality(row['rankings'][method], judgments.get(row['query_id'], {})) for row in rankings]
              for method in ['semantic_scholar','rrf']}
    report = {method: {metric: statistics.mean(s[metric] for s in values) for metric in ['precision_at_10','ndcg_at_10']}
              for method, values in scores.items()}
    (directory/'quality.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    if len(sys.argv) != 3 or sys.argv[1] not in ('collect','score'):
        raise SystemExit('Usage: python -m tools.evaluate collect|score evaluation/runs/NAME')
    directory = Path(sys.argv[2])
    directory.mkdir(parents=True, exist_ok=True)
    if sys.argv[1] == 'collect':
        if (directory/'rankings.json').exists():
            raise SystemExit('Use a fresh directory to avoid overwriting judgments or mixing provider snapshots.')
        asyncio.run(collect(directory))
    else:
        score(directory)
