import math
import pathlib
import queue
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'raspi'))
import main


class NetworkSensorTimingTests(unittest.TestCase):
    def node(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.session_poll_results = queue.Queue(maxsize=1)
        node.upload_results = queue.Queue(maxsize=1)
        node.session_poll_inflight = False
        node.upload_inflight = False
        node.session_sync_ok = True
        node.session_state_known = True
        node.remote_session_active = True
        node.remote_session_label = 'existing'
        node.session_elapsed_at_poll_s = 0
        node.session_state_received_at = time.monotonic()
        node.session_poll_http = Mock()
        node.upload_http = Mock()
        node.co2_has_reading = True
        node.co2_scale_valid = True
        node.co2_raw_ppm = 0.0
        node.co2_corrected_ppm = 0.0
        node.co2_last_update = time.monotonic()
        return node

    def wait_result(self, results):
        item = results.get(timeout=2)
        results.put_nowait(item)

    def test_slow_session_poll_does_not_block_sensor_and_only_one_is_inflight(self):
        node = self.node()
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def slow_get(*args, **kwargs):
            started.set()
            if not release.wait(2):
                raise RuntimeError('test timeout')
            return Mock(status_code=200, json=lambda: {'ok': True, 'active': {'label': 'test', 'start': 1000}, 'serverTime': 2000})
        node.session_poll_http.get.side_effect = slow_get
        self.assertTrue(node.poll_remote_session_state())
        self.assertTrue(started.wait(1))
        self.assertFalse(node.poll_remote_session_state())
        # Process an actual zero-valued UART frame while the request is stalled.
        frame = b' H 00000 T 01000 Z 00000\r\n'
        node.co2_serial = Mock(in_waiting=len(frame))
        node.co2_serial.read.return_value = frame
        node.co2_calibration = Mock()
        node.co2_calibration.accept_line.return_value = False
        node.co2_buffer = ''
        node.co2_uart_bytes = 0
        node.co2_has_prev_frame = False
        node.co2_measurement_count = 0
        node.co2_scale_factor = 100
        node.read_co2_uart()
        self.assertEqual(node.co2_measurement_count, 1)
        self.assertTrue(node.co2_is_fresh())
        self.assertEqual(node.fresh_co2_ppm(), 0.0)
        release.set()
        self.wait_result(node.session_poll_results)
        node.service_session_poll_results()
        self.assertFalse(node.session_poll_inflight)
        self.assertTrue(node.remote_session_active)
        self.assertEqual(node.remote_session_label, 'test')
        self.assertTrue(node.session_sync_ok)

    def test_slow_upload_reads_uart_first_and_does_not_overlap(self):
        node = self.node()
        started, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        captured = []
        node.read_co2_uart = Mock(side_effect=lambda: setattr(node, 'co2_last_update', time.monotonic()))
        node.make_payload = Mock(side_effect=lambda: {'co2': str(node.fresh_co2_ppm()), 'co2_valid': '1' if node.co2_is_fresh() else '0'})
        def slow_post(url, data, **kwargs):
            captured.append(dict(data))
            started.set()
            if not release.wait(2):
                raise RuntimeError('test timeout')
            return Mock(status_code=200, text='OK')
        node.upload_http.post.side_effect = slow_post
        node.co2_last_update = time.monotonic() - 5
        self.assertTrue(node.upload_to_sheets())
        self.assertTrue(started.wait(1))
        self.assertEqual(captured[0], {'co2': '0.0', 'co2_valid': '1'})
        self.assertFalse(node.upload_to_sheets())
        self.assertEqual(node.read_co2_uart.call_count, 1)
        release.set()
        self.wait_result(node.upload_results)
        node.service_upload_results()
        self.assertFalse(node.upload_inflight)
        self.assertEqual(node.upload_http.post.call_count, 1)

    def test_network_failure_keeps_last_session_and_marks_offline(self):
        node = self.node()
        node.session_poll_http.get.side_effect = OSError('network unavailable')
        self.assertTrue(node.poll_remote_session_state())
        self.wait_result(node.session_poll_results)
        node.service_session_poll_results()
        self.assertTrue(node.remote_session_active)
        self.assertEqual(node.remote_session_label, 'existing')
        self.assertFalse(node.session_sync_ok)

    def test_first_15_minutes_use_fast_session_window(self):
        node = self.node()
        node.session_elapsed_at_poll_s = 0
        with patch.object(main.time, 'monotonic', return_value=node.session_state_received_at + 899):
            self.assertTrue(node.is_fast_window())
            self.assertEqual(main.SESSION_UPLOAD_INTERVAL_S, 5.0)
        with patch.object(main.time, 'monotonic', return_value=node.session_state_received_at + 900):
            self.assertFalse(node.is_fast_window())
            self.assertEqual(main.NORMAL_UPLOAD_INTERVAL_S, 15.0)

    def test_zero_and_stale_are_reported_consistently(self):
        node = self.node()
        attrs = ('oxygen_corrected_pct', 'rh_corrected_pct', 'temp_corrected_c', 'pressure_corrected_kpa', 'pressure_corrected_mpa',
                 'oxygen_raw_pct', 'temp_raw_c', 'rh_raw_pct', 'pressure_sensor_v', 'pressure_adc_v')
        for attr in attrs:
            setattr(node, attr, math.nan)
        for attr in ('sample_counter', 'co2_filtered_raw', 'co2_scale_factor', 'co2_digital_filter', 'co2_pressure_comp',
                     'co2_frame_interval_ms', 'co2_frame_interval_min_ms', 'co2_frame_interval_max_ms', 'co2_uart_bytes', 'co2_recovery_count'):
            setattr(node, attr, 0)
        node.co2_raw_pct_vol = 0.0
        node.pressure_available = False
        with patch.object(main.time, 'monotonic', return_value=node.co2_last_update + 1.0):
            payload = node.make_payload()
        self.assertEqual((payload['co2'], payload['co2_valid']), ('0.00', '1'))
        with patch.object(main.time, 'monotonic', return_value=node.co2_last_update + 2.0):
            payload = node.make_payload()
        self.assertEqual((payload['co2'], payload['co2_valid']), ('', '0'))


if __name__ == '__main__':
    unittest.main()
