#!/usr/bin/env python3
import gzip
import hashlib
import io
from pathlib import Path
import sys
import tarfile

HERE = Path(__file__).resolve().parent
COMMON = ['LICENSE','README.md','QUALIFICATION.md','REPRODUCE.md','source-manifest.json','materialize.py','pack.py']
REVERSE = ['r24-to-r23.patch','r24-to-original.patch']
FORWARD = ['original-to-r24.patch','r23-to-r24.patch','run-tests.py','installer-test-fixture.py','reference/sensor_ldc1612.c']
FORWARD += ['tests/'+n for n in ('test_containment_transaction.py','test_electrical.py','test_homing_r24.py','test_provenance.py','test_qualification.py','test_raw_audit.py')]
def archive(path, names):
    prefix = path.name[:-7]
    with path.open('wb') as out:
        with gzip.GzipFile(filename='', fileobj=out, mode='wb', mtime=0, compresslevel=9) as zipped:
            with tarfile.open(fileobj=zipped, mode='w', format=tarfile.USTAR_FORMAT) as t:
                for n in sorted(names):
                    data=(HERE/n).read_bytes()
                    info=tarfile.TarInfo(prefix+'/'+n)
                    info.size=len(data); info.mode=0o644; info.mtime=0
                    t.addfile(info,io.BytesIO(data))
    return hashlib.sha256(path.read_bytes()).hexdigest()
if __name__=='__main__':
    out=Path(sys.argv[1]); out.mkdir(parents=True,exist_ok=True)
    for name, files in [('K1Max-Eddy-v2.4.0-source-candidate',COMMON+REVERSE+FORWARD),('K1Max-Eddy-v2.4.0-offline-rollback',COMMON+REVERSE)]:
        if any(not (HERE/n).is_file() for n in files):
            continue
        path=out/(name+'.tar.gz')
        print(archive(path, files), path.name)
