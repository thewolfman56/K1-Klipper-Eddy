import ast
import hashlib
import json
import os
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
BASE=Path(os.environ["EDDY_AUDIT_ROOT"])/"klippy"

class Provenance(unittest.TestCase):
    def test_reference_blob(self):
        b=(ROOT/"reference/sensor_ldc1612.c").read_bytes()
        self.assertEqual(hashlib.sha1(b"blob "+str(len(b)).encode()+b"\0"+b).hexdigest(),
                         "8b67884f15c9144a4d4e32a6505ab6ed6318daf5")
        self.assertEqual(hashlib.sha256(b).hexdigest(),
                         json.loads((ROOT/"manifest.json").read_text())["mcu_reference_sha256"])
        self.assertIn(b"if (data > 0x0fffffff)",b)
        self.assertIn(b"trsync_do_trigger(ld->ts, ld->error_reason)",b)
        self.assertIn(b"read_reg(ld, REG_DATA0_MSB, &d[0]);",b)
        self.assertIn(b"read_reg(ld, REG_DATA0_LSB, &d[2]);",b)

    def test_normal_protection_bodies_unchanged(self):
        def classes(p):
            return {n.name:n for n in ast.parse(p.read_text()).body if isinstance(n,ast.ClassDef)}
        for name, classes_to_check in [
            ("extras/upgrade/ldc1612.py",{"EddyBatchQualification":None,"EddyVerifiedWindow":None,
                                        "DriveCurrentCalibrate":None,
                                        "LDC1612":["_convert_samples","setup_home","clear_home","add_client","_add_api_client"]}),
            ("extras/eddy_z_acquire.py",{"EddyZAcquire":["cmd_EDDY_ACQUIRE_Z_RANGE","_collect_fresh",
                                        "cmd_EDDY_HOME_STATUS","cmd_EDDY_PREHOME_CLEAR","cmd_EDDY_TEST_Z_MOVE"]})]:
            old,new=classes(BASE/name),classes((ROOT/"patch"/name) if (ROOT/"patch"/name).exists() else BASE/name)
            for cls,methods in classes_to_check.items():
                if methods is None:
                    self.assertEqual(ast.dump(old[cls]),ast.dump(new[cls]))
                else:
                    a={m.name:m for m in old[cls].body if isinstance(m,ast.FunctionDef)}
                    b={m.name:m for m in new[cls].body if isinstance(m,ast.FunctionDef)}
                    for method in methods:
                        self.assertEqual(ast.dump(a[method]),ast.dump(b[method]),method)

    def test_preserved_safety_and_exact_scope(self):
        m=json.loads((ROOT/"manifest.json").read_text())
        targets={"mcu.py","upgrade/mcu.py","extras/homing.py",
                 "extras/upgrade/probe_eddy_current.py","extras/tmc.py",
                 "extras/tmc_uart.py","extras/auto_addr_wrapper.py"}
        self.assertEqual(set(m["patched"]),targets)
        self.assertEqual({str(f.relative_to(ROOT/"patch")) for f in (ROOT/"patch").rglob("*.py")},targets)
        for name in ("extras/upgrade/ldc1612.py","extras/eddy_z_acquire.py",
                     "extras/upgrade/temperature_probe.py","extras/upgrade/bulk_sensor.py",
                     "serialhdl.py","upgrade/serialhdl.py","clocksync.py","stepper.py",
                     "extras/upgrade/probe.py"):
            self.assertFalse((ROOT/"patch"/name).exists())
            self.assertEqual(hashlib.sha256((BASE/name).read_bytes()).hexdigest(),m["source"][name])
        # Keep the verified transport-fault handlers byte/AST-identical.
        a=ast.parse((BASE/"upgrade/mcu.py").read_text())
        b=ast.parse((ROOT/"patch/upgrade/mcu.py").read_text())
        cls=lambda tree:next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="MCU")
        self.assertEqual(ast.dump(cls(a)),ast.dump(cls(b)))

    def test_python38_grammar(self):
        for f in ROOT.rglob("*.py"):
            ast.parse(f.read_text(),filename=str(f),feature_version=(3,8))

if __name__=="__main__":unittest.main()
