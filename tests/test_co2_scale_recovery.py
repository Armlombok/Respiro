import pathlib
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
import main


class ScaleRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.node = main.RespirometerNode.__new__(main.RespirometerNode)
        self.node.co2_calibration = Mock(state="idle")
        self.node.co2_calibration.accept_line.return_value = False
        self.node.co2_serial = Mock()
        self.node.co2_serial.write.return_value = 3
        self.node.co2_has_reading = True
        self.node.co2_last_update = 99.0
        self.node.co2_recovery_in_progress = False
        self.node.co2_recovery_attempted = True
        self.node.co2_scale_valid = False
        self.node.co2_scale_request_last = None
        self.node.co2_filtered_raw = 6

    def tick(self, timestamp):
        self.node.co2_last_update = timestamp
        with patch.object(main.time, "monotonic", return_value=timestamp):
            self.node.service_co2_recovery()

    def test_retry_until_scale_response_without_assuming_scale(self):
        self.tick(100.0)
        self.tick(105.0)
        self.assertEqual(self.node.co2_serial.write.call_args_list, [call(b".\r\n")])
        self.assertFalse(self.node.co2_scale_valid)
        self.tick(110.0)
        self.assertEqual(self.node.co2_serial.write.call_args_list, [call(b".\r\n"), call(b".\r\n")])
        self.node.process_co2_line(". 00100")
        self.assertTrue(self.node.co2_scale_valid)
        self.assertEqual(self.node.co2_raw_ppm, 600.0)
        self.tick(120.0)
        self.assertEqual(self.node.co2_serial.write.call_count, 2)

    def test_incorrect_scale_remains_invalid_and_is_retried(self):
        self.node.process_co2_line(". 00010")
        self.assertFalse(self.node.co2_scale_valid)
        self.tick(100.0)
        self.assertEqual(self.node.co2_serial.write.call_args_list, [call(b".\r\n")])

    def test_failed_write_does_not_crash_or_flood(self):
        self.node.co2_serial.write.side_effect = OSError("UART error")
        self.tick(100.0)
        self.tick(105.0)
        self.assertEqual(self.node.co2_serial.write.call_count, 1)
        self.tick(110.0)
        self.assertEqual(self.node.co2_serial.write.call_count, 2)

    def test_pending_calibration_does_not_send_scale_request(self):
        self.node.co2_calibration.state = "pending"
        self.tick(100.0)
        self.node.co2_serial.write.assert_not_called()

    def test_initial_recovery_scale_request_sets_retry_timer(self):
        self.node.co2_recovery_in_progress = True
        self.node.co2_recovery_step = 1
        self.node.co2_recovery_cmd_at = 99.0
        self.tick(100.0)
        self.assertEqual(self.node.co2_scale_request_last, 100.0)
        self.node.co2_recovery_in_progress = False
        self.tick(105.0)
        self.node.co2_serial.write.assert_called_once_with(b".\r\n")


if __name__ == "__main__":
    unittest.main()
