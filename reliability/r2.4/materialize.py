#!/usr/bin/env python3
"""Offline source reconstruction only. Never writes to the input or a printer."""
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
M = json.loads((HERE / 'source-manifest.json').read_text())['source_hashes']

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def verify(root, stage):
    expected = M[stage]
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*.py')}
    if actual != set(expected):
        raise ValueError('Source path inventory mismatch')
    for n, h in expected.items():
        p = root / n
        if p.is_symlink() or any(parent.is_symlink() for parent in p.parents if parent != root) or not p.is_file() or digest(p) != h:
            raise ValueError('Source mismatch: ' + n)

def build(source, dest, before, after):
    source, dest = Path(source).resolve(), Path(dest).resolve()
    # Explicitly disallow all installed-system targets and overlapping trees.
    if dest.exists() or dest == source or source in dest.parents:
        raise ValueError('Output must be new and outside the source')
    for p in (source, dest):
        if any(p == x or x in p.parents for x in (Path('/usr/share/klipper'), Path('/usr/data'))):
            raise ValueError('Use workstation copies only')
    verify(source, before)
    delta = HERE / (before + '-to-' + after + '.patch')
    if not delta.is_file():
        raise ValueError('Unsupported transition')
    if not dest.parent.is_dir():
        raise ValueError('Output parent must exist')
    with tempfile.TemporaryDirectory(prefix='eddy-offline-', dir=str(dest.parent)) as td:
        work = Path(td) / 'tree'
        for n in M[before]:
            p = work / n
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(source / n), str(p))
        subprocess.run(['patch', '--batch', '--forward', '--fuzz=0', '-p1', '-i', str(delta)], cwd=str(work), check=True)
        verify(work, after)
        for n in M[after]:
            # Parse against current interpreter and Python 3.8 grammar.
            p = work / n
            compile(p.read_bytes(), n, 'exec')
            ast.parse(p.read_bytes(), filename=n, feature_version=(3, 8))
        work.rename(dest)
    print('PASS offline source reconstruction:', before, '->', after, len(M[after]), 'files')

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('before', choices=sorted(M))
    p.add_argument('after', choices=sorted(M))
    p.add_argument('source', type=Path)
    p.add_argument('destination', type=Path)
    args = p.parse_args()
    build(args.source, args.destination, args.before, args.after)
if __name__ == '__main__':
    main()
