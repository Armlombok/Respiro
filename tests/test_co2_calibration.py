import pathlib
import os
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
from co2_calibration import FreshAirCalibration, queue_local_request, consume_local_request
import main


class CalibrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.cal = FreshAirCalibration(clock=lambda: self.now)
        self.port = Mock(is_open=True)
        self.port.write.return_value = 3

    def test_once_and_matching_ack(self):
        self.cal.start(self.port)
        with self.assertRaises(RuntimeError):
            self.cal.start(self.port)
        self.port.write.assert_called_once_with(b"G\r\n")
        self.assertFalse(self.cal.accept_line("Z 00000"))
        self.assertTrue(self.cal.accept_line("G 33000"))
        self.assertEqual(self.cal.state, "acknowledged")

    def test_timeout_does_not_retry_or_claim_failure(self):
        self.cal.start(self.port)
        self.now += 16
        self.assertEqual(self.cal.update(), "uncertain")
        self.port.write.assert_called_once()

    def test_unavailable_or_partial_write(self):
        with self.assertRaises(RuntimeError):
            self.cal.start(None)
        self.port.write.return_value = 1
        with self.assertRaises(OSError):
            self.cal.start(self.port)
        self.assertEqual(self.cal.state, "uncertain")

    def test_dashboard_pin_file_must_be_private(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "pin"
            path.write_text("123456", encoding="utf-8")
            os.chmod(path, 0o600)
            with patch.object(main.os.path, "expanduser", return_value=str(path)):
                self.assertEqual(node.calibration_pin(), "123456")
                os.chmod(path, 0o644)
                self.assertIsNone(node.calibration_pin())

    def test_local_request_is_single_and_stale_request_is_not_executed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(pathlib.Path(directory) / "request")
            with patch("co2_calibration.time.time", return_value=100):
                request_id = queue_local_request("instance1", path)
                with self.assertRaises(FileExistsError):
                    queue_local_request("instance1", path)
            self.assertEqual(consume_local_request(path, now=105), (request_id, True, "instance1"))
            self.assertIsNone(consume_local_request(path, now=105))
            with patch("co2_calibration.time.time", return_value=100):
                expired_id = queue_local_request("instance1", path)
            self.assertEqual(consume_local_request(path, now=131), (expired_id, False, "instance1"))
            self.assertIsNone(consume_local_request(path, now=131))

    def test_node_serializes_request_and_requires_sensor_response(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.co2_calibration = self.cal
        node.co2_recovery_in_progress = False
        node.co2_scale_valid = True
        node.co2_is_fresh = Mock(return_value=True)
        node.session_state_known = True
        node.remote_session_active = False
        node.co2_serial = self.port
        node.calibration_request_id = ""
        node.calibration_source = ""
        node.calibration_message = ""
        node.local_calibration_status = {}
        node.service_instance = "instance1"
        accepted, _ = node.begin_calibration("req1", "gui")
        self.assertTrue(accepted)
        self.assertFalse(node.begin_calibration("req2", "gui")[0])
        node.process_co2_line("G 33000")
        self.assertEqual(node.co2_calibration.state, "acknowledged")
        self.assertIn("Sensor membalas G", node.calibration_message)

    def test_node_rejects_stale_data_or_active_session(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.co2_calibration = self.cal
        node.co2_recovery_in_progress = False
        node.co2_scale_valid = False
        self.assertFalse(node.begin_calibration("req1", "gui")[0])
        node.co2_scale_valid = True
        node.co2_is_fresh = Mock(return_value=True)
        node.session_state_known = True
        node.remote_session_active = True
        self.assertFalse(node.begin_calibration("req1", "gui")[0])
        self.port.write.assert_not_called()

    def test_dashboard_claim_sends_once_and_reports_only_after_ack(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.co2_calibration = self.cal
        node.co2_recovery_in_progress = False
        node.co2_scale_valid = True
        node.co2_is_fresh = Mock(return_value=True)
        node.session_state_known = True
        node.remote_session_active = False
        node.co2_serial = self.port
        node.calibration_request_id = ""
        node.calibration_source = ""
        node.calibration_message = ""
        node.remote_calibration_inflight = True
        node.remote_calibration_next_poll = time.monotonic() + 60
        node.remote_calibration_results = queue.Queue()
        node.remote_calibration_results.put(("co2", {"calibration": {"id": "abc", "status": "dispatched"}}, time.monotonic()))
        node.send_remote_calibration_result = Mock()
        node.poll_remote_calibration()
        self.port.write.assert_called_once_with(b"G\r\n")
        node.send_remote_calibration_result.assert_not_called()
        node.process_co2_line("G 33000")
        node.send_remote_calibration_result.assert_called_once_with("abc", "acknowledged")

    def test_gui_request_cannot_replace_pending_dashboard_request(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.co2_calibration = self.cal
        node.co2_recovery_in_progress = False
        node.co2_scale_valid = True
        node.co2_is_fresh = Mock(return_value=True)
        node.session_state_known = True
        node.remote_session_active = False
        node.co2_serial = self.port
        node.calibration_request_id = ""
        node.calibration_source = ""
        node.calibration_message = ""
        node.local_calibration_status = {}
        node.send_remote_calibration_result = Mock()
        node.service_instance = "instance1"
        self.assertTrue(node.begin_calibration("remote", "dashboard")[0])
        with patch.object(main, "consume_local_request", return_value=("local", True, "instance1")):
            node.service_local_calibration()
        self.assertEqual(node.local_calibration_status["state"], "rejected")
        self.assertEqual(node.calibration_request_id, "remote")
        node.process_co2_line("G 33000")
        node.send_remote_calibration_result.assert_called_once_with("remote", "acknowledged")
        self.port.write.assert_called_once()

    def test_gui_request_from_previous_service_instance_is_rejected(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.service_instance = "new-instance"
        node.local_calibration_status = {}
        node.begin_calibration = Mock()
        with patch.object(main, "consume_local_request", return_value=("request", True, "old-instance")):
            node.service_local_calibration()
        node.begin_calibration.assert_not_called()
        self.assertEqual(node.local_calibration_status["state"], "rejected")


if __name__ == "__main__":
    unittest.main()
