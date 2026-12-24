import copy
import hashlib
import io
import json
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import demo
import inspect_manifest
import prepare
import summarize
import verify
from demo import classify
from summarize import bootstrap


class StubTrustMark:
    Encoding = SimpleNamespace(BCH_5=1)

    def __init__(self, **kwargs):
        pass

    def schemaCapacity(self):
        return 61

    def encode(self, image, bits, **kwargs):
        encoded = image.copy()
        for i, bit in enumerate(bits):
            encoded.putpixel((i, 0), (int(bit), 255, 0))
        return encoded

    def decode(self, image, **kwargs):
        pixels = [image.getpixel((i, 0)) for i in range(61)]
        return ''.join(str(pixel[0]) for pixel in pixels), pixels[0][1] == 255, 1


class DemoTests(unittest.TestCase):
    def test_demo_results_verify_and_survive_interruption(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            images = root / 'images'
            images.mkdir()
            for stem in ('photo', 'my-photo-1'):
                Image.new('RGB', (61, 1)).save(images / f'{stem}.png')
            out = root / 'run/results.json'
            args = ['demo.py', '--images', str(images), '--out', str(out)]
            modules = {'torch': SimpleNamespace(set_num_threads=lambda _: None),
                       'trustmark': SimpleNamespace(TrustMark=StubTrustMark)}
            absent = subprocess.CompletedProcess([], 1, '', 'Error: No claim found')
            version = subprocess.CompletedProcess([], 0, 'c2patool 0.27.22\n', '')
            with patch.dict('sys.modules', modules), patch('sys.argv', args), patch('sys.stdout', io.StringIO()), \
                    patch.object(demo, 'lpips_fn', return_value=lambda a, b: 0.01), patch.object(demo, 'psnr', return_value=40), \
                    patch.object(inspect_manifest, 'run_reader', side_effect=lambda b, *a: version if '--version' in a else absent):
                demo.main()
                self.assertEqual(verify.verify(out), (2, 0, 2))
                self.assertEqual([(r['source'], r['id']) for r in verify.load(out)],
                                 [('my-photo', '1'), ('photo', '')])
                args.extend(['--c2patool', 'reader'])
                demo.main()
                self.assertEqual(verify.verify(out), (2, 2, 0))
                with patch.object(demo, 'probe', side_effect=[{'status': 'absent', 'returncode': 1}] * 3 +
                                  [KeyboardInterrupt]):
                    with self.assertRaises(KeyboardInterrupt):
                        demo.main()
                self.assertEqual(verify.verify(out), (1, 1, 0))

    def test_model_hook_rejects_bad_download_before_loading(self):
        class LoadingStub(StubTrustMark):
            def __init__(self, **kwargs):
                self.check_and_download(path)
                self.loaded = path.read_bytes()

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'encoder_Q.ckpt'
            modules = {'trustmark': SimpleNamespace(TrustMark=LoadingStub)}
            with patch.dict('sys.modules', modules), patch.object(
                    prepare.urllib.request, 'urlopen', return_value=io.BytesIO(b'unpinned bytes')):
                with self.assertRaisesRegex(SystemExit, 'SHA-256 mismatch'):
                    demo.load_trustmark()
            self.assertFalse(path.exists())


    def test_post_load_check_rejects_tampered_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'a.ckpt').write_bytes(b'good')
            pins = {'a.ckpt': {'sha256': hashlib.sha256(b'good').hexdigest()}, 'x_rm_Q.ckpt': {'sha256': '0'}}
            demo.check_model_files(tmp, pins)
            (Path(tmp) / 'a.ckpt').write_bytes(b'evil')
            with self.assertRaisesRegex(SystemExit, 'not matching pin'):
                demo.check_model_files(tmp, pins)
            (Path(tmp) / 'a.ckpt').unlink()
            with self.assertRaisesRegex(SystemExit, 'not matching pin'):
                demo.check_model_files(tmp, pins)

    def test_model_files_verified_before_library_loads_them(self):
        order = []

        class Stub(StubTrustMark):
            def __init__(self, **kwargs):
                order.append('load')

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'trustmark.py').write_text('')
            mod = SimpleNamespace(TrustMark=Stub, __file__=str(Path(tmp) / 'trustmark.py'))
            with patch.dict('sys.modules', {'trustmark': mod}), \
                    patch.object(demo, 'fetch', lambda *a: order.append('fetch')), \
                    patch.object(demo, 'check_model_files', lambda *a: order.append('check')):
                demo.load_trustmark()
        self.assertEqual(order[-2:], ['load', 'check'])
        self.assertTrue(order[0] == 'fetch' and 'load' not in order[:-2])

    def test_wide_ids_match_seeded_sample(self):
        import random
        seeded = sorted(random.Random(20261002).sample(sorted(set(range(1000)) - set(prepare.DDB_IDS)), 35))
        self.assertEqual(prepare.EXTRA_DDB_IDS, seeded)

    def test_summarize_reports_null_quality_rows(self):
        rows = [{'stages': {s: {'psnr_db_vs_clean': v} for s in ('A', 'A_then_B')}} for v in (40.0, None, 42.0)]
        out = io.StringIO()
        with patch('sys.stdout', out):
            summarize.quality(rows)
        self.assertIn('A psnr_db_vs_clean: 1/3 rows null (identical image), excluded', out.getvalue())
        self.assertIn('(n=2)', out.getvalue())

    def test_summarize_null_lpips_means_not_measured(self):
        rows = [{'stages': {s: {'lpips_alex_vs_clean': v} for s in ('A', 'A_then_B')}} for v in (0.1, None)]
        out = io.StringIO()
        with patch('sys.stdout', out):
            summarize.quality(rows)
        self.assertIn('A lpips_alex_vs_clean: 1/2 rows null (not measured), excluded', out.getvalue())

    def test_verify_rejects_null_lpips(self):
        rows = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        rows[0]['stages']['A']['lpips_alex_vs_clean'] = None
        rows[0]['stages']['A_then_B']['lpips_alex_vs_clean'] = None
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'results.json'
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'lpips_alex_vs_clean is null'):
                verify.verify(path)

    def test_missing_lpips_exits(self):
        with patch.dict('sys.modules', {'lpips': None}):
            with self.assertRaisesRegex(SystemExit, 'lpips is required'):
                demo.lpips_fn()

    def test_results_file_is_world_readable(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.json'
            demo.save_results(path, [])
            self.assertEqual(path.stat().st_mode & 0o777, 0o644)

    def test_resolver_overwrite_forgery_and_mitigation(self):
        from resolver import Resolver
        r = Resolver()
        a, b = '1' * 61, '0' * 61
        r.register(a, 'manifest-A', 1)
        r.register(b, 'manifest-B', 2)  # attacker registers B, then overwrites image A with B
        self.assertEqual(r.resolve(b), 'manifest-B')  # forged binding resolves
        self.assertEqual(r.resolve('x'), None)
        r.register(b, 'manifest-late', 3)
        self.assertEqual(r.resolve_all(b), ['manifest-B', 'manifest-late'])  # conflict visible, earliest first

    def test_resolve_checked_detects_overwrite(self):
        """A registered with the clean image, attacker registers B with the A-then-B image: querying B flags A."""
        import random
        from PIL import Image
        from resolver import Resolver, dhash
        rng = random.Random(1)
        clean = Image.effect_noise((64, 64), 40).resize((256, 256))
        marked = clean.point(lambda v: min(255, max(0, v + rng.choice((-2, 0, 2)))))  # small pixel change, like a watermark
        other = Image.effect_noise((64, 64), 40).resize((256, 256))
        r = Resolver()
        a, b = '1' * 61, '0' * 61
        r.register(a, 'manifest-A', 1, dhash(clean))
        r.register(b, 'manifest-B', 2, dhash(marked))
        r.register('c' * 61, 'manifest-C', 3, dhash(other))
        manifest, own_at, conflicts = r.resolve_checked(b, dhash(marked))
        self.assertEqual(manifest, 'manifest-B')  # forged binding still resolves ...
        self.assertEqual((own_at, conflicts), (2, [(1, 'manifest-A')]))  # ... but the earlier look-alike is surfaced
        self.assertEqual(r.resolve_all(b), ['manifest-B'])  # resolve_all alone sees no conflict
        self.assertEqual(r.resolve_checked('c' * 61, dhash(other))[2], [])  # unrelated image: no false conflict
        self.assertEqual(r.resolve_checked('missing', dhash(other))[:2], (None, None))

    def test_resolve_checked_reports_attacker_registered_first(self):
        """Look-alikes are unfiltered: the caller sees the timestamps and decides who is the owner."""
        from PIL import Image
        from resolver import Resolver, dhash
        img = Image.effect_noise((64, 64), 40).resize((256, 256))
        r = Resolver()
        r.register('0' * 61, 'attacker', 1, dhash(img))
        r.register('1' * 61, 'owner', 5, dhash(img))
        _, own_at, conflicts = r.resolve_checked('1' * 61, dhash(img))
        self.assertEqual((own_at, conflicts), (5, [(1, 'attacker')]))  # conflict predates the queried registration

    def test_resolver_computes_fingerprint_from_image_and_survives_equal_timestamps(self):
        from PIL import Image
        from resolver import Resolver
        img = Image.effect_noise((64, 64), 40).resize((256, 256))
        r = Resolver()
        r.register('0' * 61, {'who': 'x'}, 1, image=img)  # dict manifests are not orderable
        r.register('2' * 61, {'who': 'y'}, 1, image=img)
        r.register('1' * 61, 'owner', 5, image=img)
        _, _, conflicts = r.resolve_checked('1' * 61, image=img)
        self.assertEqual([at for at, _ in conflicts], [1, 1])

    def test_resolve_checked_evaded_by_horizontal_flip(self):
        """Known limit: dhash has no flip invariance, so a mirrored re-embed is not flagged."""
        from PIL import Image, ImageOps
        from resolver import Resolver, dhash
        clean = Image.effect_noise((64, 64), 40).resize((256, 256))
        r = Resolver()
        r.register('1' * 61, 'manifest-A', 1, dhash(clean))
        flipped = ImageOps.mirror(clean)
        r.register('0' * 61, 'manifest-B', 2, dhash(flipped))
        self.assertEqual(r.resolve_checked('0' * 61, dhash(flipped))[2], [])

    def test_offline_model_download_is_not_reported_as_unwritable(self):
        import urllib.error
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / '__init__.py'
            modules = {'trustmark': SimpleNamespace(TrustMark=StubTrustMark, __file__=str(pkg))}
            with patch.dict('sys.modules', modules), \
                    patch.object(demo, 'fetch', side_effect=urllib.error.URLError('offline')):
                with self.assertRaisesRegex(SystemExit, 'model download failed: .*offline'):
                    demo.load_trustmark()

    def test_unwritable_model_dir_exits_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = Path(tmp) / '__init__.py'
            modules = {'trustmark': SimpleNamespace(TrustMark=StubTrustMark, __file__=str(pkg))}
            with patch.dict('sys.modules', modules), patch.object(demo, 'fetch', side_effect=PermissionError('denied')):
                with self.assertRaisesRegex(SystemExit, 'model dir not writable: .*models'):
                    demo.load_trustmark()

    def test_psnr_is_none_for_identical_images(self):
        try:
            import numpy  # noqa: F401
        except ImportError:
            self.skipTest('numpy missing')
        self.assertIsNone(demo.psnr([[1, 2]], [[1, 2]]))


class VerificationTests(unittest.TestCase):
    def run_demo_with_probe(self, check):
        from PIL import Image

        with tempfile.TemporaryDirectory() as tmp:
            images = Path(tmp) / 'images'
            images.mkdir()
            Image.new('RGB', (61, 1)).save(images / 'photo.png')
            out = Path(tmp) / 'results.json'
            args = ['demo.py', '--images', str(images), '--out', str(out), '--c2patool', 'reader']
            modules = {'torch': SimpleNamespace(set_num_threads=lambda _: None),
                       'trustmark': SimpleNamespace(TrustMark=StubTrustMark)}
            with patch.dict('sys.modules', modules), patch('sys.argv', args), patch('sys.stdout', io.StringIO()), \
                    patch.object(demo, 'lpips_fn', return_value=lambda a, b: 0.01), patch.object(demo, 'psnr', return_value=40), \
                    patch.object(demo, 'probe', return_value=check), \
                    patch.object(inspect_manifest, 'run_reader',
                                 return_value=subprocess.CompletedProcess([], 0, 'c2patool 0.27.22\n', '')):
                demo.main()
            return verify.load(out), self.write_rows(tmp, verify.load(out))

    def test_c2patool_present_is_rejected(self):
        present = {'status': 'present', 'returncode': 0, 'active_manifest': 'urn:c2pa:x'}
        rows, _ = self.run_demo_with_probe(present)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, 'c2patool returned an active manifest'):
                verify.verify(self.write_rows(tmp, rows))

    def test_c2patool_error_is_stored_and_rejected(self):
        error = {'status': 'error', 'returncode': 2, 'diagnostic': 'boom'}
        rows, _ = self.run_demo_with_probe(error)
        self.assertEqual(rows[0]['stages']['A']['c2patool_diagnostic'], error)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, 'c2patool did not establish manifest absence'):
                verify.verify(self.write_rows(tmp, rows))

    def test_require_exact_needs_path(self):
        with patch('sys.argv', ['verify.py', '--require-exact']):
            with self.assertRaisesRegex(SystemExit, 'needs a results path'):
                verify.main()

    def test_recorded_decodes_resolve_to_attacker_manifest(self):
        rows = verify.load(verify.ROOT / 'results/wide-results.json')
        verify.verify_lookup(rows)
        bad = copy.deepcopy(rows[:1])
        bad[0]['stages']['A_then_B']['payload'] = bad[0]['stages']['A']['payload']
        with self.assertRaisesRegex(SystemExit, 'do not resolve A then B'):
            verify.verify_lookup(bad)

    def dhash_rows(self, a_to_b=2, other_dist=30):
        """Two fake rows: A and A-then-B fingerprints differ by a_to_b bits; the two images differ by other_dist."""
        rows = copy.deepcopy(verify.load(verify.ROOT / 'results/wide-results.json')[:2])
        base = [0, (1 << other_dist) - 1]
        for row, b in zip(rows, base):
            for name, bits in (('clean', b), ('A', b), ('A_then_B', b ^ ((1 << a_to_b) - 1))):
                row['stages'][name]['dhash'] = f'{bits:016x}'
        return rows

    def test_dhash_lookup_and_summary(self):
        rows = self.dhash_rows()
        verify.verify_lookup(rows)
        output = io.StringIO()
        with patch('sys.stdout', output):
            summarize.fingerprints(rows)
        self.assertIn('overwrite detected 2/2', output.getvalue())
        self.assertIn('false conflicts 0/2', output.getvalue())

    def test_dhash_lookup_fails_when_overwrite_not_detected(self):
        with self.assertRaisesRegex(SystemExit, 'resolve_checked missed'):
            verify.verify_lookup(self.dhash_rows(a_to_b=20))

    def test_summary_omits_fingerprints_without_dhash(self):
        output = io.StringIO()
        with patch('sys.stdout', output):
            summarize.fingerprints(verify.load(verify.ROOT / 'results/wide-results.json'))
        self.assertEqual(output.getvalue(), '')

    def test_dhash_must_be_hex(self):
        rows = self.dhash_rows()
        rows[0]['stages']['A']['dhash'] = 'xyz'
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'r.json'
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'dhash must be 16'):
                verify.verify(path)

    def test_every_path_is_checked_and_unknown_flags_rejected(self):
        wide = str(verify.ROOT / 'results/wide-results.json')
        with patch('sys.argv', ['verify.py', wide, '/nonexistent.json']), patch('sys.stdout', io.StringIO()):
            with self.assertRaises(OSError):  # __main__ turns this into exit 'invalid results: ...'
                verify.main()
        with patch('sys.argv', ['verify.py', '--bogus']), patch('sys.stderr', io.StringIO()):
            with self.assertRaises(SystemExit):
                verify.main()

    def test_readme_quality_table_matches_recorded_summary(self):
        import re
        summary = (verify.ROOT / 'results/wide-summary.txt').read_text()
        readme = (verify.ROOT / 'README.md').read_text()
        names = {'psnr_db_vs_clean': ('PSNR (dB)', 2), 'lpips_alex_vs_clean': ('LPIPS', 4)}
        stages = {'A': 'After A', 'A_then_B': 'After A then B'}
        pattern = re.compile(r'^(A|A_then_B) (\w+): mean ([\d.]+), SD ([\d.]+), median ([\d.]+), min ([\d.]+), '
                             r'max ([\d.]+), bootstrap 95% CI of mean \[([\d.]+), ([\d.]+)\]', re.M)
        found = pattern.findall(summary)
        self.assertEqual(len(found), 4)
        for stage, metric, *nums in found:
            label, digits = names[metric]
            m, sd, med, lo, hi, ci_lo, ci_hi = (f'{float(x):.{digits}f}' for x in nums)
            row = f'| {stages[stage]} | {label} | {m} | {sd} | {med} | {lo} | {hi} | [{ci_lo}, {ci_hi}] |'
            self.assertIn(row, readme)

    def write_rows(self, tmp, rows):
        path = Path(tmp) / 'results.json'
        path.write_text(json.dumps(rows))
        return path

    def test_negative_result_passes_unless_exact_required(self):
        rows = copy.deepcopy(verify.load(verify.ROOT / 'results/wide-results.json')[:1])
        stage = rows[0]['stages']['A_then_B']
        stage.update(payload='0' * 61, ecc_valid=False, classification='missing')
        with tempfile.TemporaryDirectory() as tmp:
            path = self.write_rows(tmp, rows)
            self.assertEqual(verify.verify(path)[0], 1)
            with self.assertRaisesRegex(SystemExit, 'expected exact B'):
                verify.verify(path, require_exact=True)

    def test_wide_key_set_must_match_inputs(self):
        wide = verify.ROOT / 'results/wide-results.json'
        keys = {r['key'] for r in verify.load(wide)}
        self.assertEqual(verify.verify(wide, True, keys)[0], 40)
        with self.assertRaisesRegex(SystemExit, 'differ from'):
            verify.verify(wide, True, keys - {sorted(keys)[0]})

    def test_rejects_bad_quality_values(self):
        good = verify.load(verify.ROOT / 'results/wide-results.json')[:2]
        for reason, value in (('string', '40'), ('bool', True), ('missing-one-row', None)):
            with self.subTest(reason=reason), tempfile.TemporaryDirectory() as tmp:
                rows = copy.deepcopy(good)
                for r in rows:
                    r['stages']['A']['psnr_db_vs_clean'] = 40.0
                if reason == 'missing-one-row':
                    del rows[1]['stages']['A']['psnr_db_vs_clean']
                else:
                    rows[0]['stages']['A']['psnr_db_vs_clean'] = value
                with self.assertRaises(SystemExit):
                    verify.verify(self.write_rows(tmp, rows))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'results.json'
            rows = copy.deepcopy(good[:1])
            rows[0]['stages']['A']['psnr_db_vs_clean'] = 0
            path.write_text(json.dumps(rows).replace('"psnr_db_vs_clean": 0', '"psnr_db_vs_clean": Infinity'))
            with self.assertRaisesRegex(ValueError, 'non-finite'):
                verify.verify(path)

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
                stages[name].update(c2patool_returncode=1, c2patool_status='absent',
                                    c2patool_version='c2patool 0.27.22')
            path.write_text(json.dumps(rows))
            self.assertEqual(verify.verify(path), (1, 1, 0))
            stages['A'].update(c2patool_version='c2patool 0.29.1')
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'pinned c2patool'):
                verify.verify(path)
            stages['A'].update(c2patool_version='c2patool 0.27.22')
            stages['A_then_B'].pop('c2patool_status')
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'did not establish manifest absence'):
                verify.verify(path)

    def test_dhash_must_be_on_both_watermarked_stages_of_a_row(self):
        rows = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        rows[0]['stages']['A']['dhash'] = '0' * 16
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'results.json'
            path.write_text(json.dumps(rows))
            with self.assertRaisesRegex(SystemExit, 'dhash present on only one'):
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
        lo, hi = summarize.clopper_pearson(5, 5)
        self.assertAlmostEqual(lo, 0.025 ** 0.2, places=6)
        self.assertEqual(hi, 1.0)
        self.assertEqual(summarize.clopper_pearson(0, 5)[0], 0.0)
        lo, hi = summarize.clopper_pearson(3, 10)  # known value 0.0667-0.6525
        self.assertAlmostEqual(lo, 0.0667, places=3)
        self.assertAlmostEqual(hi, 0.6525, places=3)

    def test_rejects_bad_identity_and_ecc_payload_length(self):
        good = verify.load(verify.ROOT / 'results/wide-results.json')[:1]
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'results.json'
            for field in ('source', 'id'):
                rows = copy.deepcopy(good)
                rows[0][field] = 'wrong'
                path.write_text(json.dumps(rows))
                with self.assertRaisesRegex(SystemExit, 'source or ID'):
                    verify.verify(path)
            good[0]['stages']['clean'].update(payload='1', ecc_valid=True, schema=1, classification='other')
            path.write_text(json.dumps(good))
            with self.assertRaisesRegex(SystemExit, 'payload does not match schema'):
                verify.verify(path)

    def test_summary_omits_zero_failure_bound_after_failure(self):
        rows = verify.load(verify.GATE)[:1]
        rows[0]['stages']['A_then_B']['classification'] = 'missing'
        with tempfile.TemporaryDirectory() as tmp, patch('sys.stdout', io.StringIO()) as output:
            path = Path(tmp) / 'results.json'
            path.write_text(json.dumps(rows))
            summarize.main(path)
            self.assertIn('exact B after A then B 0/1', output.getvalue())
            self.assertNotIn('upper bound', output.getvalue())


class ReaderTests(unittest.TestCase):
    def test_markdown_compares_readers_and_keeps_failure_exit_code(self):
        args = ['inspect_manifest.py', '--reader', 'reader-a', '--reader', 'reader-b',
                '--signed', 'C.jpg', '--unsigned', 'image.jpg', '--format', 'markdown']
        version = subprocess.CompletedProcess([], 0, '1.0 | test', '')
        with patch('sys.argv', args), patch('sys.stdout', io.StringIO()) as output, patch.object(
                inspect_manifest, 'run_reader', side_effect=[version, FileNotFoundError('missing')]), patch.object(
                inspect_manifest, 'probe', side_effect=[{'status': 'present'}, {'status': 'absent'}]):
            self.assertEqual(inspect_manifest.main(), 1)
            self.assertIn('| reader-a | 1.0 &#124; test | present | absent | pass |', output.getvalue())
            self.assertIn('| reader-b | unavailable | not run | not run | fail |', output.getvalue())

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
    def test_oversized_download_is_aborted(self):
        data = b'x' * 100
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'shard'
            with patch.object(prepare.urllib.request, 'urlopen', return_value=io.BytesIO(data)):
                with self.assertRaisesRegex(SystemExit, 'size limit'):
                    prepare.fetch('url', path, hashlib.sha256(data).hexdigest(), max_bytes=10)
            self.assertEqual(list(Path(tmp).iterdir()), [])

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
        for digest in prepare.EXPECTED.values():
            self.assertRegex(digest, r'^[0-9a-f]{64}$')
        for key, record in prepare.GATE_INPUTS.items():
            self.assertEqual(prepare.EXPECTED[key], record['pixel_sha256'])

    def test_div2k_bounds_and_original_digest(self):
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, 'w', compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('DIV2K_valid_HR/0881.png', b'invalid image bytes')
        with zipfile.ZipFile(archive_bytes) as archive:
            with patch.object(prepare, 'MAX_DIV2K_BYTES', 5):
                with self.assertRaisesRegex(SystemExit, 'exceeds DIV2K size limit'):
                    prepare.read_div2k(archive, 881)
            raw = prepare.read_div2k(archive, 881)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaisesRegex(SystemExit, 'original SHA-256 mismatch'):
                prepare.save(raw, 'div2k-881', Path(tmp), allow_mismatch=True)
