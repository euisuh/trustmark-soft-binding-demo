"""Embed payload A then B with TrustMark (Q, BCH_5, CPU), decode, and run c2patool on the image alone.

Usage: python demo.py --images images/ [--c2patool PATH] [--out run/results.json]
Payload bits are derived from the image file stem, so the ten gate images
(images/diffusiondb-226.png, ...) reproduce the payloads recorded in results/.
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

import inspect_manifest
from inspect_manifest import probe
from prepare import fetch
from resolver import dhash

SEED = 20261002
SCHEMA_CAPACITIES = {0: 40, 1: 61, 2: 68, 3: 75}


def image_identity(key):
    source, _, image_id = key.rpartition('-')
    return (source, image_id) if source and image_id.isascii() and image_id.isdecimal() else (key, '')


def check_model_files(model_dir, pins):
    """Exit unless every pinned Q-model file in model_dir matches its pinned digest."""
    for name, pin in pins.items():
        if '_rm_' in name:
            continue
        path = Path(model_dir) / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != pin['sha256']:
            raise SystemExit(f'TrustMark model file missing or not matching pin: {path}')


def load_trustmark():
    from trustmark import TrustMark

    records = Path(__file__).with_name('results') / 'model-hashes.json'
    pins = {Path(row['file']).name: row for row in json.loads(records.read_text())}

    class PinnedTrustMark(TrustMark):
        # TrustMark 0.9.2 calls this hook before loading a config or checkpoint.
        def check_and_download(self, filename):
            path = Path(filename)
            pin = pins.get(path.name)
            if pin is None:
                raise SystemExit(f'unpinned TrustMark model file: {path.name}')
            fetch(pin['url'], path, pin['sha256'], pin.get('bytes'))

    # Checkpoints are pickles: verify (download or replace) the files before the library loads them,
    # without relying on it calling the hook for files already on disk.
    package = getattr(sys.modules['trustmark'], '__file__', None)  # test stubs have no file
    model_dir = Path(package).parent / 'models' if package else None
    if model_dir:
        try:
            for name, pin in pins.items():
                if '_rm_' not in name:
                    fetch(pin['url'], model_dir / name, pin['sha256'], pin.get('bytes'))
        except PermissionError as exc:
            raise SystemExit(f'model dir not writable: {model_dir} ({exc})') from None
        except OSError as exc:  # URLError and TimeoutError are OSErrors: report the download, not the directory
            raise SystemExit(f'model download failed: {exc}') from None
    tm = PinnedTrustMark(device='cpu', model_type='Q', encoding_type=TrustMark.Encoding.BCH_5,
                         verbose=False, loadRemover=False)
    if model_dir:  # second layer: the files the library actually used still match
        check_model_files(model_dir, pins)
    return tm


def save_results(path, rows):
    stream = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False)
    pending = Path(stream.name)
    try:
        with stream:
            json.dump(rows, stream, indent=2, sort_keys=True, allow_nan=False)
            stream.write('\n')
        os.chmod(pending, 0o644)  # NamedTemporaryFile is 0600; keep results readable
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def classify(payload, valid, expected):
    if not valid:
        return 'missing'
    return next((k for k, v in expected.items() if payload == v), 'other')


def psnr(a, b):
    import numpy as np
    mse = np.mean((np.asarray(a, dtype=np.float64) - np.asarray(b, dtype=np.float64)) ** 2)
    return None if mse == 0 else float(10 * np.log10(255 ** 2 / mse))


def lpips_fn():
    """LPIPS (AlexNet, lpips 0.1.4 from requirements.txt). Exits if the package is missing."""
    try:
        import lpips
        import numpy as np
        import torch
    except ImportError as exc:
        raise SystemExit(f'lpips is required (pip install -r requirements.txt): {exc}') from None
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
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--images', type=Path, default=Path('images'))
    ap.add_argument('--c2patool', default=None, help='path to c2patool 0.27.22 (optional)')
    ap.add_argument('--out', type=Path, default=Path('run/results.json'))
    ap.add_argument('--limit', type=int, default=None)
    args = ap.parse_args()

    paths = sorted(args.images.glob('*.png'))[:args.limit]
    if not paths:
        ap.error(f'no PNG images in {args.images}')

    import torch
    from PIL import Image
    torch.set_num_threads(2)
    tm = load_trustmark()
    capacity = tm.schemaCapacity()
    if capacity != SCHEMA_CAPACITIES[1]:
        raise SystemExit(f'unexpected TrustMark schema capacity {capacity}, expected {SCHEMA_CAPACITIES[1]}')
    lp = lpips_fn()

    reader_version = None
    if args.c2patool:
        reader_version = inspect_manifest.run_reader(args.c2patool, '--version').stdout.strip()
    args.out.parent.mkdir(parents=True, exist_ok=True)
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
                                 'dhash': f'{dhash(saved):016x}',
                                 'png_sha256': hashlib.sha256(f.read_bytes()).hexdigest(),
                                 'c2patool_returncode': check.get('returncode'),
                                 'c2patool_active_manifest': check.get('active_manifest'),
                                 'c2patool_status': check['status'],
                                 'c2patool_version': reader_version}
                if check['status'] == 'error':
                    stages[stage]['c2patool_diagnostic'] = check
                if stage != 'clean':
                    stages[stage]['psnr_db_vs_clean'] = psnr(saved, x)
                    stages[stage]['lpips_alex_vs_clean'] = lp(x, saved)
            source, image_id = image_identity(key)
            results.append({'key': key, 'source': source, 'id': image_id, 'stages': stages})
            save_results(args.out, results)
            print(key, {s: v['classification'] for s, v in stages.items()}, flush=True)
    n = len(results)
    b = sum(r['stages']['A_then_B']['classification'] == 'B' for r in results)
    print(f'B recovered exactly after A then B: {b}/{n}')
    if args.c2patool:
        statuses = [r['stages']['A_then_B']['c2patool_status'] for r in results]
        print(f"c2patool after A then B: {statuses.count('present')} present, "
              f"{statuses.count('absent')} absent, {statuses.count('error')} errors")


if __name__ == '__main__':
    main()
