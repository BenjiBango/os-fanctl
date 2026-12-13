#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
# Copyright (c) 2026 Abdelmonem Awad <eg2@live.com>
# Origin: os-fanctl (https://github.com/AbdelmonemAwad/os-fanctl).
"""Exercise header identification without accessing fan hardware."""

import importlib.util
import fcntl
import io
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock


ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / 'src' / 'opnsense' / 'scripts' / 'fanctl'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('header_test', SCRIPTS / 'header-test.py')
header = importlib.util.module_from_spec(spec)
spec.loader.exec_module(header)
spec = importlib.util.spec_from_file_location('dc_curve', SCRIPTS / 'dc-curve.py')
dc_curve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dc_curve)


class DcCurveTest(unittest.TestCase):
    def test_watchdog_restores_promptly_when_test_process_dies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = pathlib.Path(directory)
            marker = root / 'released'
            helper = root / 'helper'
            helper.write_text('#!/bin/sh\nprintf released > "%s"\n' % marker)
            helper.chmod(0o700)
            ready_read, ready_write = os.pipe()
            child = os.fork()
            if child == 0:
                os.close(ready_read)
                try:
                    dc_curve.response.RUN_DIR = directory
                    dc_curve.response.DEADMAN_LOG = str(root / 'watchdog.json')
                    guard = dc_curve.response.Deadman(str(helper), 2, 60, watch_parent=True)
                    guard.arm()
                    os.write(ready_write, b'1')
                finally:
                    os._exit(0)
            os.close(ready_write)
            self.assertEqual(os.read(ready_read, 1), b'1')
            os.close(ready_read)
            os.waitpid(child, 0)
            deadline = time.monotonic() + 8
            while not (root / 'watchdog.json').exists() and time.monotonic() < deadline:
                time.sleep(0.1)
            self.assertEqual(marker.read_text(), 'released')
            self.assertTrue(json.loads((root / 'watchdog.json').read_text())['fired'])

    def exercise_dc_curve(self, commands, start, duties):
        device = mock.Mock()
        device.channel_status.return_value = {'output_type': 'dc', 'rpm': 1234,
                                              'rpm_stable': True}
        device.status.return_value = {'channels': [
            {'channel': 1, 'rpm': 1000, 'rpm_stable': True},
            {'channel': 4, 'rpm': 1000, 'rpm_stable': True}]}
        device.release.return_value = {'written': True, 'restored_from': 'saved-original'}
        guard = mock.Mock()
        guard.alive.return_value = True
        guard.disarm.return_value = False
        stream = io.StringIO(commands)
        with mock.patch.object(dc_curve.os, 'getuid', return_value=0), \
             mock.patch.object(dc_curve.fanctl, 'load_table', return_value={}), \
             mock.patch.object(dc_curve.fanctl, 'match_model',
                               return_value=('sophos-xg-330r1', {})), \
             mock.patch.object(dc_curve.fanctl, 'read_pid', return_value=None), \
             mock.patch.object(dc_curve.os.path, 'lexists', return_value=False), \
             mock.patch.object(dc_curve.response, 'OurLock'), \
             mock.patch.object(dc_curve.response, 'daemon_running', return_value=False), \
             mock.patch.object(dc_curve.response, 'Deadman', return_value=guard), \
             mock.patch.object(dc_curve.chip, 'Chip', return_value=device), \
             mock.patch.object(dc_curve.header, '_channel', return_value=2), \
             mock.patch.object(dc_curve.header, '_temperature', return_value=40), \
             mock.patch.object(dc_curve.header, '_check_output'), \
             mock.patch.object(dc_curve.select, 'select', return_value=([stream], [], [])), \
             mock.patch.object(dc_curve, 'MIN_STEP_SECONDS', 0), \
             mock.patch.object(sys, 'stdin', stream), \
             mock.patch.object(sys, 'stdout', io.StringIO()):
            self.assertTrue(dc_curve.run(start))
        self.assertEqual(device.set_duty.call_args_list,
                         [mock.call(2, duty) for duty in duties])
        device.release.assert_called_once_with(2)
        guard.disarm.assert_called_once()

    def test_ten_percent_steps_and_restoration(self):
        self.exercise_dc_curve('\n' * 10 + 'q\n', 100, range(100, -1, -10))

    def test_start_at_thirty_and_increase_immediately(self):
        self.exercise_dc_curve('up\nq\n', 30, (30, 40))


class ApplianceMappingTest(unittest.TestCase):
    def test_channel_exposes_the_current_output_type(self):
        hardware = header.fanctl.Hardware()
        for output_type in ('dc', 'pwm', None):
            entry = {'channel': 2, 'alias': 'CPUFAN', 'output_type': output_type}
            self.assertEqual(hardware._channel(entry)['output_type'], output_type)

    def test_unsupported_pwm_is_a_no_write_refusal(self):
        error = header.chip._classify(11, 'PWM below 100% is not supported', 'duty')
        self.assertIsInstance(error, header.chip.Refused)
        self.assertIn('PWM below 100%', error.message)
        self.assertIn(error.code, header.fanctl.NOTHING_WRITTEN)

    def test_removed_channels_remain_visible_to_fingerprint_but_are_not_drivable(self):
        table = json.loads((SCRIPTS / 'fans.json').read_text())
        entry = table['models']['sophos-xg-330r1']
        names = ('SYSFAN', 'CPUFAN', 'AUXFAN0', 'AUXFAN1', 'AUXFAN2')
        found = {'chip': 'Winbond W83627DHG', 'hwm_base': '0xa00',
                 'channels': [{'name': name} for name in names]}
        self.assertTrue(header.fanctl.fingerprint(entry, found)[0])
        for name in ('AUXFAN0', 'AUXFAN2'):
            self.assertFalse(header.probe.table_permits(entry, name)[0])
        for name in ('SYSFAN', 'CPUFAN', 'AUXFAN1'):
            self.assertTrue(header.probe.table_permits(entry, name)[0])
            self.assertIsNone(header.fanctl.floor_for(name, entry, {}, {})[0])

    def test_control_contract_permits_confirmed_channels_but_not_undescribed_channels(self):
        entry = json.loads((SCRIPTS / 'fans.json').read_text())['models']['sophos-xg-330r1']
        found = {'chip': 'Winbond W83627DHG', 'hwm_base': '0xa00', 'writable': True,
                 'channels': [{'name': name} for name in
                              ('SYSFAN', 'CPUFAN', 'AUXFAN0', 'AUXFAN1', 'AUXFAN2')],
                 'tach': {}}
        options = dict(header.fanctl.settings(), accept_unmeasured=True)
        for name in ('AUXFAN0', 'AUXFAN2'):
            lines = header.fanctl.contract(options, entry, found, {}, {}, [name])
            permission = next(line for line in lines if line['name'] == 'permission')
            self.assertFalse(permission['ok'], name)
            self.assertIn(name, permission['detail'])
        for name in ('SYSFAN', 'CPUFAN', 'AUXFAN1'):
            lines = header.fanctl.contract(options, entry, found, {}, {}, [name])
            self.assertTrue(next(line for line in lines if line['name'] == 'permission')['ok'])

        for mode, duty, allowed in (('manual', 100, True), ('manual', 99, False),
                                    ('curve', 100, False)):
            lines = header.fanctl.contract(dict(options, mode=mode, manual_duty=duty),
                                           entry, found, {}, {},
                                           ['SYSFAN', 'CPUFAN', 'AUXFAN1'])
            self.assertEqual(next(line for line in lines if line['name'] == 'floor')['ok'],
                             allowed, (mode, duty))

    def test_owner_selected_floors_are_distinct_from_measurements(self):
        fanctl = header.fanctl
        entry = json.loads((SCRIPTS / 'fans.json').read_text())['models']['sophos-xg-330r1']
        channels = ('SYSFAN', 'CPUFAN', 'AUXFAN1')
        measured = {'channels': {name: {'owner_selected_floor': 30} for name in channels}}
        found = {'chip': 'Winbond W83627DHG', 'hwm_base': '0xa00', 'writable': True,
                 'channels': [{'name': name} for name in
                              ('SYSFAN', 'CPUFAN', 'AUXFAN0', 'AUXFAN1', 'AUXFAN2')],
                 'tach': {}}
        options = dict(fanctl.settings(), mode='manual', manual_duty=80)
        floor_line = next(line for line in fanctl.contract(options, entry, found, measured, {},
                                                            channels) if line['name'] == 'floor')
        self.assertTrue(floor_line['ok'])
        self.assertIn('owner-selected', floor_line['detail'])
        self.assertIn('not all floors were individually measured', floor_line['detail'])
        for name in channels:
            floor, source = fanctl.floor_for(name, entry, options, measured)
            self.assertEqual(floor, 30)
            self.assertIn('owner-selected', source)
        measured['channels']['CPUFAN'].update(floor=45, not_below=50, at=1)
        self.assertEqual(fanctl.floor_for('CPUFAN', entry, options, measured)[0], 50)
        measured['channels']['SYSFAN']['not_below'] = 35
        self.assertIsNone(fanctl.floor_for('SYSFAN', entry, options, measured)[0])
        measured['channels']['AUXFAN1']['owner_selected_floor'] = 0
        self.assertIsNone(fanctl.floor_for('AUXFAN1', entry, options, measured)[0])

    def test_manual_hold_refuses_disallowed_channels_before_any_write(self):
        fanctl = header.fanctl
        entry = json.loads((SCRIPTS / 'fans.json').read_text())['models']['sophos-xg-330r1']
        found = {'chip': 'Winbond W83627DHG', 'hwm_base': '0xa00', 'writable': True,
                 'channels': [{'name': name} for name in
                              ('SYSFAN', 'CPUFAN', 'AUXFAN0', 'AUXFAN1', 'AUXFAN2')]}
        hardware = mock.Mock()
        with mock.patch.object(fanctl, 'daemon_pid', return_value=None), \
             mock.patch.object(fanctl, 'settings', return_value={'accept_unmeasured': True}), \
             mock.patch.object(fanctl, 'load_table', return_value={}), \
             mock.patch.object(fanctl, 'match_model', return_value=('model', entry)), \
             mock.patch.object(fanctl, 'Hardware', return_value=hardware), \
             mock.patch.object(fanctl, 'observe', return_value=found):
            for name in ('AUXFAN0', 'AUXFAN2'):
                with self.assertRaises(fanctl.Refused):
                    fanctl.hold(name, 100, 5, True, False)
        self.assertEqual(hardware.method_calls, [])


class Device:
    helper = '/fake/helper'

    def __init__(self):
        self.entry = {'channel': 3, 'rpm': 0, 'mode': 0, 'duty_pct': 90,
                      'duty_raw': 230,
                      'output_type': 'dc', 'floor_pct': 30, 'saved_original': False}
        self.calls = []
        self.fail_release = False

    def status(self):
        return {'chip': {'name': 'Winbond W83627DHG', 'devid': '0xa025'},
                'w83627_state_v2': True,
                'channels': [dict(self.entry)]}

    def alias(self, number):
        return header.chip.NCTHWM_NAMES[number - 1]

    def channel_status(self, _number):
        return dict(self.entry)

    def set_output_mode(self, number, mode):
        self.calls.append(('mode', number, mode))
        self.entry.update(mode=0, duty_pct=100, output_type=mode, saved_original=True)

    def set_duty(self, number, duty):
        self.calls.append(('duty', number, duty))
        self.entry['duty_pct'] = duty

    def release(self, number):
        self.calls.append(('release', number))
        if self.fail_release:
            raise header.Refused('restore failed')
        return {'written': True, 'restored_from': 'saved-original'}


class Lock:
    def __init__(self):
        self.handle = mock.Mock()
        self.unlocked = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.unlocked = self.handle is not None


class Guard:
    def __init__(self):
        self.disarmed = False
        self.running = True

    def arm(self):
        pass

    def alive(self):
        return self.running

    def disarm(self):
        self.disarmed = True
        return False


class HeaderTest(unittest.TestCase):
    def setUp(self):
        self.device = Device()
        self.lock = Lock()
        self.guard = Guard()
        self.patchers = [
            mock.patch.object(header.fanctl, 'load_table', return_value={}),
            mock.patch.object(header.fanctl, 'match_model',
                              return_value=('sophos-xg-330r1', {})),
            mock.patch.object(header.fanctl, 'read_pid', return_value=None),
            mock.patch.object(header.os.path, 'lexists', return_value=False),
            mock.patch.object(header.response, 'daemon_running', return_value=None),
            mock.patch.object(header.response, 'OurLock', return_value=self.lock),
            mock.patch.object(header.response, 'Deadman', return_value=self.guard),
            mock.patch.object(header.chip, 'Chip', return_value=self.device),
            mock.patch.object(header, '_temperature', return_value=40.0),
            mock.patch.object(header, '_wait'),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_silent_channel_runs_and_restores(self):
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'ok')
        self.assertTrue(result['restored'])
        self.assertEqual(self.device.calls,
                         [('mode', 3, 'dc'), ('release', 3)])
        self.assertTrue(self.guard.disarmed)
        self.assertTrue(self.lock.unlocked)
        self.assertEqual([call.args[2:4] for call in header._wait.call_args_list],
                         [(100, 15)])

    def test_existing_state_is_not_touched(self):
        self.device.entry['saved_original'] = True
        with self.assertRaises(header.Refused):
            header.run('AUXFAN0')
        self.assertEqual(self.device.calls, [])

    def test_fifth_input_is_refused(self):
        self.device.entry['channel'] = 5
        with self.assertRaises(header.Refused):
            header.run('AUXFAN2')
        self.assertEqual(self.device.calls, [])

    def test_daemon_running_is_refused(self):
        header.response.daemon_running.return_value = 123
        with self.assertRaises(header.Refused):
            header.run('AUXFAN0')
        self.assertEqual(self.device.calls, [])

    def test_incompatible_helper_is_refused(self):
        original = self.device.status
        self.device.status = lambda: dict(original(), w83627_state_v2=False)
        with self.assertRaises(header.Refused):
            header.run('AUXFAN0')
        self.assertEqual(self.device.calls, [])

    def test_manual_baseline_below_floor_is_refused(self):
        self.device.entry['duty_raw'] = 75
        with self.assertRaises(header.Refused):
            header.run('AUXFAN0')
        self.assertEqual(self.device.calls, [])

    def test_six_bit_dc_floor_accepts_first_safe_step(self):
        self.device.entry['duty_raw'] = 76
        self.assertEqual(header.run('AUXFAN0')['status'], 'ok')

    def test_temperature_failure_restores_without_lowering_duty(self):
        header._wait.side_effect = header.Refused('CPU temperature too high')
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['restored'])
        self.assertEqual(self.device.calls, [('mode', 3, 'dc'), ('release', 3)])
        self.assertTrue(self.guard.disarmed)

    def test_deadman_death_stops_before_lowering_duty(self):
        header._wait.side_effect = lambda *_args: setattr(self.guard, 'running', False)
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['restored'])
        self.assertEqual(self.device.calls, [('mode', 3, 'dc'), ('release', 3)])

    def test_failed_output_readback_restores(self):
        self.device.channel_status = lambda _number: dict(self.device.entry, duty_pct=35)
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['restored'])
        self.assertEqual(self.device.calls, [('mode', 3, 'dc'), ('release', 3)])

    def test_partial_mode_write_is_restored(self):
        original = self.device.set_output_mode

        def partial(number, mode):
            original(number, mode)
            raise header.chip.ReadbackFailed(8, 'readback failed', 'mode')

        self.device.set_output_mode = partial
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'failed')
        self.assertTrue(result['restored'])
        self.assertEqual(self.device.calls, [('mode', 3, 'dc'), ('release', 3)])

    def test_restore_failure_leaves_watchdog_and_lock_armed(self):
        self.device.fail_release = True
        result = header.run('AUXFAN0')
        self.assertEqual(result['status'], 'failed')
        self.assertFalse(result['restored'])
        self.assertFalse(self.guard.disarmed)
        self.assertFalse(self.lock.unlocked)

    def test_unexpected_error_does_not_hide_restore_failure(self):
        header._wait.side_effect = RuntimeError('sensor error')
        self.device.fail_release = True
        with mock.patch.object(header.traceback, 'print_exc'):
            result = header.run('AUXFAN0')
        self.assertIn('sensor error', result['detail'])
        self.assertIn('Restoration failed', result['detail'])
        self.assertFalse(self.guard.disarmed)

    def test_deadman_must_be_alive_before_write(self):
        self.guard.running = False
        with self.assertRaises(header.Refused):
            header.run('AUXFAN0')
        self.assertEqual(self.device.calls, [])
        self.assertTrue(self.guard.disarmed)


class TemperatureTest(unittest.TestCase):
    def test_missing_and_hot_cpu_are_refused(self):
        with mock.patch.object(header.sensors, 'read', return_value={}), \
                mock.patch.object(header.sensors, 'decide') as decide:
            for result in ((None, [], ['cpu']), (60.0, ['cpu'], [])):
                decide.return_value = result
                with self.assertRaises(header.Refused):
                    header._temperature()
            decide.return_value = (59.9, ['cpu'], [])
            self.assertEqual(header._temperature(), 59.9)


class DeadmanTest(unittest.TestCase):
    def test_deadman_must_signal_ready(self):
        with tempfile.TemporaryDirectory(prefix='fanctl-header-test-') as scratch:
            with mock.patch.object(header.response, 'RUN_DIR', scratch), \
                    mock.patch.object(header.response.Deadman, '_be_the_deadman',
                                      side_effect=lambda _fd: os._exit(1)):
                guard = header.response.Deadman('/fake/helper', 3, 5)
                with self.assertRaises(OSError):
                    guard.arm()

    def test_deadman_exit_is_detected_before_a_write(self):
        def exit_after_ready(fd):
            os.write(fd, b'1')
            os.close(fd)
            os._exit(0)

        with tempfile.TemporaryDirectory(prefix='fanctl-header-test-') as scratch:
            with mock.patch.object(header.response, 'RUN_DIR', scratch), \
                    mock.patch.object(header.response.Deadman, '_be_the_deadman',
                                      side_effect=exit_after_ready):
                guard = header.response.Deadman('/fake/helper', 3, 5)
                guard.arm()
                deadline = time.monotonic() + 5
                while guard.alive() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertFalse(guard.alive())
                self.assertTrue(guard.disarm())

    def test_deadman_restores_after_parent_is_killed(self):
        with tempfile.TemporaryDirectory(prefix='fanctl-header-test-') as scratch:
            path = pathlib.Path(scratch)
            helper = path / 'helper'
            marker = path / 'released'
            lock = path / 'chip.lock'
            helper.write_text('#!%s\nimport pathlib, sys\n'
                              'pathlib.Path(%r).write_text(" ".join(sys.argv[1:]))\n'
                              % (sys.executable, str(marker)))
            helper.chmod(0o700)
            program = (
                'import sys,time\n'
                'sys.path.insert(0,sys.argv[1])\n'
                'import response\n'
                'response.RUN_DIR=sys.argv[2]\n'
                'response.DEADMAN_LOG=sys.argv[2]+"/deadman.json"\n'
                'with response.OurLock(sys.argv[2]+"/chip.lock"):\n'
                ' g=response.Deadman(sys.argv[3],3,1.5); g.arm()\n'
                ' print("ready",flush=True); time.sleep(30)\n'
            )
            parent = subprocess.Popen([sys.executable, '-c', program, str(SCRIPTS),
                                       scratch, str(helper)], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True)
            try:
                self.assertEqual(parent.stdout.readline().strip(), 'ready')
                os.kill(parent.pid, signal.SIGKILL)
                parent.wait(timeout=5)
                with lock.open('a+') as handle:
                    with self.assertRaises(BlockingIOError):
                        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    deadline = time.monotonic() + 8
                    while time.monotonic() < deadline:
                        try:
                            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                            break
                        except BlockingIOError:
                            time.sleep(0.05)
                    else:
                        self.fail('deadman did not release the lock')
                self.assertEqual(marker.read_text(), 'release 3')
            finally:
                if parent.poll() is None:
                    os.kill(parent.pid, signal.SIGKILL)
                    parent.wait(timeout=5)
                parent.stdout.close()
                parent.stderr.close()


if __name__ == '__main__':
    unittest.main()
