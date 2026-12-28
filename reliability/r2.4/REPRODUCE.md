# Building distribution archives

From this directory run `python3 pack.py /path/to/new/output-directory`.
The script takes an explicit allowlist, sets deterministic ordering,
permissions, uid/gid, names and timestamps; gzip mtime is zero. It emits
source and reverse-source archives. Both are workstation tools, not live
printer installers. The full source release contains all four directions;
the rollback companion contains only the two reverse directions.

The archives include no copied whole printer sources, config files,
logs, bytecode, raw source audit, or live installer. The one upstream
reference C source is included solely for offline provenance tests.
