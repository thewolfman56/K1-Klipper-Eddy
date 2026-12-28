"""Exercise actual LDC1612 and BatchBulkHelper class bodies; hardware is mocked."""
import ast
import math
import logging
import os
from pathlib import Path
import types
import unittest
from unittest.mock import Mock
BASE=Path(__file__).resolve().parents[1]
AUDIT=Path(os.environ["EDDY_AUDIT_ROOT"])/"klippy"
class CommandError(Exception): pass
def get_nodes(path,names):
    return [n for n in ast.parse(path.read_text()).body
            if getattr(n,"name",None) in names]
ns=dict(math=math, logging=logging, BATCH_INTERVAL=.5,
        LDC1612_FREQ=12000000, LDC1612_MANUF_ID=0x5449,LDC1612_DEV_ID=0x3055,
        REG_MANUFACTURER_ID=0x7e,REG_DEVICE_ID=0x7f,
        REG_RCOUNT0=8,REG_OFFSET0=12,REG_SETTLECOUNT0=16,
        REG_CLOCK_DIVIDERS0=20,REG_ERROR_CONFIG=25,REG_MUX_CONFIG=27,
        REG_CONFIG=26,REG_DRIVE_CURRENT0=30,SETTLETIME=.005,DEGLITCH=5,
        OUT_OF_RANGE=99.9)
def load(path,names):
    exec(compile(ast.Module(body=get_nodes(path,names),type_ignores=[]),str(path),"exec"),ns)
load(AUDIT/"extras/upgrade/bulk_sensor.py",["BatchBulkHelper","FixedFreqReader"])
load(Path(os.environ["EDDY_AUDIT_ROOT"])/"klippy/extras/upgrade/ldc1612.py",["EddyBatchQualification","EddyVerifiedWindow","describe_batch","LDC1612","EddyRawAudit","EddyElectricalAudit","raw_error_label"])
ns["ldc1612"]=types.SimpleNamespace(EddyVerifiedWindow=ns["EddyVerifiedWindow"])
load(Path(os.environ["EDDY_AUDIT_ROOT"])/"klippy/extras/eddy_z_acquire.py",["EddyZAcquire"])
load(AUDIT/"extras/upgrade/probe_eddy_current.py",["EddyGatherSamples"])
Q=ns["EddyBatchQualification"]; W=ns["EddyVerifiedWindow"]; LDC=ns["LDC1612"]
class Reactor:
    NEVER=9999999.
    def __init__(self):
        self.now=100.
        self.timer=None
    def monotonic(self):return self.now
    def register_timer(self,cb,when):
        self.timer=[cb,when]
        return self.timer
    def unregister_timer(self,timer):
        self.timer=None
    def pause(self,until):
        while self.timer is not None and self.timer[1]<=until:
            timer=self.timer
            self.now=timer[1]
            nxt=timer[0](self.now)
            if self.timer is timer:timer[1]=nxt
        self.now=until
class Harness:
    def __init__(self, dirty=(), overflow=(), empty=(), gap=(), base_error_bits=1):
        self.r=Reactor();self.p=Mock();self.p.command_error=CommandError
        self.p.get_reactor.return_value=self.r
        self.m=Mock();self.m.estimated_print_time.side_effect=lambda t:t
        self.cal=Mock();self.cal.is_calibrated.return_value=True
        self.s=LDC.__new__(LDC);self.s.printer=self.p;self.s.mcu=self.m
        self.s.calibration=self.cal;self.s.name="btt_eddy";self.s.oid=1
        self.s.data_rate=250;self.s._eddy_epoch=0;self.s._eddy_qualification=None;self.s._raw_audit=None
        self.s.last_error_count=0
        self.s.read_reg=lambda reg:0x5449 if reg==0x7e else 0x3055
        self.s.set_reg=Mock();self.s.dccal=Mock();self.s.dccal.get_drive_current.return_value=15;self.s.query_ldc1612_cmd=Mock()
        self.s.ffreader=Mock();self.s.ffreader.get_last_overflows.side_effect=lambda: self.of
        self.s.get_mcu=lambda:self.m
        self.n=0;self.of=0
        def reset():
            self.n=0;self.of=0;self.first=self.r.now
        def pull():
            self.n+=1
            if self.n in overflow:self.of+=1
            if self.n in empty:return []
            raw=70000000
            if self.n in gap:
                # repeat entire prior batch (invalid timestamps)
                start=self.first+(self.n-2)*.1
            else:start=self.first+(self.n-1)*.1
            data=[(start+(i+1)*.004,raw) for i in range(25)]
            if self.n in dirty:
                for i in range(min(base_error_bits,25)):
                    data[i]=(data[i][0],(raw + 10000000) | 0x80000000)
            return data
        self.s.ffreader.note_start.side_effect=reset
        self.s.ffreader.pull_samples.side_effect=pull
        self.s.batch_bulk=ns["BatchBulkHelper"](self.p,self.s._process_batch,
                         self.s._start_measurements,self.s._finish_measurements,.1)
        self.probe=Mock();self.probe.sensor_helper=self.s
        self.probe.calibration=self.cal;self.probe.add_client=self.s.add_client
        self.cmd=Mock();self.cmd.error.side_effect=lambda msg:CommandError(msg)
        self.helper=ns["EddyZAcquire"].__new__(ns["EddyZAcquire"])
        self.helper.printer=self.p
    def collect(self,n=250,timeout=5):
        return self.helper._collect_fresh(self.cmd,self.probe,n,timeout)
class Qualification(unittest.TestCase):
    def test_actual_lifecycle_one_startup_error_discarded(self):
        h=Harness(dirty=(1,))
        result,report,span=h.collect()
        self.assertEqual(len(result),250)
        self.assertIn("errors=1",report)
        self.assertIn("overflows=0",report)
        self.assertGreaterEqual(span,.99)
        self.assertTrue(all(v == round(12000000. * 70000000 / (1<<28), 3) for v in result))
        self.assertEqual(h.s._eddy_epoch,1)
        self.assertFalse(h.s.batch_bulk.is_started)
    def test_1000_samples_with_startup_error(self):
        h=Harness(dirty=(1,));f,r,span=h.collect(1000,8)
        self.assertEqual(len(f),1000);self.assertGreater(span,3.99)
    def test_clean_startup_discarded(self):
        h=Harness();out=[]
        h.s.add_client(lambda m:out.append(m) or True)
        h.r.pause(100.31)
        self.assertEqual(sum(len(m["data"]) for m in out),0)
        self.assertEqual(out[-1]["qualification"]["state"],"qualified")
        h.r.pause(100.41)
        self.assertEqual(len(out[-1]["data"]),25)
    def test_startup_overflow_is_terminal(self):
        h=Harness(overflow=(1,))
        with self.assertRaisesRegex(CommandError,"overflow.*overflows=1"):h.collect()
    def test_new_error_after_qualification(self):
        h=Harness(dirty=(5,))
        with self.assertRaisesRegex(CommandError,"raw sensor errors.*errors=1"):h.collect()
    def test_persistent_startup_errors(self):
        h=Harness(dirty=tuple(range(1,10)),base_error_bits=12)
        with self.assertRaisesRegex(CommandError,"raw sensor errors.*errors=36"):h.collect()
    def test_persistent_after_time_limit(self):
        h=Harness(dirty=tuple(range(1,12)))
        with self.assertRaisesRegex(CommandError,"raw sensor errors"):h.collect()
    def test_startup_empty_batches_timeout(self):
        h=Harness(empty=tuple(range(1,25)))
        with self.assertRaisesRegex(CommandError,"startup qualification deadline"):h.collect()
    def test_midstream_empty_gap(self):
        h=Harness(empty=(5,))
        with self.assertRaisesRegex(CommandError,"discontinuous"):h.collect()
    def test_repeated_batch(self):
        h=Harness(gap=(5,))
        with self.assertRaisesRegex(CommandError,"discontinuous"):h.collect()
    def test_reset_fresh_epoch(self):
        h=Harness(dirty=(1,));h.collect(25)
        first=h.s._eddy_epoch
        h.collect(25);self.assertEqual(h.s._eddy_epoch,first+1)
    def test_new_subscriber_to_running_qualified_stream(self):
        h=Harness(dirty=(1,));h.s.add_client(lambda m:True)
        h.r.pause(100.8)
        result,report,span=h.collect(25)
        self.assertEqual(len(result),25)
        self.assertIn("errors=1",report)
        self.assertEqual(h.s._eddy_epoch,1)
    def test_consumer_rejects_missing_metadata(self):
        w=W(100.);w.consume({"data":[],"errors":0,"overflows":0},100.)
        self.assertIn("qualification",w.failure)
    def test_consumer_new_epoch(self):
        h=Harness();out=[];h.s.add_client(lambda m:out.append(m) or True)
        h.r.pause(100.41)
        msg=out[-1];w=W(100.);self.assertTrue(w.consume(msg,100.41))
        new=dict(msg,qualification=dict(msg["qualification"],epoch=2))
        self.assertFalse(w.consume(new,100.41));self.assertIn("epoch changed",w.failure)
    def test_counter_regression_terminal(self):
        q=Q(1,100.)
        q.ingest([],1,0,100.1,100.1)
        msg=q.ingest([],0,0,100.2,100.2)
        self.assertEqual(msg["qualification"]["state"],"failed")
        self.assertIn("regressed",msg["qualification"]["reason"])
    def test_actual_fixed_freq_counter_wrap(self):
        r=ns["FixedFreqReader"].__new__(ns["FixedFreqReader"])
        r.query_status_cmd=Mock()
        r.query_status_cmd.send.return_value={"clock":100,"next_sequence":0,"buffered":0,"possible_overflows":1,"query_ticks":1}
        r.mcu=Mock();r.mcu.clock32_to_clock64.side_effect=lambda c:c
        r.oid=1;r.last_sequence=0;r.last_overflows=65535;r.max_query_duration=100
        r.samples_per_block=12;r.bytes_per_sample=4;r.clock_sync=Mock()
        r._update_clock()
        self.assertEqual(r.last_overflows,65537)
    def test_active_gather_qualifies_before_use(self):
        h=Harness(dirty=(1,))
        g=ns["EddyGatherSamples"](h.p,h.s,h.cal,2.5)
        self.assertTrue(g._window.ready)
        g._require_samples_available()
        self.assertGreater(h.r.now,100.4)
        g.finish()
    def test_gather_fault_during_active_session(self):
        h=Harness(dirty=(5,))
        g=ns["EddyGatherSamples"](h.p,h.s,h.cal,2.5)
        h.r.pause(100.51)
        h.m.eddy_r2_fault.assert_called_once()
        with self.assertRaises(CommandError):g._require_samples_available()
    def test_gather_producer_failure_before_motion(self):
        h=Harness(overflow=(1,))
        with self.assertRaisesRegex(CommandError,"overflow"):ns["EddyGatherSamples"](h.p,h.s,h.cal,2.5)
    def test_transport_loss_before_request(self):
        h=Harness();h.m.require_eddy_transport.side_effect=CommandError("transport lost")
        with self.assertRaisesRegex(CommandError,"transport lost"):h.collect()
        self.assertEqual(h.s._eddy_epoch,0)
    def test_timeout_does_not_return_partial_window(self):
        h=Harness()
        with self.assertRaisesRegex(CommandError,"incomplete fresh set"):
            h.collect(1000,1.)
    def test_gather_waits_through_trigger(self):
        h=Harness();g=ns["EddyGatherSamples"](h.p,h.s,h.cal,2.5)
        future=h.r.now+.15
        g.require_through(future)
        self.assertGreaterEqual(g._window.last,future)
        g.finish()
    def test_gather_rejects_trigger_window_fault(self):
        h=Harness(dirty=(5,));g=ns["EddyGatherSamples"](h.p,h.s,h.cal,2.5)
        with self.assertRaisesRegex(CommandError,"raw sensor errors"):
            g.require_through(h.r.now+.15)
    def test_qualified_to_warming_regression(self):
        h=Harness();out=[];h.s.add_client(lambda m:out.append(m) or True)
        h.r.pause(100.31)
        w=W(100.);w.consume(out[-1],100.31)
        self.assertFalse(w.ready)
        msg=dict(out[-1],qualification=dict(out[-1]["qualification"],state="warming"))
        w.consume(msg,100.31);self.assertIn("regressed",w.failure)
    def test_pre_subscription_samples_not_reused(self):
        h=Harness();out=[];h.s.add_client(lambda m:out.append(m) or True)
        h.r.pause(100.41)
        w=W(100.41);self.assertEqual(w.consume(out[-1],100.41),[])
        self.assertFalse(w.ready)
        h.r.pause(100.51)
        data=w.consume(out[-1],100.51)
        self.assertTrue(data);self.assertTrue(all(s[0]>=100.41 for s in data))
    def test_stale_consumer_guard(self):
        h=Harness();out=[];h.s.add_client(lambda m:out.append(m) or True)
        h.r.pause(100.41)
        w=W(100.);w.consume(out[-1],100.41)
        with self.assertRaisesRegex(ValueError,"stale"):w.require(102.)
if __name__=="__main__":unittest.main()
