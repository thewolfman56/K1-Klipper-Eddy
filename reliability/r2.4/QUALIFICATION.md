# Release qualification record — 2026-12-27

| Gate | Result / evidence |
|---|---|
| Snapshot integrity | 487 of 487 internal checks; all 147 Python sources match |
| Installed R2.4 replacements | 7 of 7 byte-identical |
| Cumulative changes | 11 files compared with original audit |
| Original-to-R2.4 offline | 147/147 SHA256 match |
| R2.4-to-R2.3 offline rollback | 147/147 SHA256 match |
| R2.3-to-R2.4 offline reapply | 147/147 SHA256 match |
| R2.4-to-original offline rollback | 147/147 SHA256 match |
| Original regression suite rerun | 126 tests, Python 3.12.16, PASS |
| Sanitized reproducible offline test runner | 126 tests, Python 3.12.16, PASS |
| Python 3.8 syntax | All reconstructed sources parsed; original printer installer compilation passed under 3.8.2 |
| Physical native Z homing | Two successful warm cycles, at different XY locations |
| Physical mesh | 400 measured points, 58x58 interpolation, range approx -0.371 to +0.319 mm |
| Physical print | User reported good supervised test print |
| CFS | Online communication and manual filament loading reported; new automatic material-change qualification pending |
| Physical loss and restart | Earlier R2.2 cold test only; R2.4 loss paths covered offline |
| Unattended print, active-print disconnect, live reconnect | NOT QUALIFIED; unsupported |

The original 147-file audit source and release lineage were checked against
the exact R2.4 freeze. No observed source drift. The development manifest
had a stale textual baseline label (R2.1); the actual 147 input hashes
are R2.3, and the installer and tests were R2.3-specific. The new
source-only manifest names the stages explicitly and leaves the private
proven installer byte-identical. Existing config is not distributed.
The full original hardware logs and freeze remain private.
