"""Download the five DiffusionDB (CC0) gate images into images/. DIV2K is not downloaded here.

DIV2K is licensed for academic research use; download DIV2K_valid_HR.zip yourself from
https://data.vision.ee.ethz.ch/cvl/DIV2K/ and use --div2k-zip to extract the five gate images.
Each image is converted to RGB and shrunk to fit 512x512 (LANCZOS), as in the original run.
Needs the shard(s) from Hugging Face (about 290 MB each).
"""
import argparse
import hashlib
import json
import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REV = 'b8d0f99b3a58f59185e5d8a827c753d5ca5de340'
# Git LFS object digests from the pinned dataset revision.
SHARD_SHA256 = (
    'ef84250fce94a744726ff654fd09f85753ce51ff9bfe5721f62ea91973bb6d17',
    '64293d8e01eadcda906d9dc420bcd4de82ec7fe03e313b0fb89c7244e2f25404',
)
DDB_IDS = [226, 756, 466, 216, 250]
DIV2K_IDS = [881, 865, 877, 805, 830]
# Widened set: the five gate images plus 35 more drawn from the same 1,000-image CC0 subset.
ROOT = Path(__file__).resolve().parent
_WIDE = json.loads((ROOT / 'results/wide-inputs.json').read_text())
# Recorded set (results/wide-inputs.json); test_demo asserts it equals the seeded sample.
EXTRA_DDB_IDS = sorted(int(i['key'].rpartition('-')[2]) for i in _WIDE if i['key'].startswith('diffusiondb-')
                       and int(i['key'].rpartition('-')[2]) not in DDB_IDS)
GATE_INPUTS = {f"{i['source']}-{i['id']}": i
               for i in json.loads((ROOT / 'results/gate-inputs.json').read_text())}
EXPECTED = {i['key']: i['pixel_sha256'] for i in _WIDE}
EXPECTED.update({key: i['pixel_sha256'] for key, i in GATE_INPUTS.items()})
MAX_DIV2K_BYTES = 32 * 1024 * 1024


def sha256(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


class _Capped:
    """Read-only wrapper that aborts once more than max_bytes (if set) has been read."""

    def __init__(self, stream, max_bytes, url):
        self.stream, self.left, self.url = stream, max_bytes, url

    def read(self, n):
        data = self.stream.read(n)
        if self.left is not None:
            self.left -= len(data)
            if self.left < 0:
                raise SystemExit(f'download exceeds size limit: {self.url}')
        return data


def fetch(url, path, expected_sha256, max_bytes=None):
    if path.exists() and sha256(path) == expected_sha256:
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    print('download', url, flush=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.part', delete=False) as f:
        part = Path(f.name)
    try:
        with urllib.request.urlopen(url, timeout=180) as r, part.open('wb') as f:
            shutil.copyfileobj(_Capped(r, max_bytes, url), f, 1 << 20)
        if sha256(part) != expected_sha256:
            raise SystemExit(f'SHA-256 mismatch for {url}')
        part.replace(path)
    finally:
        part.unlink(missing_ok=True)
    return path


def save(raw, key, out, allow_mismatch=False):
    import io
    from PIL import Image
    if key in GATE_INPUTS and hashlib.sha256(raw).hexdigest() != GATE_INPUTS[key]['original_sha256']:
        raise SystemExit(f'{key}: original SHA-256 mismatch')
    im = Image.open(io.BytesIO(raw)).convert('RGB')
    im.thumbnail((512, 512), Image.Resampling.LANCZOS)
    got = hashlib.sha256(im.tobytes()).hexdigest()
    if key in EXPECTED:
        if got != EXPECTED[key] and not allow_mismatch:
            raise SystemExit(f'{key}: pixel SHA-256 mismatch (expected {EXPECTED[key]}, got {got})')
        print(key, 'pixels match recorded run' if got == EXPECTED[key] else 'PIXELS DIFFER from recorded run')
    else:
        print(key, 'pixel_sha256', got)
    im.save(out / f'{key}.png', format='PNG', compress_level=6)


def read_div2k(archive, image_id):
    member = archive.getinfo(f'DIV2K_valid_HR/{image_id:04d}.png')
    if member.file_size > MAX_DIV2K_BYTES:
        raise SystemExit(f'{member.filename}: exceeds DIV2K size limit')
    with archive.open(member) as stream:
        raw = stream.read(MAX_DIV2K_BYTES + 1)
    if len(raw) > MAX_DIV2K_BYTES:
        raise SystemExit(f'{member.filename}: exceeds DIV2K size limit')
    return raw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', type=Path, default=Path('images'))
    ap.add_argument('--cache', type=Path, default=Path('cache'))
    ap.add_argument('--div2k-zip', type=Path, default=None)
    ap.add_argument('--wide', action='store_true', help='also extract the 35 extra DiffusionDB images (40 total)')
    ap.add_argument('--allow-mismatch', action='store_true', help='save images whose pixel hashes differ')
    args = ap.parse_args()
    ids = DDB_IDS + (EXTRA_DDB_IDS if args.wide else [])
    import pyarrow.parquet as pq
    args.out.mkdir(parents=True, exist_ok=True)
    start = 0
    for shard, digest in enumerate(SHARD_SHA256):
        url = f'https://huggingface.co/datasets/poloclub/diffusiondb/resolve/{REV}/2m_first_1k/train-{shard:05d}-of-00002.parquet'
        table = pq.read_table(fetch(url, args.cache / f'diffusiondb-{shard}.parquet', digest), columns=['image'])
        for i in ids:
            if start <= i < start + len(table):
                save(table['image'][i - start].as_py()['bytes'], f'diffusiondb-{i}', args.out, args.allow_mismatch)
        start += len(table)
    if args.div2k_zip:
        with zipfile.ZipFile(args.div2k_zip) as z:
            for i in DIV2K_IDS:
                save(read_div2k(z, i), f'div2k-{i}', args.out, args.allow_mismatch)


if __name__ == '__main__':
    main()
