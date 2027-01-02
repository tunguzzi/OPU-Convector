"""Run each worker suite in a fresh process using the shipped Windows Python."""
from pathlib import Path
import subprocess
import sys
import time

root = Path(__file__).resolve().parent.parent
suites = ['qa/' + name + '.py' for name in (
    'batch', 'ink', 'mixed', 'office', 'photo', 'print95', 'preflight95', 'press', 'roll', 'studio', 'vector'
)] + ['check931.py', 'qa_seams/check.py']
failed = []
for suite in suites:
    start = time.monotonic()
    try:
        result = subprocess.run(
            [sys.executable, '-X', 'utf8', '-B', '-u', suite], cwd=root,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
        )
        if result.returncode:
            failed.append(suite)
            print(result.stdout.decode('utf-8', 'replace')[-4000:])
    except subprocess.TimeoutExpired:
        failed.append(suite)
        print('Timeout after 300 seconds')
    print(f'{"FAIL" if suite in failed else "PASS"}  {suite}  {time.monotonic()-start:.1f} s', flush=True)
if failed:
    raise SystemExit('Failed: ' + ', '.join(failed))
print(f'All {len(suites)} worker suites passed.')
