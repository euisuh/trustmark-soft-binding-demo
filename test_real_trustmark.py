"""Runs only where trustmark==0.9.2 is installed (see the real-trustmark CI job)."""
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import demo
import prepare
import verify


@unittest.skipUnless(importlib.util.find_spec('trustmark'), 'trustmark not installed')
class RealTrustMarkPinning(unittest.TestCase):
    def test_tampered_checkpoint_is_rejected_even_if_hook_is_skipped(self):
        import trustmark
        demo.load_trustmark()  # downloads and verifies the real pinned files
        ckpt = Path(trustmark.__file__).parent / 'models' / 'decoder_Q.ckpt'
        self.assertTrue(ckpt.is_file(), ckpt)
        good = ckpt.read_bytes()
        self.addCleanup(ckpt.write_bytes, good)
        ckpt.write_bytes(b'tampered')
        # Replacement download is also bad: must exit before the library unpickles anything.
        with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(b'tampered')), \
                patch.object(trustmark.TrustMark, 'load_model', side_effect=AssertionError('loaded unverified file')):
            with self.assertRaisesRegex(SystemExit, 'SHA-256 mismatch'):
                demo.load_trustmark()

    def test_a_then_b_overwrite_decodes_b(self):
        import numpy as np
        from PIL import Image
        rng = np.random.default_rng(20261002)
        yy, xx = np.mgrid[0:256, 0:256]
        base = np.stack([xx, yy, (xx + yy) // 2], axis=-1).astype(float)
        img = np.clip(base + rng.normal(0, 12, base.shape), 0, 255).astype('uint8')
        with tempfile.TemporaryDirectory() as tmp:
            images = Path(tmp) / 'images'
            images.mkdir()
            Image.fromarray(img).save(images / 'synthetic-1.png')
            out = Path(tmp) / 'out' / 'results.json'
            with patch.object(sys, 'argv', ['demo.py', '--images', str(images), '--out', str(out)]):
                demo.main()
            stages = json.loads(out.read_text())[0]['stages']
            self.assertEqual(stages['A']['classification'], 'A')
            self.assertEqual(stages['A_then_B']['classification'], 'B')
            for stage in ('A', 'A_then_B'):
                lp = stages[stage]['lpips_alex_vs_clean']
                self.assertIsInstance(lp, float)
                self.assertTrue(0 < lp < 1, lp)
            verify.verify(out, require_exact=True)
            rows = json.loads(out.read_text())
            verify.verify_lookup(rows)  # resolve_checked on pixels the real encoder produced
            a, ab = stages['A']['dhash'], stages['A_then_B']['dhash']
            self.assertLessEqual((int(a, 16) ^ int(ab, 16)).bit_count(), 10, 'default t=10 too small')


if __name__ == '__main__':
    unittest.main()
