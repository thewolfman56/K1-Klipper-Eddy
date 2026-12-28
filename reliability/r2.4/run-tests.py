#!/usr/bin/env python3
"""Reconstruct a temporary test fixture from an exact R2.3 workstation copy."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from materialize import build, M, HERE

if len(sys.argv) != 2:
    raise SystemExit('Usage: python3 run-tests.py /path/to/local/r23/klippy')
with tempfile.TemporaryDirectory(prefix='eddy-r24-tests-') as temp:
    d = Path(temp)
    build(sys.argv[1], d/'final', 'r23', 'r24')
    build(d/'final', d/'restored', 'r24', 'r23')
    (d/'audit').mkdir()
    (d/'restored').rename(d/'audit'/'klippy')
    (d/'fixture').mkdir()
    f = d/'fixture'
    shutil.copytree(str(HERE/'tests'), str(f/'tests'))
    shutil.copytree(str(HERE/'reference'), str(f/'reference'))
    shutil.copyfile(str(HERE/'installer-test-fixture.py'), str(f/'installer.py'))
    changed = {n: h for n,h in M['r24'].items() if h != M['r23'][n]}
    for n in changed:
        p = f/'patch'/n
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(d/'final'/n), str(p))
    manifest = dict(source=M['r23'], patched=changed, mcu_reference_sha256='b2efadd88dba7435005611551e26f04a35602cb1f264de11043e93e3521966a7')
    (f/'manifest.json').write_text(json.dumps(manifest))
    env = dict(os.environ, EDDY_AUDIT_ROOT=str(d/'audit'))
    subprocess.run([sys.executable, '-m', 'unittest', 'discover', '-s', 'tests', '-v'], cwd=str(f), env=env, check=True)
