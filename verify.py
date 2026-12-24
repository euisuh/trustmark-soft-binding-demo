"""Check recorded results and optionally a user-supplied results file."""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from demo import SCHEMA_CAPACITIES, classify, image_identity, payload_bits
from resolver import Resolver

ROOT = Path(__file__).resolve().parent
GATE = ROOT / 'results/gate-results.json'
GATE_SHA256 = '5e33547cd9a8ad8cb230b9048455a107ff534983bdba28f0d1413c10474de17a'


def load(path):
    return json.loads(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def reject_constant(name):
    raise ValueError(f'non-finite JSON constant {name}')


QUALITY = ('psnr_db_vs_clean', 'lpips_alex_vs_clean')


def verify(path, require_exact=False, wide_keys=None):
    """Integrity checks always run; exact A/B recovery is enforced for the historical gate or require_exact."""
    raw = path.read_bytes()
    rows = json.loads(raw, parse_constant=reject_constant)
    require(isinstance(rows, list) and rows, f'{path}: expected a nonempty list of results')
    keys = set()
    checked = skipped = 0
    historical_gate = hashlib.sha256(raw).hexdigest() == GATE_SHA256
    require(path.resolve() != GATE or historical_gate, 'recorded gate digest changed')
    pin_version = load(ROOT / 'results/c2patool-hashes.json')['version']
    absence_status = None if historical_gate else 'absent'
    require_exact = require_exact or historical_gate
    present = {}
    for row in rows:
        key = row['key']
        require(isinstance(key, str) and key and key not in keys, f'{path}: invalid or duplicate key {key!r}')
        keys.add(key)
        source, image_id = image_identity(key)
        stored_id = row['id']
        if historical_gate and type(stored_id) is int:
            stored_id = str(stored_id)
        require((row['source'], stored_id) == (source, image_id), f'{key}: source or ID disagrees with key')
        expected = {role: payload_bits(key, role, SCHEMA_CAPACITIES[1]) for role in ('A', 'B')}
        stages = row['stages']
        require(isinstance(stages, dict) and set(stages) == {'clean', 'A', 'A_then_B'},
                f'{key}: unexpected stage set')
        reader_checks = {}
        for name, stage in stages.items():
            label = f'{key}/{name}'
            payload, valid = stage['payload'], stage['ecc_valid']
            require(type(valid) is bool and isinstance(payload, str), f'{label}: invalid ECC flag or payload')
            computed = classify(payload, valid, expected)
            require(computed == stage['classification'], f'{label}: classification disagrees with payload and ECC flag')
            expected_label = {'A': 'A', 'A_then_B': 'B'}.get(name)
            if expected_label and require_exact:
                require(computed == expected_label, f'{label}: expected exact {expected_label} payload')
            elif not expected_label and historical_gate:
                clean_label = 'other' if key == 'div2k-881' else 'missing'
                require(computed == clean_label, f'{label}: expected {clean_label} clean control')
            elif not expected_label:
                require(computed in ('missing', 'other'), f'{label}: clean control matched a registered payload')
            if 'dhash' in stage:
                present.setdefault((name, 'dhash'), set()).add(True)
                require(isinstance(stage['dhash'], str) and re.fullmatch('[0-9a-f]{16}', stage['dhash']),
                        f'{label}: dhash must be 16 lowercase hex digits')
            else:
                present.setdefault((name, 'dhash'), set()).add(False)
            if valid:
                schema = stage['schema']
                require(type(schema) is int and schema in SCHEMA_CAPACITIES and
                        len(payload) == SCHEMA_CAPACITIES[schema] and set(payload) <= {'0', '1'},
                        f'{label}: binary ECC-valid payload does not match schema')
            for metric in QUALITY:
                present.setdefault((name, metric), set()).add(metric in stage)
                value = stage.get(metric)
                require(value is None or (type(value) in (int, float) and math.isfinite(value)),
                        f'{label}: {metric} must be absent, null or a finite number')
                require(value is not None or metric != 'lpips_alex_vs_clean' or name == 'clean' or metric not in stage,
                        f'{label}: lpips_alex_vs_clean is null (LPIPS identical images give 0.0, null means not measured)')
            require(stage['c2patool_active_manifest'] is None, f'{label}: c2patool returned an active manifest')
            code = stage['c2patool_returncode']
            status = stage.get('c2patool_status')
            absent = type(code) is int and code == 1 and status == absence_status
            if absent and not historical_gate:
                require(stage.get('c2patool_version') == f"c2patool {pin_version}",
                        f'{label}: absence not recorded from pinned c2patool {pin_version}')
            skip = not historical_gate and code is None and (
                status == 'skipped' or 'c2patool_status' not in stage)
            require(absent or skip, f'{label}: c2patool did not establish manifest absence')
            reader_checks[name] = absent
        require(('dhash' in stages['A']) == ('dhash' in stages['A_then_B']),
                f'{key}: dhash present on only one watermarked stage')
        require(reader_checks['A'] == reader_checks['A_then_B'],
                f'{key}: inconsistent c2patool checks on watermarked stages')
        if reader_checks['A']:
            checked += 1
        else:
            skipped += 1
    if wide_keys is not None:
        require(keys == wide_keys, f'{path}: image keys differ from results/wide-inputs.json')
    require(all(len(seen) == 1 for seen in present.values()), f'{path}: quality or dhash fields present in only some rows')
    if historical_gate:
        require(len(rows) == 10, f'{path}: expected 10 gate images')
    return len(rows), checked, skipped


def verify_lookup(rows):
    """Feed recorded decodes to the toy resolver: A registered first, B second; after the overwrite B's manifest wins.

    Rows with recorded dhash fingerprints also go through resolve_checked: querying B must surface manifest-A."""
    for row in rows:
        stages = row['stages']
        if (stages['A']['classification'], stages['A_then_B']['classification']) != ('A', 'B'):
            continue  # only rows that recovered both payloads exactly
        resolver = Resolver()
        fps = {n: int(stages[n]['dhash'], 16) if 'dhash' in stages[n] else None for n in ('A', 'A_then_B')}
        resolver.register(stages['A']['payload'], f"{row['key']}:manifest-A", 1, fps['A'])
        resolver.register(stages['A_then_B']['payload'], f"{row['key']}:manifest-B", 2, fps['A_then_B'])
        require(resolver.resolve(stages['A']['payload']) == f"{row['key']}:manifest-A"
                and resolver.resolve(stages['A_then_B']['payload']) == f"{row['key']}:manifest-B",
                f"{row['key']}: recorded decodes do not resolve A then B")
        if fps['A_then_B'] is not None:
            _, _, conflicts = resolver.resolve_checked(stages['A_then_B']['payload'], fps['A_then_B'])
            require(conflicts == [(1, f"{row['key']}:manifest-A")],
                    f"{row['key']}: resolve_checked missed the A registration (dhash distance too large)")


def verify_reader_controls(path):
    records = load(path)
    pin = load(ROOT / 'results/c2patool-hashes.json')
    require(isinstance(records, list) and len(records) == 1, 'expected one recorded reader')
    record = records[0]
    require(record['passed'] is True and record['version'] == f"c2patool {pin['version']}",
            'recorded reader controls failed or reader version changed')
    signed, unsigned = record['signed'], record['unsigned']
    require(signed['status'] == 'present' and type(signed['returncode']) is int
            and signed['returncode'] == 0 and isinstance(signed['active_manifest'], str)
            and bool(signed['active_manifest']) and signed['validation_state'] == 'Valid'
            and any(status['code'] == 'signingCredential.untrusted' for status in signed['validation_status']),
            'unexpected signed reader control')
    require(unsigned['status'] == 'absent' and type(unsigned['returncode']) is int
            and unsigned['returncode'] == 1 and unsigned.get('active_manifest') is None,
            'unexpected unsigned reader control')


def main():
    verify_reader_controls(ROOT / 'results/reader-controls.json')
    n, _, _ = verify(GATE)
    verify_lookup(load(GATE))
    summ = load(ROOT / 'results/gate-summary.json')
    require(summ['verdict'] == 'REVISE' and summ['gate_passed'] is False, 'unexpected recorded gate verdict')
    print(f'recorded gate OK: {n} images, c2patool reported no active manifest')
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('paths', nargs='*', type=Path, help='results files to check, in addition to the recorded gate')
    ap.add_argument('--require-exact', action='store_true')
    args = ap.parse_args()
    if args.require_exact and not args.paths:
        raise SystemExit('--require-exact needs a results path')
    for path in args.paths:
        wide_keys = None
        if path.resolve() == ROOT / 'results/wide-results.json':
            wide_keys = {i['key'] for i in load(ROOT / 'results/wide-inputs.json')}
        n, checked, skipped = verify(path, args.require_exact, wide_keys)
        verify_lookup(load(path))
        exact = lambda stage, label: sum(r['stages'][stage]['classification'] == label for r in load(path))
        print(f"{path} OK: {n} images, exact A after A {exact('A', 'A')}/{n}, "
              f"exact B after A then B {exact('A_then_B', 'B')}/{n}")
        historical = hashlib.sha256(path.read_bytes()).hexdigest() == GATE_SHA256
        qualifier = ' (historical, exit codes only)' if historical else ''
        print(f'c2patool checked on {checked} images{qualifier}, skipped on {skipped}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f'invalid results: {exc}') from None
