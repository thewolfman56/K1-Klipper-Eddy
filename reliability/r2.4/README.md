# K1 Max CFS BTT Eddy — v2.4.0 (R2.4 reliability source release candidate)

**Target:** Creality K1 Max with CFS, CrealityOS 2.3.5.33, Klipper host
09faed31-dirty, printer Python 3.8.2, Eddy Duo RP2040 running
v0.12.0-425-g69cf71ec7. This is not a general Klipper upgrade, firmware
image, fresh-install helper, or an unattended-print qualification.

This source-only supplement preserves the existing repository's v1.0.2
installation path and firmware-specific branch. Do not run that installer
over a working R2.4 installation. The exact hardware-qualified private R2.4
installer is machine-bound and not included. Do not install the patches
directly on a printer. The release provides reproducible, audited source
reconstruction and rollback for workstation copies. A generic guarded
installer needs independent qualification before distribution.

## Changes
* Drain queued retract before taking a new fresh homing window.
* Separate legacy and upgrade MCU trigger reasons in the mixed Eddy
  dispatch; require independent native hit and peer confirmation.
* Reject genuine timeouts, stale or malformed samples and invalid trigger
  times; retain strict raw error, overflow and temperature checks.
* Report the original homing failure; prevent secondary TMC UART and
  CFS callback errors after shutdown. Ordinary CFS behavior is unchanged.
* Retain terminal shutdown on Eddy loss. No live reconnect or continuation
  of a print after loss. Full firmware restart only after safe recovery.
* No changes to configuration, height map, temperature compensation,
  bed mesh, nozzle wiping, print macros, or slicer settings.

## Offline reproduction (workstation only)
Use a Python 3.8+ workstation with GNU patch. Supply a **local copy** of the
exact reviewed 147 Python files, not a live Klipper installation. The
original audited baseline was a configured printer, not stock factory
firmware or the GitHub checkout. Any mismatch is a hard hold. No source
archives, credentials, printer configuration or calibration are distributed.
The source manifest contains only relative names and SHA256 hashes.

    python3 materialize.py original r24 /local/original/klippy /local/r24
    python3 materialize.py r23 r24 /local/r23/klippy /local/r24-from-r23
    python3 materialize.py r24 r23 /local/r24 /local/restored-r23
    python3 materialize.py r24 original /local/r24 /local/restored-original
    python3 run-tests.py /local/r23/klippy

These commands write new offline directories only and refuse source drift,
extra/missing Python paths, existing destination, and installed printer
paths. They check all source hashes, exact patch results and compilation,
including Python 3.8 grammar. A public source delta is not a live rollback
tool. For an existing exact R2.4 machine, use the original guarded installer
and its locally generated receipt after physical cooling and stopping Klippy.
Never use a different machine's config or overwrite the current calibration.

## Evidence and limits
On one reference printer, 147 frozen Python files and all seven R2.4
replacements matched the reviewed manifest exactly. The user observed
two successful warm native Z home cycles (calibrated heights 2.485945 and
2.489299 mm at slightly different XY positions), a successful rapid-scan
400-point mesh, paper drag at Z=0.10, and one successful supervised
test print. These observations are not a same-point repeatability
measurement or a full multicolor qualification. CFS communications
were observed; the user manually loaded filament. Printing after Eddy
disconnect is not supported. R2.2—not R2.4—was physically unplugged cold
and recovered by full restart. Cold-start amplitude flags had previously
occurred; no guarantee of elimination. No new hardware operation was
performed during release preparation. See QUALIFICATION.md.

## Licensing and attribution
This work builds on Klipper by Kevin O'Connor and contributors
(https://github.com/Klipper3d/klipper), BIGTREETECH Eddy work
(https://github.com/bigtreetech/Eddy), Creality's K1 fork
(https://github.com/CrealityOfficial/K1_Series_Klipper), and the
SimpleAF-derived https://github.com/vsevolod-volkov/K1-Klipper-Eddy
forked as https://github.com/thewolfman56/K1-Klipper-Eddy. Preserve
copyright headers in reconstructed source. GPLv3 license included;
the bundled LDC1612 reference retains upstream authors and license
at revision 69cf71ec7585c7792c3cf602a7563f572ec9b91c. The unheaded
vendor CFS auto-address file is not redistributed in full: the delta
only adds shutdown guards. No proprietary firmware binaries are included.
Publication remains subject to maintainer confirmation of distribution rights.

Unofficial project; provided without warranty under GPLv3. Users must
verify firmware, physical clearance, hardware, backups and safe operation.
The existing repository's safety/warranty notice and installation guide
remain applicable. Do not bypass sensor or thermal protections.
