# Relevance and performance evaluation

From the repository root, with the virtual environment active:

```sh
python -m tools.evaluate collect evaluation/runs/baseline
# Independently label every row in judgments.csv: 0 irrelevant, 1 relevant, 2 highly relevant.
python -m tools.evaluate score evaluation/runs/baseline
```

Twenty queries are in `queries.json`. Collection uses the actual 200 arXiv / 100
Semantic Scholar relevance candidates, same shared rate limiters/retries and
SQLite cache as the API. The baseline retains S2's original ranks; fused ranks
use RRF k=60. Neither list freezes positions during offline evaluation. The
pooled top tens are presented in hash order to reduce source/rank bias. Metrics
are macro-averaged Precision@10 (grades 1–2 count relevant) and nDCG@10 (gain
2^grade−1, ideal ordering from judged pool). Fewer than ten results leave empty
positions nonrelevant. This evaluates pooled relevance, not corpus-wide recall.

`performance.json` records cold first-result/complete and warm p50/p95, cache
hits, provider HTTP attempt success ratios, CPU seconds and peak process RSS.
Run on the intended VM for deployment figures. Repeat with a fresh directory
for a fresh snapshot. Provider failures invalidate a two-provider quality
comparison; the score command refuses those runs. No LLM-generated labels or
invented quality scores are used. Reviewers should use abstracts, not title only.

The `collect` command above preserves the original arXiv/S2 comparison; it is
not a benchmark of the default three-source configuration. New source smoke
results are in `catalogs-2026-11-09-smoke.json`, with real per-source outcomes.
These smoke checks do not measure relevance quality.
