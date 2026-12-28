#!/usr/bin/env python3
"""Test fixture from R2.4 transaction implementation. Not a live installer."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import sys
import tempfile
import urllib.request

HERE = Path(__file__).resolve().parent
MANIFEST = json.loads((HERE / "manifest.json").read_text())
ROOT = Path("/__OFFLINE_TEST_ONLY__/klippy")
CFG = Path("/__OFFLINE_TEST_ONLY__/config")
BACKUPS = Path("/__OFFLINE_TEST_ONLY__/backups")
PATCH = HERE / "patch"

class Hold(Exception):
    pass

def need(ok, msg):
    if not ok:
        raise Hold(msg)

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def plain_file(path):
    need(path.is_file() and not path.is_symlink(), "Not a regular non-symlink file: " + str(path))

def sources(root, after=False, mixed=False):
    # Exact hashes for all 147 Python files captured on this printer.
    for name, expected in MANIFEST["source"].items():
        p = root / name
        plain_file(p)
        got = digest(p)
        target = MANIFEST["patched"].get(name, expected)
        allowed = (expected, target) if mixed else (target if after else expected,)
        need(got in allowed, "Source mismatch: {} actual={}".format(name, got))
    print("PASS exact reviewed source manifest ({} files)".format(len(MANIFEST["source"])))

def package_check():
    for name, expected in MANIFEST["patched"].items():
        p = PATCH / name
        plain_file(p)
        need(digest(p) == expected, "Package checksum mismatch: " + name)
        compile(p.read_bytes(), str(p), "exec")
    print("PASS package source hash and compilation")
def config_hashes(cfg):
    need(cfg.is_dir(), "Config directory missing")
    return {str(p.relative_to(cfg)): digest(p) for p in sorted(cfg.rglob("*"))
            if p.is_file() and p.suffix in (".cfg", ".conf", ".ini")}

def stopped():
    # This is an additional guard, not a substitute for physically confirming
    # the printer is idle, cold, and not scheduled to auto-start.
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
        except (FileNotFoundError, ProcessLookupError):
            continue
        if any(a.endswith(b"/klippy.py") or a == b"klippy.py" for a in argv):
            raise Hold("Klippy is still running (PID " + entry.name + ")")
    print("PASS no klippy.py process found")

def atomic_replace(path, data, metadata):
    # Same directory => atomic replacement on the same filesystem. Preserve
    # ownership and mode, not timestamps (avoid stale bytecode caches).
    fd, temp = tempfile.mkstemp(prefix=".eddy-r24-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fchown(handle.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(handle.fileno(), stat.S_IMODE(metadata.st_mode))
            os.fsync(handle.fileno())
        os.replace(temp, str(path))
        dirfd = os.open(str(path.parent), os.O_RDONLY)
        try:
            os.fsync(dirfd)
        finally:
            os.close(dirfd)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)

def write_receipt(b, receipt):
    p = b / "receipt.json"
    with p.open("w") as f:
        json.dump(receipt, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    fd = os.open(str(b), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)

def read_backup(root, b):
    receipt = json.loads((b / "receipt.json").read_text())
    need(receipt["release"] == "R2.4" and receipt["root"] == str(root)
         and receipt["patched"] == MANIFEST["patched"], "Backup receipt mismatch")
    for name in MANIFEST["patched"]:
        p = b / name
        plain_file(p)
        need(digest(p) == MANIFEST["source"][name], "Corrupt backup: " + name)
    return receipt

def restore(root, cfg, b):
    # Accept exact mixed old/new state after an interrupted transaction, but
    # refuse unknown edits. Never restore configuration from the audit.
    read_backup(root, b)
    sources(root, mixed=True)
    before = config_hashes(cfg)
    for name in MANIFEST["patched"]:
        p, saved = root / name, b / name
        if digest(p) != MANIFEST["source"][name]:
            if root == ROOT:
                stopped()
            atomic_replace(p, saved.read_bytes(), saved.stat())
    sources(root)
    need(config_hashes(cfg) == before, "Configuration changed externally")
    print("PASS R2.3 source restored; config unchanged; service remains stopped")

def apply(root, cfg, backups):
    sources(root)
    package_check()
    before = config_hashes(cfg)
    backups.mkdir(mode=0o700, parents=True, exist_ok=True)
    b = Path(tempfile.mkdtemp(prefix="eddy-r24-", dir=str(backups)))
    for name in MANIFEST["patched"]:
        p, saved = root / name, b / name
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(p), str(saved))
        with saved.open("rb") as f:
            os.fsync(f.fileno())
        need(digest(saved) == MANIFEST["source"][name], "Backup verification failed: " + name)
    # Back up configuration for operator recovery only; never restore automatically.
    for name, expected in before.items():
        saved = b / "config-snapshot" / name
        saved.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(cfg / name), str(saved))
        need(digest(saved) == expected, "Config backup verification failed: " + name)
    need(config_hashes(cfg) == before, "Config changed while backing up")
    receipt = {"release": "R2.4", "root": str(root), "patched": MANIFEST["patched"], "configs": before}
    write_receipt(b, receipt)
    print("BACKUP", b, flush=True)
    read_backup(root, b)
    sources(root)
    try:
        for name in MANIFEST["patched"]:
            if root == ROOT:
                stopped()
            p = root / name
            atomic_replace(p, (PATCH / name).read_bytes(), p.stat())
        sources(root, after=True)
        need(config_hashes(cfg) == before, "Configuration changed externally")
    except BaseException:
        restore(root, cfg, b)
        print("PASS automatic rollback")
        raise
    print("PASS installed R2.4; config unchanged; service remains stopped")

