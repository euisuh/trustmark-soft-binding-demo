"""Check embedded C2PA manifest discovery against signed and unsigned controls."""
import argparse
import json
import subprocess
from pathlib import Path


def run_reader(binary, *args):
    return subprocess.run([binary, *args], capture_output=True, text=True,
                          encoding='utf-8', errors='replace', timeout=90)


def probe(binary, path):
    try:
        run = run_reader(binary, str(path.resolve()))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {'status': 'error', 'returncode': -1, 'diagnostic': str(exc)}

    result = {'returncode': run.returncode}
    if run.returncode == 1 and not run.stdout.strip() and run.stderr.strip() == 'Error: No claim found':
        return {**result, 'status': 'absent'}
    if run.returncode == 0:
        try:
            report = json.loads(run.stdout)
            label = report['active_manifest']
            manifests = report['manifests']
            if isinstance(label, str) and label and isinstance(manifests, dict) and label in manifests:
                return {**result, 'status': 'present', 'active_manifest': label,
                        'validation_state': report.get('validation_state'),
                        'validation_status': report.get('validation_status')}
        except (ValueError, TypeError, KeyError):
            pass
    return {**result, 'status': 'error', 'diagnostic': run.stderr.strip(),
            'stdout': run.stdout.strip()}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reader', action='append', required=True, help='c2patool executable (repeatable)')
    ap.add_argument('--signed', type=Path, required=True)
    ap.add_argument('--unsigned', type=Path, required=True)
    args = ap.parse_args()
    records = []
    for binary in args.reader:
        try:
            version = run_reader(binary, '--version')
            version.check_returncode()
        except (OSError, subprocess.SubprocessError) as exc:
            records.append({'reader': binary, 'error': str(exc), 'passed': False})
            continue
        signed = probe(binary, args.signed)
        unsigned = probe(binary, args.unsigned)
        records.append({'reader': binary, 'version': version.stdout.strip(),
                        'signed': signed, 'unsigned': unsigned,
                        'passed': signed['status'] == 'present' and unsigned['status'] == 'absent'})
    print(json.dumps(records, indent=2))
    return int(not all(record['passed'] for record in records))


if __name__ == '__main__':
    raise SystemExit(main())
