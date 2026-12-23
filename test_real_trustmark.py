"""Runs only where trustmark==0.9.2 is installed (see the real-trustmark CI job)."""
import importlib.util
import io
import unittest
from pathlib import Path
from unittest.mock import patch

import demo
import prepare


@unittest.skipUnless(importlib.util.find_spec('trustmark'), 'trustmark not installed')
class RealTrustMarkPinning(unittest.TestCase):
    def test_tampered_checkpoint_is_rejected_even_if_hook_is_skipped(self):
        import trustmark
        demo.load_trustmark()  # downloads and verifies the real pinned files
        ckpt = Path(trustmark.__file__).parent / 'models' / 'decoder_Q.ckpt'
        self.assertTrue(ckpt.is_file(), ckpt)
        ckpt.write_bytes(b'tampered')
        with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(b'tampered')):
            with self.assertRaises(SystemExit):
                demo.load_trustmark()
        with patch.object(demo, 'fetch', lambda *a: None):  # hook disabled: post-load check must catch it
            with self.assertRaisesRegex(SystemExit, 'not matching pin'):
                demo.load_trustmark()


if __name__ == '__main__':
    unittest.main()
