"""R2.4 offline integration regressions using actual host class bodies.
MCU/serial, physical motion and clocks are simulated, not hardware evidence.
"""
import ast
import logging
import math
import os
from pathlib import Path
import types
import unittest
from unittest.mock import Mock
from test_containment_transaction import Endstop, CommandError, Homing as HomingMove

ROOT = Path(__file__).resolve().parents[1]
BASE = Path(os.environ['EDDY_AUDIT_ROOT'])/'klippy'
def load(name, classes, extra=None):
    f=ROOT/'patch'/name
    if not f.exists(): f=BASE/name
    ns=dict(logging=logging, math=math)
    ns.update(extra or {})
    tree=ast.parse(f.read_text())
    nodes=[n for n in tree.body if isinstance(n, ast.ClassDef) and n.name in classes]
    exec(compile(ast.Module(body=nodes,type_ignores=[]),str(f),'exec'),ns)
    return ns
Legacy=load('mcu.py',['MCU_trsync'])['MCU_trsync']
ffi=Mock()
upgrade=load('upgrade/mcu.py',['MCU_trsync','TriggerDispatch'],
             dict(creality_mcu=types.SimpleNamespace(MCU_trsync=Legacy),
                  chelper=types.SimpleNamespace(get_ffi=lambda:(Mock(),ffi)),
                  TRSYNC_TIMEOUT=.05,TRSYNC_SINGLE_MCU_TIMEOUT=.25))
Modern=upgrade['MCU_trsync']; Dispatch=upgrade['TriggerDispatch']
UART=load('extras/tmc_uart.py',['MCU_TMC_uart_bitbang'])['MCU_TMC_uart_bitbang']
TMC=load('extras/tmc.py',['TMCErrorCheck','TMCCommandHelper'])
CFS=load('extras/auto_addr_wrapper.py',['AutoAddrWrapper'],
         dict(cmd_timeout={161:1.},MAX_LOST_CNT=3,ONLINE_STATE_OFFLINE=0))['AutoAddrWrapper']

class MixedDispatch(unittest.TestCase):
    def rig(self, name='eddy', peer=True):
        d=Dispatch.__new__(Dispatch);d._mcu=Mock();d._mcu.get_name.return_value=name
        d._mcu.is_fileoutput.return_value=False;d._trdispatch=object()
        d._eddy_r24_mixed=False
        primary=Modern.__new__(Modern);primary.start=Mock();primary.stop=Mock(return_value=1)
        legacy=Legacy.__new__(Legacy);legacy.start=Mock()
        legacy._mcu=Mock();legacy._mcu.is_fileoutput.return_value=False
        legacy._mcu.get_printer.return_value.command_error=CommandError
        legacy._oid=12;legacy._steppers=[Mock()]
        legacy._trsync_query_cmd=Mock()
        legacy._trsync_query_cmd.send.return_value={'trigger_reason':3}
        d._trsyncs=[primary]+([legacy] if peer else [])
        ffi.reset_mock()
        return d,primary,legacy
    def test_mixed_wire_reason_and_native_hit(self):
        d,p,l=self.rig(); d.start(100.)
        ffi.trdispatch_start.assert_called_once_with(d._trdispatch,3)
        self.assertEqual(d.stop(),Modern.REASON_ENDSTOP_HIT)
        l._trsync_query_cmd.send.assert_called_once_with([12,4])
        l._steppers[0].note_homing_end.assert_called_once()
    def test_legacy_timeout_never_passes(self):
        d,p,l=self.rig();d.start(100.)
        l._trsync_query_cmd.send.return_value={'trigger_reason':2}
        self.assertEqual(d.stop(),Modern.REASON_COMMS_TIMEOUT)
    def test_peer_missing_propagation_never_passes(self):
        d,p,l=self.rig();d.start(100.)
        l._trsync_query_cmd.send.side_effect=lambda args: {'trigger_reason':args[1]}
        self.assertEqual(d.stop(),Modern.REASON_COMMS_TIMEOUT)
    def test_missing_peer_response_fails_not_typeerror(self):
        d,p,l=self.rig();d.start(100.);l._trsync_query_cmd.send.return_value=None
        with self.assertRaisesRegex(CommandError,'peer response absent'):d.stop()
    def test_primary_error_preserved(self):
        for reason in [4,5,6]:
            d,p,l=self.rig();d.start(100.);p.stop.return_value=reason
            self.assertEqual(d.stop(),reason)
    def test_primary_nonhit_never_passes(self):
        for reason in [0,2,3]:
            d,p,l=self.rig();d.start(100.);p.stop.return_value=reason
            self.assertNotEqual(d.stop(),1)
    def test_other_dispatch_unchanged(self):
        d,p,l=self.rig('other');d.start(100.)
        ffi.trdispatch_start.assert_called_once_with(d._trdispatch,2)
        self.assertEqual(d.stop(),1);l._trsync_query_cmd.send.assert_called_once_with([12,3])
    def test_single_mcu_unchanged(self):
        d,p,l=self.rig(peer=False);d.start(100.)
        ffi.trdispatch_start.assert_called_once_with(d._trdispatch,2)
        self.assertEqual(d.stop(),1)

class Clearance(unittest.TestCase):
    def rig(self):
        e=Endstop.__new__(Endstop);e._mcu=Mock();e._mcu.is_fileoutput.return_value=False
        e._gather=Mock();e._printer=Mock();e._printer.command_error=CommandError
        e._printer.get_reactor().monotonic.return_value=100.
        e._calibration=Mock();e._calibration.height_to_freq.return_value=3156500.
        e._z_offset=2.5;e._sensor_helper=Mock();e._dispatch=Mock()
        helper=Mock();helper.probe_name='probe';probe=Mock();probe.sensor_helper=e._sensor_helper
        tool=Mock();gcode=Mock()
        objects={'toolhead':tool,'eddy_z_acquire':helper,'probe':probe,'gcode':gcode}
        e._printer.lookup_object.side_effect=lambda name:objects[name]
        state={'pending':True,'freq':3156600.}
        def drain():
            state['pending']=False
            state['freq']=3150000.
        tool.wait_moves.side_effect=drain
        tool.check_busy.side_effect=lambda now:(100.,99. if state['pending'] else 101.,not state['pending'])
        helper._fresh_frequency.side_effect=lambda *a,**kw:state['freq']
        return e,tool,helper,state
    def test_retract_drained_before_samples_and_arm(self):
        e,tool,h,state=self.rig()
        e.eddy_r2_validate_home()
        tool.wait_moves.assert_called_once()
        h._fresh_frequency.assert_called_once()
        self.assertFalse(state['pending'])
        e.home_start(100.2,.001,4,.001)
        e._dispatch.start.assert_called_once_with(100.2)
    def test_queue_not_drained_refuses_before_sampling(self):
        e,tool,h,state=self.rig();tool.wait_moves.side_effect=lambda:None
        with self.assertRaisesRegex(CommandError,'completed motion'): e.eddy_r2_validate_home()
        h._fresh_frequency.assert_not_called();e._dispatch.start.assert_not_called()
        self.assertIsNone(e._eddy_r2_validated_at)
    def test_unsafe_current_frequency_still_refused(self):
        e,tool,h,state=self.rig();h._fresh_frequency.side_effect=None
        h._fresh_frequency.return_value=3156600.
        with self.assertRaisesRegex(CommandError,'not clear'):e.eddy_r2_validate_home()
        self.assertIsNone(e._eddy_r2_validated_at)
    def test_nonfinite_freq_refused(self):
        e,tool,h,state=self.rig();h._fresh_frequency.side_effect=None
        h._fresh_frequency.return_value=float('nan')
        with self.assertRaises(CommandError):e.eddy_r2_validate_home()
    def test_second_pass_requires_independent_current_window(self):
        e,tool,h,state=self.rig()
        e.eddy_r2_validate_home();e.home_start(100.2,.001,4,.001)
        e._dispatch.stop.return_value=1;e._sensor_helper.clear_home.return_value=100.4
        self.assertEqual(e.home_wait(100.5),100.4)
        # The Creality second pass has queued a retract; old code would
        # sample the still-triggered first-pass frequency here.
        state.update(pending=True,freq=3156600.)
        e.eddy_r2_validate_home();e.home_start(101.2,.001,4,.001)
        self.assertEqual(tool.wait_moves.call_count,2)
        self.assertEqual(h._fresh_frequency.call_count,2)
        e._sensor_helper.clear_home.return_value=101.4
        self.assertEqual(e.home_wait(101.5),101.4)
        self.assertEqual(e._gather.require_through.call_count,2)
    def test_actual_creality_home_rails_runs_both_native_passes(self):
        # Run actual Creality rails + move logic, not a replacement home_rails.
        # Synthetic coordinates deliberately do not affect physical frequency.
        e,tool,h,state=self.rig()
        source=(ROOT/'patch/extras/homing.py').read_text()
        ns={'math':math,'logging':logging}
        exec(compile(source,'homing.py','exec'),ns)
        rail=Mock();rail.get_endstops.return_value=[(e,'z')]
        rail.get_homing_info.return_value=types.SimpleNamespace(
            speed=10.,retract_dist=2.,retract_speed=10.,second_homing_speed=1.)
        st=Mock();st.get_name.return_value='stepper_z';st.get_step_dist.return_value=.001
        st.calc_position_from_coord.side_effect=lambda pos:pos[2]
        state.update(pending=False,freq=3150000.,pos=[150.,150.,3.8,0.],
                     step=3000,ptime=100.,moves=0,clears=[])
        st.get_mcu_position.side_effect=lambda:state['step']
        st.get_past_mcu_position.side_effect=lambda tt:state['step']
        st.get_commanded_position.side_effect=lambda:state['pos'][2]
        tool.get_kinematics.return_value.get_steppers.return_value=[st]
        e._dispatch.get_steppers.return_value=[st]
        tool.get_position.side_effect=lambda:list(state['pos'])
        def setpos(pos,**kwargs):state['pos']=list(pos)
        tool.set_position.side_effect=setpos
        tool.get_last_move_time.side_effect=lambda:state['ptime']
        def retract(pos,speed):
            state['pos']=list(pos);state['pending']=True
        tool.move.side_effect=retract
        def drip(pos,speed,completion):
            state['moves']+=1
            state['step']-=100
            state['ptime']+=.2
            state['freq']=3156600.
        tool.drip_move.side_effect=drip
        def fresh(*args,**kwargs):
            state['clears'].append((state['pending'],state['freq']))
            return state['freq']
        h._fresh_frequency.side_effect=fresh
        e._dispatch.stop.return_value=1
        e._sensor_helper.clear_home.side_effect=lambda:state['ptime']-.05
        home=ns['Homing'](e._printer)
        home.home_rails([rail],[None,None,6.5,None],[None,None,2.5,None])
        self.assertEqual(state['moves'],2)
        self.assertEqual(state['clears'],[(False,3150000.),(False,3150000.)])
        self.assertEqual(tool.move.call_count,1)
        self.assertEqual(e._gather.require_through.call_count,2)
        self.assertEqual(state['pos'][2],2.5)
        e._mcu.eddy_r2_fault.assert_not_called()
    def test_fault_logs_original_error(self):
        e,tool,h,state=self.rig()
        move=HomingMove.__new__(HomingMove);move.endstops=[(e,'z')]
        move._homing_move=Mock(side_effect=CommandError('exact initiating error'))
        with self.assertLogs(level='ERROR') as logs:
            with self.assertRaisesRegex(CommandError,'exact initiating error'):
                move.homing_move([],1.)
        self.assertIn('exact initiating error',' '.join(logs.output))
        e._mcu.eddy_r2_fault.assert_called_once_with('Eddy homing failed: exact initiating error')

class Shutdown(unittest.TestCase):
    def uart(self):
        u=UART.__new__(UART);u.mcu=Mock();u.mcu.get_printer.return_value.command_error=CommandError
        u.analog_mux=None;u.oid=3;u.tmcuart_send_cmd=Mock();u._encode_read=Mock()
        u._encode_write=Mock();u._decode_read=Mock(return_value=42)
        return u
    def test_missing_uart_read_error_not_typeerror(self):
        u=self.uart();u.tmcuart_send_cmd.send.return_value=None
        with self.assertRaisesRegex(CommandError,'no response'):u.reg_read(None,0,1)
        u._decode_read.assert_not_called()
    def test_valid_uart_read(self):
        u=self.uart();u.tmcuart_send_cmd.send.return_value={'read':b'x'}
        self.assertEqual(u.reg_read(None,0,1),42)
    def test_missing_uart_write_error(self):
        u=self.uart();u.tmcuart_send_cmd.send.return_value=None
        with self.assertRaisesRegex(CommandError,'no response'):u.reg_write(None,0,1,2)
    def test_valid_uart_write(self):
        u=self.uart();u.tmcuart_send_cmd.send.return_value={'read':b''}
        u.reg_write(None,0,1,2)
    def test_after_shutdown_no_new_periodic_uart_reads(self):
        e=TMC['TMCErrorCheck'].__new__(TMC['TMCErrorCheck']);e.printer=Mock()
        e.printer.is_shutdown.return_value=True;e.printer.get_reactor.return_value.NEVER=999.
        e._query_register=Mock()
        self.assertEqual(e._do_periodic_check(100.),999.);e._query_register.assert_not_called()
    def cfs(self):
        c=CFS.__new__(CFS);c.printer=Mock();c.printer.is_shutdown.return_value=False
        c._serial=Mock();c._serial.cmd_send_data_with_response.return_value=b'abc'
        c.print_buff=Mock();c.data_handler=Mock()
        p=types.SimpleNamespace(slave_addr=1,length=5,status=0,function_code=161,data=[])
        return c,p
    def test_cfs_normal_response_unchanged(self):
        c,p=self.cfs();c.send_package(p);c.data_handler.assert_called_once_with(b'abc')
    def test_cfs_shutdown_during_query_stops_callback(self):
        c,p=self.cfs();c.printer.is_shutdown.side_effect=[False,True]
        c.send_package(p);c.data_handler.assert_not_called()
    def test_cfs_shutdown_before_query(self):
        c,p=self.cfs();c.printer.is_shutdown.return_value=True
        c.send_package(p);c._serial.cmd_send_data_with_response.assert_not_called()

if __name__=='__main__':unittest.main()
