"""Tests use R2.1 BatchBulkHelper and actual R2.2 producer/command."""
import unittest
from unittest.mock import Mock
from test_qualification import Harness, ns, CommandError

Audit=ns["EddyRawAudit"]
class RawAuditTests(unittest.TestCase):
    def rig(self, **kwargs):
        h=Harness(**kwargs)
        objects={n:Mock() for n in ("toolhead","print_stats","idle_timeout",
                                     "virtual_sdcard","heaters")}
        h.p.lookup_object.side_effect=lambda n: h.probe if n=="probe_eddy_current btt_eddy" else objects[n]
        h.p.is_shutdown.return_value=False
        objects["toolhead"].check_busy.side_effect=lambda now:(0.,now,True)
        objects["toolhead"].get_status.return_value={"homed_axes":"","position":[0.,0.,0.,0.]}
        objects["print_stats"].get_status.return_value={"state":"standby"}
        objects["idle_timeout"].get_status.return_value={"state":"Ready"}
        objects["virtual_sdcard"].is_active.return_value=False
        objects["heaters"].get_status.return_value={"available_heaters":["extruder","heater_bed"]}
        heater=Mock(); heater.get_status.return_value={"temperature":25.,"target":0.,"power":0.}
        objects["heaters"].lookup_heater.return_value=heater
        h.helper.probe_name="probe_eddy_current btt_eddy"
        h.cmd.get_int.return_value=250
        h.cmd.get_float.return_value=5.
        h.objects=objects
        return h
    def capture(self,h,target=250,timeout=5):
        a=Audit(h.p,h.m,target,timeout)
        h.s.start_raw_audit(a)
        return a
    def test_observed_pattern_acquires_diagnostic_only(self):
        h=self.rig(dirty=(1,2,10))
        a=self.capture(h,1000,8)
        h.r.pause(104.1)
        self.assertTrue(a.done);self.assertIsNone(a.failure)
        self.assertEqual(a.count,1000)
        self.assertEqual(a.flagged,3);self.assertEqual(a.hist[8],3)
        self.assertEqual(a.isolated,2) # first flag has no preceding clean sample
        self.assertEqual(a.longest_bad,1)
        self.assertIn("raw=0x",a.report())
        self.assertIsNone(h.s._raw_audit)
        h.cal.apply_calibration.assert_not_called()
    def test_never_publishes_data_even_clean(self):
        h=self.rig()
        a=self.capture(h)
        msgs=[];original=h.s.batch_bulk.batch_cb
        def wrap(t):
            msg=original(t);msgs.append(msg);return msg
        h.s.batch_bulk.batch_cb=wrap
        h.r.pause(101.1)
        self.assertTrue(a.done)
        self.assertTrue(msgs)
        self.assertTrue(all(m["data"]==[] and m["qualification"]["state"]=="failed" for m in msgs))
    def test_command_completion_and_cleanup(self):
        h=self.rig(dirty=(1,2,5))
        h.helper.cmd_EDDY_RAW_AUDIT(h.cmd)
        self.assertIsNone(h.s._raw_audit)
        self.assertFalse(h.s.batch_bulk.is_started)
        self.assertIn("CAPTURE COMPLETE",h.cmd.respond_info.call_args.args[0])
    def test_normal_consumer_refused_during_capture(self):
        h=self.rig();a=self.capture(h)
        with self.assertRaisesRegex(CommandError,"audit active"):
            h.s.add_client(lambda m:True)
        with self.assertRaisesRegex(CommandError,"bulk API refused"):
            h.s._add_api_client(Mock())
        with self.assertRaisesRegex(CommandError,"native home refused"):
            h.s.setup_home(100.,3e6,1,1,2)
        h.r.pause(101.1)
        self.assertIsNone(h.s._raw_audit)
    def test_existing_subscriber_refuses_audit(self):
        h=self.rig();h.s.add_client(lambda m:True)
        with self.assertRaisesRegex(CommandError,"exclusive"):
            self.capture(h)
    def test_direct_bulk_subscriber_aborts_and_sees_no_data(self):
        h=self.rig();a=self.capture(h);messages=[]
        h.s.batch_bulk.add_client(lambda m: messages.append(m) or False)
        h.r.pause(100.2)
        self.assertIn("subscriber",a.failure)
        self.assertEqual(messages[0]["data"],[])
        self.assertIsNone(h.s._raw_audit)
    def test_overflow_aborts(self):
        h=self.rig(overflow=(3,));a=self.capture(h)
        h.r.pause(100.5);self.assertIn("overflow",a.failure)
        self.assertLess(a.count,250)
    def test_gap_aborts(self):
        h=self.rig(gap=(5,));a=self.capture(h)
        h.r.pause(100.6);self.assertIn("discontinuous",a.failure)
    def test_heater_or_motion_refused(self):
        for mode in ("heat","move","homed","print"):
            h=self.rig()
            if mode=="heat":
                h.objects["heaters"].lookup_heater.return_value.get_status.return_value["target"]=60.
            elif mode=="move":h.objects["toolhead"].check_busy.side_effect=lambda t:(t+1,t,False)
            elif mode=="homed":h.objects["toolhead"].get_status.return_value["homed_axes"]="xyz"
            else:h.objects["virtual_sdcard"].is_active.return_value=True
            with self.assertRaises(CommandError):self.capture(h)
            self.assertFalse(h.s.batch_bulk.is_started)
    def test_motion_detected_during_capture(self):
        h=self.rig();a=self.capture(h)
        h.r.pause(100.2)
        h.objects["toolhead"].get_status.return_value["position"][2]=1.
        h.r.pause(100.4)
        self.assertIn("position changed",a.failure)
    def test_transport_loss_aborts(self):
        h=self.rig();a=self.capture(h)
        h.m.require_eddy_transport.side_effect=CommandError("disconnect")
        h.r.pause(100.2);self.assertIn("disconnect",a.failure)
    def test_deadline_and_empty_stream(self):
        h=self.rig(empty=tuple(range(1,100)))
        h.cmd.get_float.return_value=2.
        with self.assertRaisesRegex(CommandError,"incomplete/refused"):
            h.helper.cmd_EDDY_RAW_AUDIT(h.cmd)
        self.assertIsNone(h.s._raw_audit)
    def test_stop_ack_failure_latches_hold(self):
        h=self.rig()
        h.s.query_ldc1612_cmd.send_wait_ack.side_effect=CommandError("ack fault")
        with self.assertRaisesRegex(CommandError,"incomplete/refused"):
            h.helper.cmd_EDDY_RAW_AUDIT(h.cmd)
        self.assertIsNotNone(h.s._raw_audit)
        with self.assertRaisesRegex(CommandError,"audit active"):
            h.s.add_client(lambda m:True)
    def test_label_nibble_no_sentinel_in_reported_revision(self):
        f=ns["raw_error_label"]
        self.assertEqual(f(0xf1234567),"under_range+over_range+watchdog+amplitude")
        self.assertEqual(f(0xffff0003),"under_range+over_range+watchdog+amplitude")
    def test_no_false_good_from_zero_payload(self):
        h=self.rig();a=Audit(h.p,h.m,250,5.)
        raw=[(100.+i*.004,0 if i==2 else 0x01234567) for i in range(1,26)]
        a.observe(raw,0,100.1,100.1)
        self.assertEqual(a.zero,1);self.assertEqual(a.flagged,0)
        self.assertEqual(a.isolated,1)
    def test_examples_bounded_persistent_flags(self):
        h=self.rig(dirty=tuple(range(1,50)),base_error_bits=25)
        a=self.capture(h)
        h.r.pause(101.1)
        self.assertEqual(a.flagged,250);self.assertEqual(len(a.examples),32)
        self.assertEqual(a.longest_bad,250)
        self.assertEqual(a.longest_clean,0)
    def test_stale_and_future_raw_time(self):
        for ts in (99.,101.):
            h=self.rig();a=Audit(h.p,h.m,250,5.)
            a.observe([(ts,0x01234567)],0,100.1,100.1)
            self.assertIn("stale/future",a.failure)
            self.assertEqual(a.count,0)
    def test_start_failure_keeps_hold(self):
        h=self.rig();h.s.read_reg=lambda r:0
        with self.assertRaisesRegex(CommandError,"Invalid ldc1612"):
            self.capture(h)
        self.assertIsNotNone(h.s._raw_audit)
        with self.assertRaisesRegex(CommandError,"audit active"):
            h.s.add_client(lambda m:True)
    def test_clean_stream_normal_api_still_delegates(self):
        h=self.rig()
        h.s.batch_bulk._add_api_client=Mock()
        req=Mock();h.s._add_api_client(req)
        h.s.batch_bulk._add_api_client.assert_called_once_with(req)
    def test_nan_timeout_refused(self):
        h=self.rig()
        with self.assertRaisesRegex(CommandError,"bounds"):
            Audit(h.p,h.m,250,float("nan"))
    def test_r21_strict_remains_after_raw_audit(self):
        h=self.rig(dirty=(1,2,10))
        a=self.capture(h);h.r.pause(101.1)
        self.assertTrue(a.done);self.assertIsNone(h.s._raw_audit)
        with self.assertRaisesRegex(CommandError,"raw sensor errors"):
            h.collect(250,5)
if __name__=="__main__":unittest.main()
