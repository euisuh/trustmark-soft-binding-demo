import copy
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import inspect_manifest
import prepare
import verify
from demo import classify
from summarize import bootstrap


class VerificationTests(unittest.TestCase):
    def test_recorded_payloads(self):
        self.assertEqual(verify.verify(verify.GATE), (10, 10, 0))
        self.assertEqual(verify.verify(verify.ROOT / 'results/wide-results.json'), (40, 0, 40))

    def test_historical_gate_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'copy.json'
            path.write_bytes(verify.GATE.read_bytes())
            self.assertEqual(verify.verify(path), (10, 10, 0))

    def test_invalid_clean_and_reader_controls(self):
        good = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        for name, edits, error in [
            ('clean', {'classification': 'A', 'ecc_valid': True,
                       'payload': good[0]['stages']['A']['payload']}, 'matched a registered payload'),
            ('clean', {'c2patool_status': 'error'}, 'did not establish manifest absence'),
            ('A', {'c2patool_returncode': True, 'c2patool_status': 'absent'},
             'did not establish manifest absence'),
        ]:
            with self.subTest(stage=name, edits=edits), tempfile.TemporaryDirectory() as tmp:
                rows = copy.deepcopy(good)
                rows[0]['stages'][name].update(edits)
                path = Path(tmp) / 'results.json'
                path.write_text(json.dumps(rows))
                with self.assertRaisesRegex(SystemExit, error):
                    verify.verify(path)

    def test_fresh_reader_absence_requires_evidence_for_both_stages(self):
        rows = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        stages = rows[0]['stages']
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'results.json'
            for name in ('A', 'A_then_B'):
                stages[name].update(c2patool_returncode=1, c2patool_status='absent')
            path.write_text(json.dumps(rows))
            self.assertEqual(verify.verify(path), (1, 1, 0))
            stages['A_then_B'].pop('c2patool_status')
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'did not establish manifest absence'):
                verify.verify(path)

    def test_rejects_invalid_results(self):
        good = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        for reason in ('empty', 'duplicate', 'payload', 'ecc', 'manifest', 'reader error'):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                rows = copy.deepcopy(good)
                stage = rows[0]['stages']['A']
                if reason == 'empty':
                    rows.clear()
                elif reason == 'duplicate':
                    rows.extend(good)
                elif reason == 'payload':
                    stage['payload'] = '0' * 61
                elif reason == 'ecc':
                    stage['ecc_valid'] = 'true'
                elif reason == 'manifest':
                    stage['c2patool_active_manifest'] = 'present'
                else:
                    stage.update(c2patool_returncode=-1, c2patool_status='error')
                path = Path(tmp) / 'results.json'
                path.write_text(json.dumps(rows))
                with self.assertRaises(SystemExit):
                    verify.verify(path)

    def test_classification_and_bootstrap(self):
        expected = {'A': '01', 'B': '10'}
        for bits, valid, label in [('01', True, 'A'), ('10', True, 'B'),
                                   ('11', True, 'other'), ('01', False, 'missing')]:
            self.assertEqual(classify(bits, valid, expected), label)
        self.assertEqual(bootstrap([1] * 5), (1, 1, 1))


class ReaderTests(unittest.TestCase):
    def test_version_failure(self):
        args = ['inspect_manifest.py', '--reader', 'reader', '--signed', 'C.jpg',
                '--unsigned', 'image.jpg']
        output = io.StringIO()
        failure = subprocess.CompletedProcess(['reader', '--version'], 1, '', 'failed')
        with patch('sys.argv', args), patch('sys.stdout', output), patch.object(
                inspect_manifest, 'run_reader', return_value=failure) as read:
            self.assertEqual(inspect_manifest.main(), 1)
        read.assert_called_once_with('reader', '--version')
        record, = json.loads(output.getvalue())
        self.assertIs(record['passed'], False)
        self.assertIn('non-zero exit status 1', record['error'])

    def test_recorded_reader_controls_require_matching_outcomes(self):
        path = verify.ROOT / 'results/reader-controls.json'
        verify.verify_reader_controls(path)
        records = verify.load(path)
        records[0]['unsigned']['returncode'] = True
        with tempfile.TemporaryDirectory() as tmp:
            altered = Path(tmp) / path.name
            altered.write_text(json.dumps(records))
            with self.assertRaisesRegex(SystemExit, 'unexpected unsigned reader control'):
                verify.verify_reader_controls(altered)

    def test_reader_outcomes(self):
        report = json.dumps({'active_manifest': 'id', 'manifests': {'id': {}}})
        for rc, stdout, stderr, status in [
            (0, report, '', 'present'),
            (1, '', 'Error: No claim found\n', 'absent'),
            (1, '', 'Error: permission denied', 'error'),
            (1, report, '', 'error'),
            (0, '[]', '', 'error'),
            (0, '{', '', 'error'),
        ]:
            with self.subTest(rc=rc, stdout=stdout, stderr=stderr):
                run = subprocess.CompletedProcess([], rc, stdout, stderr)
                with patch.object(inspect_manifest, 'run_reader', return_value=run):
                    self.assertEqual(inspect_manifest.probe('reader', Path('sample.png'))['status'], status)

    def test_reader_startup_and_timeout(self):
        for error in (FileNotFoundError('missing reader'), subprocess.TimeoutExpired('reader', 90)):
            with patch.object(inspect_manifest, 'run_reader', side_effect=error):
                result = inspect_manifest.probe('reader', Path('sample.png'))
                self.assertEqual(result['returncode'], -1)
                self.assertEqual(result['status'], 'error')
                self.assertTrue(result['diagnostic'])


class PreparationTests(unittest.TestCase):
    def test_replaces_corrupt_cache_and_reuses_valid_cache(self):
        contents = b'shard'
        digest = hashlib.sha256(contents).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'shard'
            path.write_bytes(b'partial')
            with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(contents)) as get:
                self.assertEqual(prepare.fetch('url', path, digest), path)
                self.assertEqual(path.read_bytes(), contents)
                self.assertEqual(prepare.fetch('url', path, digest), path)
                get.assert_called_once()
            self.assertEqual(list(Path(tmp).iterdir()), [path])

    def test_fails_without_caching_bad_or_interrupted_download(self):
        digest = hashlib.sha256(b'shard').hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'shard'
            with patch.object(prepare.urllib.request, 'urlopen', side_effect=lambda *a, **kw: io.BytesIO(b'partial')):
                with self.assertRaisesRegex(SystemExit, 'SHA-256 mismatch'):
                    prepare.fetch('url', path, digest)
                with patch.object(prepare.shutil, 'copyfileobj', side_effect=OSError('interrupted')):
                    with self.assertRaisesRegex(OSError, 'interrupted'):
                        prepare.fetch('url', path, digest)
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_both_pixel_hash_manifests_are_loaded(self):
        self.assertEqual(len(prepare.EXPECTED), 45)
        self.assertIn('diffusiondb-13', prepare.EXPECTED)
        self.assertIn('div2k-881', prepare.EXPECTED)
