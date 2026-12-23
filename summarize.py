"""Print a per-image table and per-source bootstrap summary from a results file.

Usage: python summarize.py [results/gate-results.json]
Bootstrap: 5,000 paired image resamples, seed 20261002, percentile indices 124 and 4874.
"""
import json
import random
import statistics
import sys
from pathlib import Path

SEED = 20261002


def bootstrap(values):
    rng = random.Random(SEED)
    reps = sorted(statistics.mean(rng.choices(values, k=len(values))) for _ in range(5000))
    return statistics.mean(values), reps[124], reps[4874]


def main(path):
    results = json.loads(Path(path).read_text())
    print('| Source | ID | Clean ECC-valid | After A | After A then B | c2patool active manifest (image alone) |')
    print('|---|---:|---|---|---|---|')
    for r in results:
        s = r['stages']
        last = s['A_then_B']
        manifest = last['c2patool_active_manifest'] or last.get('c2patool_status')
        if manifest == 'skipped' or last['c2patool_returncode'] is None:
            manifest = 'not run'
        print(f"| {r['source']} | {r['id']} | {s['clean']['ecc_valid']} | {s['A']['classification']} | "
              f"{last['classification']} | {manifest or 'legacy: no active manifest reported'} |")
    print()
    for source in sorted({r['source'] for r in results}):
        rows = [r for r in results if r['source'] == source]
        b = [int(r['stages']['A_then_B']['classification'] == 'B') for r in rows]
        m, lo, hi = bootstrap(b)
        a = [int(r['stages']['A']['classification'] == 'A') for r in rows]
        print(f'{source}: exact A after A {sum(a)}/{len(a)}; exact B after A then B {sum(b)}/{len(b)}')
        summary = f'{source}: exact B after A then B {m:.0%} [{lo:.0%}, {hi:.0%}] (n={len(rows)})'
        if all(b):
            summary += f'; zero failures in n images has one-sided exact 95% upper bound {1 - 0.05 ** (1 / len(rows)):.2%}'
        print(summary)

    quality(results)


def quality(results):
    """Image quality vs the clean input, for results files that carry it (demo.py adds it)."""
    for stage in ('A', 'A_then_B'):
        for metric in ('psnr_db_vs_clean', 'lpips_alex_vs_clean'):
            v = [r['stages'][stage].get(metric) for r in results]
            if all(x is None for x in v) and not any(metric in r['stages'][stage] for r in results):
                continue  # results file predates quality fields
            nulls = sum(x is None for x in v)
            if nulls:
                reason = 'identical image' if metric == 'psnr_db_vs_clean' else 'not measured'
                print(f'{stage} {metric}: {nulls}/{len(v)} rows null ({reason}), excluded')
                v = [x for x in v if x is not None]
            if not v:
                continue
            m, lo, hi = bootstrap(v)
            print(f'{stage} {metric}: mean {m:.4f}, SD {statistics.stdev(v) if len(v) > 1 else float("nan"):.4f}, median {statistics.median(v):.4f}, '
                  f'min {min(v):.4f}, max {max(v):.4f}, bootstrap 95% CI of mean [{lo:.4f}, {hi:.4f}] (n={len(v)})')


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv) > 1 else 'results/gate-results.json')
