"""Check embedded C2PA manifest discovery against signed and unsigned controls."""
import argparse
import html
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
    # c2patool 0.27.22 and 0.29.1 emit this exact stderr for an unsigned file (checked, see README).
    # Any other phrasing, including from newer versions, stays an error rather than a guess at absence.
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


def comparison_table(records):
    print('| Reader | Version | Signed sample | Unsigned sample | Controls |')
    print('|---|---|---|---|---|')
    for record in records:
        cells = [record['reader'], record.get('version', 'unavailable'),
                 record.get('signed', {}).get('status', 'not run'),
                 record.get('unsigned', {}).get('status', 'not run'),
                 'pass' if record['passed'] else 'fail']
        print('| ' + ' | '.join(html.escape(' '.join(cell.split())).replace('|', '&#124;')
                               for cell in cells) + ' |')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--reader', action='append', required=True, help='c2patool executable (repeatable)')
    ap.add_argument('--signed', type=Path, required=True)
    ap.add_argument('--unsigned', type=Path, required=True)
    ap.add_argument('--format', choices=('json', 'markdown'), default='json')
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
    if args.format == 'markdown':
        comparison_table(records)
    else:
        print(json.dumps(records, indent=2))
    return int(not all(record['passed'] for record in records))


if __name__ == '__main__':
    raise SystemExit(main())
