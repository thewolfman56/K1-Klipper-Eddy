"""Offline regression tests: actual patched classes with mocked reactor/transport."""
import ast
import importlib.util
import logging
import math
import os
import hashlib
import shutil
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
BASE = Path(__file__).resolve().parents[1]
AUDIT = os.environ.get("EDDY_AUDIT_ROOT")
spec = importlib.util.spec_from_file_location("installer", BASE / "installer.py")
installer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(installer)
class CommandError(Exception): pass
def extract(file, cls):
    path = BASE / 'patch' / file
    if not path.exists():
        path = Path(AUDIT) / 'klippy' / file
    tree = ast.parse(path.read_text())
    node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
    ns = dict(logging=logging, os=os, math=math, error=CommandError,
              mcu=types.SimpleNamespace(MCU_trsync=types.SimpleNamespace(
                  REASON_COMMS_TIMEOUT=4, REASON_ENDSTOP_HIT=1)))
    exec(compile(ast.Module(body=[node], type_ignores=[]), file, 'exec'), ns)
    return ns[cls]
MCU = extract('upgrade/mcu.py','MCU')
Serial = extract('upgrade/serialhdl.py','SerialReader')
Endstop = extract('extras/upgrade/probe_eddy_current.py','EddyEndstopWrapper')
Calibration = extract('extras/upgrade/probe_eddy_current.py','EddyCalibration')
Homing = extract('extras/homing.py','HomingMove')
class Faults(unittest.TestCase):
    def make(self):
        m=MCU.__new__(MCU)
        m._name='eddy'; m._is_timeout=m._is_shutdown=m.non_critical_disconnected=False
        m._printer=Mock(); m._printer.is_shutdown.return_value=False
        m._printer.get_start_args.return_value={}
        m._printer.command_error=CommandError
        m._serial=Mock(); m._clocksync=Mock(); m._steppersync=object()
        m._serialport='/dev/null'; m._serial.background_thread.is_alive.return_value=True
        m._clocksync.is_active.return_value=True
        m._ffi_lib=Mock(); m._clocksync.calibrate_clock.return_value=(0.,1.)
        return m
    def test_loss_latched(self):
        m=self.make(); m._clocksync.is_active.return_value=False
        m.check_active(1.,2.);m.check_active(1.,3.)
        m._printer.invoke_shutdown.assert_called_once()
        m._serial.disconnect.assert_not_called()
        m._clocksync.calibrate_clock.assert_not_called()
    def test_direct_noncritical_path(self):
        m=self.make(); m.handle_non_critical_disconnect()
        self.assertTrue(m._is_timeout);m._printer.invoke_shutdown.assert_called_once()
    def test_no_live_reconnection(self):
        m=self.make();m._mcu_identify=Mock()
        self.assertFalse(m.recon_mcu());m._mcu_identify.assert_not_called()
    def test_one_argument_shutdown(self):
        m=self.make()
        def one(msg): self.assertIn('restart required',msg)
        m._printer.invoke_async_shutdown=Mock(side_effect=one)
        m._handle_shutdown({'static_string_id':'test','#name':'shutdown'})
        self.assertTrue(m._is_shutdown);m._printer.invoke_async_shutdown.assert_called_once()
    def test_restart_latched(self):
        m=self.make();m._handle_starting({})
        self.assertTrue(m._is_timeout);m._printer.invoke_async_shutdown.assert_called_once()
    def test_fd_identity(self):
        m=self.make()
        with open('/dev/null','rb') as fd:
            m._serial.serial_dev=fd
            self.assertTrue(m._eddy_r2_transport_ok())
            m._serialport='/dev/zero'
            self.assertFalse(m._eddy_r2_transport_ok())
            with self.assertRaises(CommandError):m.require_eddy_transport()
            self.assertTrue(m._is_timeout)
    def test_normal_clock(self):
        m=self.make()
        with open('/dev/null','rb') as fd:
            m._serial.serial_dev=fd
            m.check_active(1.,2.)
        m._clocksync.calibrate_clock.assert_called_once()
        m._printer.invoke_shutdown.assert_not_called()
    def test_invalid_regression_latches(self):
        m=self.make();m._clocksync.calibrate_clock.return_value=(0.,float("nan"))
        with open('/dev/null','rb') as fd:
            m._serial.serial_dev=fd
            m.check_active(1.,2.)
        self.assertTrue(m._is_timeout)
        m._ffi_lib.steppersync_set_time.assert_not_called()
    def test_other_critical_unchanged(self):
        m=self.make();m._name='nozzle';m.is_non_critical=False
        m._clocksync.is_active.return_value=False
        m.check_active(1.,2.)
        m._printer.invoke_shutdown.assert_called_once_with("Lost communication with MCU 'nozzle'")
    def serial(self, owner):
        s=Serial.__new__(Serial);s.mcu=None;s.serialqueue=object()
        s._eddy_r2_owner=owner;s.last_notify_id=0;s.reactor=Mock()
        s.reactor.monotonic.return_value=100.;s.ffi_lib=Mock()
        s.pending_notifications={};s.warn_prefix=''
        return s
    def test_ack_timeout(self):
        m=self.make();s=self.serial(m);c=s.reactor.completion.return_value
        c.wait.return_value=None
        with self.assertRaisesRegex(CommandError,'ACK timed out'):s.raw_send_wait_ack(b'x',0,0,None)
        c.wait.assert_called_once_with(105.)
        self.assertEqual(s.pending_notifications,{})
        self.assertTrue(m._is_timeout)
    def test_ack_other_unchanged(self):
        s=self.serial(None);c=s.reactor.completion.return_value;c.wait.return_value={'ok':1}
        self.assertEqual(s.raw_send_wait_ack(b'x',0,0,None),{'ok':1})
        c.wait.assert_called_once_with()
    def test_missing_queue(self):
        m=self.make();s=self.serial(m);s.serialqueue=None
        with self.assertRaisesRegex(CommandError,'queue missing'):s.raw_send_wait_ack(b'x',0,0,None)
        self.assertTrue(m._is_timeout)
    def test_fresh_temp_and_stale_temp(self):
        c=Calibration.__new__(Calibration);c.printer=Mock()
        c.printer.command_error=CommandError
        c.printer.get_reactor().monotonic.return_value=100.
        c.drift_comp=Mock();c.drift_comp.enabled=True
        c.drift_comp.temp_sensor.last_temp_read_time=99.7
        c.drift_comp.get_temperature.return_value=45.
        m=self.make();m.estimated_print_time=lambda t:t
        c.require_fresh_temperature(m)
        c.drift_comp.temp_sensor.last_temp_read_time=92.
        with self.assertRaisesRegex(CommandError,'stale'):c.require_fresh_temperature(m)
    def endstop(self):
        e=Endstop.__new__(Endstop);e._mcu=Mock();e._dispatch=Mock()
        e._mcu.is_fileoutput.return_value=False;e._calibration=Mock()
        e._printer=Mock();e._printer.command_error=CommandError
        e._sensor_helper=Mock();e._home_start_print_time=100.;e._gather=Mock()
        return e
    def test_no_hit_errors(self):
        e=self.endstop();e._dispatch.stop.return_value=0
        with self.assertRaisesRegex(CommandError,'did not trigger'):e.home_wait(101.)
    def test_native_old_trigger_rejected(self):
        e=self.endstop();e._dispatch.stop.return_value=1
        e._sensor_helper.clear_home.return_value=99.9
        with self.assertRaisesRegex(CommandError,'outside current homing window'):e.home_wait(101.)
        e._gather.require_through.assert_not_called()
    def test_native_trigger_requires_fresh_coverage(self):
        e=self.endstop();e._dispatch.stop.return_value=1
        e._sensor_helper.clear_home.return_value=100.5
        e._gather.require_through.side_effect=CommandError('missing fresh coverage')
        with self.assertRaisesRegex(CommandError,'missing fresh coverage'):e.home_wait(101.)
        e._gather.require_through.assert_called_once_with(100.5)
    def test_native_trigger_covered(self):
        e=self.endstop();e._dispatch.stop.return_value=1
        e._sensor_helper.clear_home.return_value=100.5
        self.assertEqual(e.home_wait(101.),100.5)
        e._gather.require_through.assert_called_once_with(100.5)
    def test_native_missing_gather_rejected(self):
        e=self.endstop();e._dispatch.stop.return_value=1
        e._sensor_helper.clear_home.return_value=100.5;e._gather=None
        with self.assertRaisesRegex(CommandError,'Missing qualified gather'):e.home_wait(101.)
    def test_missing_token(self):
        e=self.endstop()
        with self.assertRaisesRegex(CommandError,'token'):e.home_start(100.,.1,1,.1)
        e._dispatch.start.assert_not_called()
    def test_homing_failure_latches(self):
        h=Homing.__new__(Homing);e=self.endstop()
        h.endstops=[(e,'z')];e.eddy_r2_validate_home=Mock(side_effect=CommandError('lost'))
        h._homing_move=Mock()
        with self.assertRaises(CommandError):h.homing_move([],1.)
        h._homing_move.assert_not_called()
        e._mcu.eddy_r2_fault.assert_called_once()
    def test_homing_midmove_exception_latches(self):
        h=Homing.__new__(Homing);e=self.endstop()
        h.endstops=[(e,'z')];e.eddy_r2_validate_home=Mock()
        h._homing_move=Mock(side_effect=CommandError('lost'))
        with self.assertRaises(CommandError):h.homing_move([],1.)
        e._mcu.eddy_r2_fault.assert_called_once()
    def test_valid_token_consumed_once(self):
        e=self.endstop();e._z_offset=2.5
        e._printer.get_reactor().monotonic.return_value=100.1
        e._eddy_r2_validated_at=100.
        e.home_start(100.2,.1,1,.1)
        e._dispatch.start.assert_called_once()
        with self.assertRaisesRegex(CommandError,'token'):
            e.home_start(100.2,.1,1,.1)
    def test_expired_token(self):
        e=self.endstop();e._printer.get_reactor().monotonic.return_value=101.
        e._eddy_r2_validated_at=100.
        with self.assertRaisesRegex(CommandError,'expired'):
            e.home_start(100.2,.1,1,.1)
    def test_query_probe_transport_failure_never_returns_open(self):
        e=self.endstop();e._mcu.require_eddy_transport.side_effect=CommandError("lost")
        with self.assertRaisesRegex(CommandError,"lost"):
            e.query_endstop(100.)
    def test_no_movement_fault_latches(self):
        h=Homing.__new__(Homing);e=self.endstop()
        h.endstops=[(e,'z')];e.eddy_r2_validate_home=Mock()
        h._homing_move=Mock(return_value=[0,0,0])
        h.printer=Mock();h.printer.command_error=CommandError
        h.check_no_movement=Mock(return_value='z')
        with self.assertRaisesRegex(CommandError,'before verified movement'):
            h.homing_move([],1.)
        e._mcu.eddy_r2_fault.assert_called_once()
    def test_non_eddy_homing_unchanged(self):
        h=Homing.__new__(Homing);e=Mock()
        h.endstops=[(e,'x')];h._homing_move=Mock(return_value='normal')
        self.assertEqual(h.homing_move([],1.),'normal')
        e.eddy_r2_validate_home.assert_not_called()
@unittest.skipUnless(AUDIT, "Set EDDY_AUDIT_ROOT to extracted live archive")
class Transaction(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup)
        d=Path(t.name);self.root=d/'klippy';self.cfg=d/'config';self.backups=d/'backups'
        shutil.copytree(str(Path(AUDIT)/'klippy'),str(self.root))
        self.cfg.mkdir();(self.cfg/'printer.cfg').write_text('calibration fixture')
    def test_install_and_rollback(self):
        installer.apply(self.root,self.cfg,self.backups)
        installer.sources(self.root,after=True)
        b=next(self.backups.iterdir())
        installer.restore(self.root,self.cfg,b)
        installer.sources(self.root)
        self.assertEqual((self.cfg/'printer.cfg').read_text(),'calibration fixture')
    def test_dependency_mismatch(self):
        (self.root/'mcu.py').write_text('changed')
        with self.assertRaises(installer.Hold):installer.apply(self.root,self.cfg,self.backups)
        self.assertFalse(self.backups.exists())
    def test_interrupted_install_rolls_back(self):
        orig=installer.atomic_replace; calls=[0]
        def fail_one(*args):
            calls[0]+=1
            if calls[0]==2:raise OSError('injected failure')
            return orig(*args)
        with patch.object(installer,'atomic_replace',side_effect=fail_one):
            with self.assertRaises(OSError):installer.apply(self.root,self.cfg,self.backups)
        installer.sources(self.root)
    def test_mixed_state_rollback(self):
        installer.apply(self.root,self.cfg,self.backups)
        b=next(self.backups.iterdir())
        name=next(iter(installer.MANIFEST['patched']))
        shutil.copy2(str(b/name),str(self.root/name))
        installer.restore(self.root,self.cfg,b)
        installer.sources(self.root)
    def test_unknown_source_during_restore_refuses(self):
        installer.apply(self.root,self.cfg,self.backups)
        b=next(self.backups.iterdir())
        name=next(iter(installer.MANIFEST['patched']))
        (self.root/name).write_text('unknown')
        with self.assertRaises(installer.Hold):installer.restore(self.root,self.cfg,b)
if __name__=='__main__':unittest.main()
