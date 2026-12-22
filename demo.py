"""Embed payload A then B with TrustMark (Q, BCH_5, CPU), decode, and run c2patool on the image alone.

Usage: python demo.py --images images/ [--c2patool PATH] [--out run/results.json]
Payload bits are derived from the image file stem, so the ten gate images
(images/diffusiondb-226.png, ...) reproduce the payloads recorded in results/.
"""
import argparse
import hashlib
import json
import tempfile
from pathlib import Path

from inspect_manifest import probe

SEED = 20261002


def classify(payload, valid, expected):
    if not valid:
        return 'missing'
    return next((k for k, v in expected.items() if payload == v), 'other')


def psnr(a, b):
    import numpy as np
    mse = np.mean((np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)) ** 2)
    return float('inf') if mse == 0 else float(10 * np.log10(255 ** 2 / mse))


def lpips_fn():
    """LPIPS (AlexNet, lpips 0.1.4 from requirements.txt), or None if the package is missing."""
    try:
        import lpips
        import numpy as np
        import torch
    except ImportError:
        return None
    net = lpips.LPIPS(net='alex', verbose=False).eval()

    def dist(a, b):
        t = [torch.from_numpy(np.asarray(im, dtype=np.float32) / 127.5 - 1).permute(2, 0, 1)[None] for im in (a, b)]
        with torch.no_grad():
            return float(net(*t).item())
    return dist


def payload_bits(key, role, capacity):
    raw = hashlib.sha256(f'i7:{SEED}:{key.replace("-", ":", 1)}:{role}'.encode()).digest()
    return ''.join(f'{b:08b}' for b in raw)[:capacity]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--images', type=Path, default=Path('images'))
    ap.add_argument('--c2patool', default=None, help='path to c2patool 0.27.22 (optional)')
    ap.add_argument('--out', type=Path, default=Path('run/results.json'))
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args()

    import torch
    from PIL import Image
    from trustmark import TrustMark
    torch.set_num_threads(2)
    tm = TrustMark(device='cpu', model_type='Q', encoding_type=TrustMark.Encoding.BCH_5, verbose=False)
    capacity = tm.schemaCapacity()
    assert capacity == 61, capacity
    lp = lpips_fn()

    paths = sorted(args.images.glob('*.png'))[:args.limit]
    assert paths, f'no PNG images in {args.images}'
    results = []
    with tempfile.TemporaryDirectory() as tmp:
        for p in paths:
            key = p.stem
            expected = {r: payload_bits(key, r, capacity) for r in ('A', 'B')}
            x = Image.open(p).convert('RGB')
            y = tm.encode(x, expected['A'], MODE='binary', WM_STRENGTH=1.0)
            z = tm.encode(y, expected['B'], MODE='binary', WM_STRENGTH=1.0)
            stages = {}
            for stage, im in (('clean', x), ('A', y), ('A_then_B', z)):
                f = Path(tmp) / f'{key}-{stage}.png'
                im.save(f, format='PNG', compress_level=6)
                # Decode (and measure quality) from the saved PNG, not the in-memory image.
                saved = Image.open(f).convert('RGB')
                assert saved.size == x.size, (key, stage, saved.size, x.size)
                payload, valid, schema = tm.decode(saved, MODE='binary')
                check = probe(args.c2patool, f) if args.c2patool else {'status': 'skipped'}
                stages[stage] = {'payload': payload, 'ecc_valid': bool(valid), 'schema': int(schema),
                                 'classification': classify(payload, valid, expected),
                                 'png_sha256': hashlib.sha256(f.read_bytes()).hexdigest(),
                                 'c2patool_returncode': check.get('returncode'),
                                 'c2patool_active_manifest': check.get('active_manifest'),
                                 'c2patool_status': check['status']}
                if check['status'] == 'error':
                    stages[stage]['c2patool_diagnostic'] = check
                if stage != 'clean':
                    stages[stage]['psnr_db_vs_clean'] = psnr(saved, x)
                    stages[stage]['lpips_alex_vs_clean'] = lp(x, saved) if lp else None
            results.append({'key': key, 'source': key.split('-')[0], 'id': key.split('-')[1], 'stages': stages})
            print(key, {s: v['classification'] for s, v in stages.items()}, flush=True)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(results, indent=2, sort_keys=True) + '\n')
    n = len(results)
    b = sum(r['stages']['A_then_B']['classification'] == 'B' for r in results)
    print(f'B recovered exactly after A then B: {b}/{n}')
    if args.c2patool:
        statuses = [r['stages']['A_then_B']['c2patool_status'] for r in results]
        print(f"c2patool after A then B: {statuses.count('present')} present, "
              f"{statuses.count('absent')} absent, {statuses.count('error')} errors")


if __name__ == '__main__':
    main()
