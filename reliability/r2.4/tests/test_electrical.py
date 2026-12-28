"""R2.3 actual producer and command with modeled I2C readback and reactor."""
import unittest
from unittest.mock import Mock
from test_qualification import ns, CommandError
import test_raw_audit

Electrical = ns["EddyElectricalAudit"]

class ElectricalTests(unittest.TestCase):
    def rig(self, **kwargs):
        h = test_raw_audit.RawAuditTests().rig(**kwargs)
        original = h.p.lookup_object.side_effect
        tp = Mock()
        def status(now):
            tp.last_temp_read_time = int(now * 4) / 4.
            return {"temperature": 32. + (now-100)*.05,
                    "in_calibration": False, "compensation_enabled": True}
        tp.get_status.side_effect = status
        h.tp = tp
        h.p.lookup_object.side_effect = lambda n: tp if n == "temperature_probe btt_eddy" else original(n)
        h.m.get_status.return_value = {"mcu_version": Electrical.FIRMWARE}
        h.s.query_ldc1612_home_state_cmd = Mock()
        h.s.query_ldc1612_home_state_cmd.send.return_value = {"homing":0}
        h.regs = {r:0 for r in Electrical.REGISTERS}
        h.regs.update({0x7e:0x5449,0x7f:0x3055,0x1a:0x1601,0x1e:16<<11})
        h.s.dccal.get_drive_current.return_value = 16
        h.s.read_reg = lambda reg: h.regs[reg]
        def write(reg,v):
            h.regs[reg] = v
        h.s.set_reg = Mock(side_effect=write)
        h.writes = []
        h.s.i2c = Mock()
        def ack(data):
            reg, hi, lo = data
            self.assertEqual(reg, 0x1a)
            v = hi*256+lo
            h.writes.append(v)
            h.regs[reg] = v
            if v == 0x0201:
                h.regs[0x1e] = (16<<11) | (17<<6)
        h.s.i2c.i2c_write_wait_ack.side_effect = ack
        h.cmd.get_int.side_effect = lambda key,*a,**kw: 1 if key=="CONFIRM" else 1000
        h.cmd.get_float.return_value = 8.
        return h

    def run_capture(self,h,candidate=True):
        a=Electrical(h.p,h.s,1000,8.,candidate)
        h.helper._run_raw_audit(h.cmd,h.s,a)
        return a

    def test_clean_candidate_restored_and_not_persisted(self):
        h=self.rig()
        a=self.run_capture(h)
        self.assertTrue(a.qualified())
        self.assertEqual(h.writes,[0x3601,0x2201,0x0201,0x2201,0x3601,0x1601])
        self.assertEqual(h.regs[0x1a],0x1601)
        self.assertEqual(h.regs[0x1e]>>11,16)
        self.assertEqual(h.s.dccal.get_drive_current(),16)
        self.assertIn("candidate=17",a.report())
        self.assertEqual(a.freq_n,1000)
        self.assertIn("clean_raw_frequency_hz",a.report())
        self.assertGreater(len(a.temps),2)
        self.assertIsNone(h.s._raw_audit)
        h.cal.apply_calibration.assert_not_called()
        self.assertFalse(any(call.args == ("configfile",) for call in h.p.lookup_object.call_args_list))

    def test_clean_extended_capture_no_extra_writes(self):
        h=self.rig()
        a=self.run_capture(h,False)
        self.assertTrue(a.qualified())
        self.assertEqual(h.writes,[])
        self.assertIn("stationary_electrical_window=CLEAN",a.report())

    def test_flags_not_qualified_even_one(self):
        h=self.rig(dirty=(20,))
        a=self.run_capture(h)
        self.assertFalse(a.qualified());self.assertTrue(a.restored)
        self.assertIn("candidate=HOLD",a.report())

    def test_invalid_temperature_during_candidate_restores(self):
        h=self.rig(); old=h.tp.get_status.side_effect
        def stale(now):
            d=old(now)
            if now>100.9:h.tp.last_temp_read_time=now-3
            return d
        h.tp.get_status.side_effect=stale
        with self.assertRaises(CommandError):
            self.run_capture(h)
        self.assertEqual(h.regs[0x1a],0x1601)
        self.assertIsNone(h.s._raw_audit)

    def test_candidate_write_failure_after_effect_restores_latches(self):
        h=self.rig();old=h.s.i2c.i2c_write_wait_ack.side_effect
        def fault(data):
            old(data)
            if data==[0x1a,0x02,0x01]:raise CommandError("lost ACK")
        h.s.i2c.i2c_write_wait_ack.side_effect=fault
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertEqual(h.regs[0x1a],0x1601)
        self.assertIsNotNone(h.s._raw_audit)
        h.m.eddy_r2_fault.assert_called_once()
        with self.assertRaises(CommandError):h.s.add_client(lambda m:True)

    def test_restore_mismatch_latches(self):
        h=self.rig();old=h.s.i2c.i2c_write_wait_ack.side_effect
        def fault(data):
            old(data)
            if data==[0x1a,0x16,0x01]:h.regs[0x1a]=0x0201
        h.s.i2c.i2c_write_wait_ack.side_effect=fault
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertIsNotNone(h.s._raw_audit)
        self.assertTrue(h.m.eddy_r2_fault.called)

    def test_no_stop_ack_never_releases(self):
        h=self.rig()
        h.s.query_ldc1612_cmd.send_wait_ack.side_effect=CommandError("stop unavailable")
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertIsNotNone(h.s._raw_audit)
        self.assertTrue(h.m.eddy_r2_fault.called)

    def test_overflow_restores_but_refuses(self):
        h=self.rig(overflow=(3,))
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertEqual(h.regs[0x1a],0x1601)
        self.assertIsNone(h.s._raw_audit)

    def test_stale_temperature_before_start_no_writes(self):
        h=self.rig();h.tp.get_status.side_effect=None
        h.tp.get_status.return_value={"temperature":32., "compensation_enabled":True,"in_calibration":False}
        h.tp.last_temp_read_time=90.
        with self.assertRaises(CommandError):self.run_capture(h)
        h.s.set_reg.assert_not_called()

    def test_native_armed_refuses_candidate(self):
        h=self.rig()
        h.s.query_ldc1612_home_state_cmd.send.return_value={"homing":1}
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertEqual(h.writes,[])
        self.assertTrue(h.m.eddy_r2_fault.called)

    def test_firmware_mismatch_no_writes(self):
        h=self.rig();h.m.get_status.return_value={"mcu_version":"unknown"}
        with self.assertRaises(CommandError):self.run_capture(h)
        h.s.set_reg.assert_not_called()

    def test_register_readback_is_read_only(self):
        h=self.rig()
        h.helper.cmd_EDDY_REGISTER_STATUS(h.cmd)
        h.s.set_reg.assert_not_called()
        self.assertEqual(h.writes,[])
        self.assertIn("IDRIVE=16",h.cmd.respond_info.call_args.args[0])
        self.assertIsNone(h.s._raw_audit)

    def test_register_readback_refuses_existing_client(self):
        h=self.rig();h.s.add_client(lambda m:True)
        with self.assertRaises(CommandError):h.helper.cmd_EDDY_REGISTER_STATUS(h.cmd)
        self.assertEqual(h.writes,[])

    def test_exclusive_native_and_api_refused(self):
        h=self.rig();a=Electrical(h.p,h.s,1000,8.,True)
        h.s.start_raw_audit(a)
        with self.assertRaises(CommandError):h.s.setup_home(100.,3e6,1,1,2)
        with self.assertRaises(CommandError):h.s._add_api_client(Mock())
        h.r.pause(104.2)
        self.assertTrue(a.restored)

    def test_no_confirmation_no_write(self):
        h=self.rig();h.cmd.get_int.side_effect=None;h.cmd.get_int.return_value=0
        with self.assertRaises(CommandError):h.helper.cmd_EDDY_DRIVE_CURRENT_TEST(h.cmd)
        h.s.set_reg.assert_not_called()

    def test_inconsistent_candidate_hold(self):
        h=self.rig();orig=h.s.read_reg
        def read(reg):
            if reg==0x1e and h.regs[0x1a]==0x0201:
                return (16<<11) | ((17+int(h.r.now)%2)<<6)
            return orig(reg)
        h.s.read_reg=read
        a=self.run_capture(h)
        self.assertFalse(a.qualified());self.assertTrue(a.restored)

    def test_actual_amplitude_pattern_rejects(self):
        h=self.rig(); orig=h.s.ffreader.pull_samples.side_effect
        i=[0]
        def pull():
            result=[]
            for t,_ in orig():
                i[0]+=1
                # 727 flagged of 1000, distributed across window.
                flagged = (i[0]*727)//1000 != ((i[0]-1)*727)//1000
                result.append((t,0x142eac9f if flagged else 0x042eac9f))
            return result
        h.s.ffreader.pull_samples.side_effect=pull
        a=self.run_capture(h,False)
        self.assertEqual(a.flagged,727)
        self.assertEqual(a.hist[1],727)
        self.assertEqual(a.freq_n,273)
        self.assertFalse(a.qualified())

    def test_endpoint_candidate_not_reported_as_valid(self):
        h=self.rig();orig=h.s.read_reg
        h.s.read_reg=lambda r: (16<<11)|(31<<6) if r==0x1e and h.regs[0x1a]==0x0201 else orig(r)
        a=self.run_capture(h)
        self.assertFalse(a.qualified());self.assertTrue(a.restored)
        self.assertIn("candidate=HOLD",a.report())

    def test_baseline_mismatch_no_automatic_write(self):
        h=self.rig(); orig=h.s.read_reg
        h.s.read_reg=lambda r: 0 if r==0x19 else orig(r)
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertEqual(h.writes,[])
        self.assertTrue(h.m.eddy_r2_fault.called)

    def test_transport_failure_during_stop_no_release(self):
        h=self.rig(); old=h.s.query_ldc1612_cmd.send_wait_ack
        def stop(*args):
            h.m.require_eddy_transport.side_effect=CommandError("transport lost")
        old.side_effect=stop
        with self.assertRaises(CommandError):self.run_capture(h)
        self.assertIsNotNone(h.s._raw_audit)
        self.assertTrue(h.m.eddy_r2_fault.called)
        self.assertNotEqual(h.regs[0x1a],0x1601)

    def test_temperature_correlation_5000(self):
        h=self.rig()
        a=Electrical(h.p,h.s,5000,30.,False)
        h.helper._run_raw_audit(h.cmd,h.s,a)
        self.assertTrue(a.qualified())
        self.assertGreater(a.last-a.first,19.9)
        self.assertGreater(len(a.temps),60)

if __name__=="__main__":unittest.main()
