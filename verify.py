"""Check recorded results and optionally a user-supplied results file."""
import json
import sys
from pathlib import Path

from demo import classify, payload_bits

ROOT = Path(__file__).resolve().parent
GATE = ROOT / 'results/gate-results.json'


def load(path):
    return json.loads(Path(path).read_text())


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def verify(path):
    rows = load(path)
    require(isinstance(rows, list) and rows, f'{path}: expected a nonempty list of results')
    keys = set()
    checked = skipped = 0
    historical_gate = path.resolve() == GATE
    for row in rows:
        key = row['key']
        require(isinstance(key, str) and key and key not in keys, f'{path}: invalid or duplicate key {key!r}')
        keys.add(key)
        expected = {role: payload_bits(key, role, 61) for role in ('A', 'B')}
        stages = row['stages']
        require(set(stages) == {'clean', 'A', 'A_then_B'}, f'{key}: unexpected stage set')
        for name, stage in stages.items():
            label = f'{key}/{name}'
            payload, valid = stage['payload'], stage['ecc_valid']
            require(type(valid) is bool and isinstance(payload, str), f'{label}: invalid ECC flag or payload')
            require(not valid or (payload and set(payload) <= {'0', '1'}),
                    f'{label}: expected a binary ECC-valid payload')
            computed = classify(payload, valid, expected)
            require(computed == stage['classification'], f'{label}: classification disagrees with payload and ECC flag')
            expected_label = {'A': 'A', 'A_then_B': 'B'}.get(name)
            if expected_label:
                require(computed == expected_label, f'{label}: expected exact {expected_label} payload')
        watermarked = [stages[name] for name in ('A', 'A_then_B')]
        for stage in watermarked:
            require(stage['c2patool_active_manifest'] is None, f'{key}: c2patool returned an active manifest')
        returncodes = [stage['c2patool_returncode'] for stage in watermarked]
        if historical_gate:
            require(returncodes == [1, 1], f'{key}: recorded c2patool exit codes changed')
        if returncodes == [None, None]:
            skipped += 1
        elif historical_gate:
            checked += 1
        else:
            require(returncodes == [1, 1] and
                    all(stage.get('c2patool_status') == 'absent' for stage in watermarked),
                    f'{key}: c2patool did not establish manifest absence')
            checked += 1
    if historical_gate:
        require(len(rows) == 10, f'{path}: expected 10 gate images')
    return len(rows), checked, skipped


def main():
    n, _, _ = verify(GATE)
    summ = load(ROOT / 'results/gate-summary.json')
    require(summ['verdict'] == 'REVISE' and summ['gate_passed'] is False, 'unexpected recorded gate verdict')
    print(f'recorded gate OK: {n} images, c2patool reported no active manifest')
    if len(sys.argv) > 1:
        path = Path(sys.argv[1])
        n, checked, skipped = verify(path)
        print(f'{path} OK: {n} images, exact A after A, exact B after A then B')
        qualifier = ' (historical, exit codes only)' if path.resolve() == GATE else ''
        print(f'c2patool checked on {checked} images{qualifier}, skipped on {skipped}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise SystemExit(f'invalid results: {exc}') from None
