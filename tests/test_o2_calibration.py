import pathlib
import math
import queue
import sys
import time
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
from o2_calibration import OxygenFreshAirCalibration
import main


class OxygenCalibrationTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.cal = OxygenFreshAirCalibration(clock=lambda: self.now)
        self.bus = Mock()

    def test_waits_for_new_flag_without_blocking_or_repeating(self):
        self.bus.read_i2c_block_data.side_effect = [[0, 0, 0], [1, 0, 0]]
        self.cal.start(self.bus, 0x70)
        self.bus.write_i2c_block_data.assert_called_once_with(0x70, 0x18, [1])
        self.now += 1
        self.assertEqual(self.cal.update(self.bus, 0x70), "pending")
        self.now += 1
        self.assertEqual(self.cal.update(self.bus, 0x70), "acknowledged")
        self.assertEqual(self.bus.read_i2c_block_data.call_args_list,
                         [call(0x70, 0x13, 3), call(0x70, 0x13, 3)])
        self.assertEqual(self.cal.update(self.bus, 0x70), "acknowledged")
        self.bus.write_i2c_block_data.assert_called_once()

    def test_existing_flag_or_missing_flag_is_not_proof_of_new_calibration(self):
        for before, after in ((1, 1), (0, 0)):
            with self.subTest(before=before, after=after):
                bus = Mock()
                bus.read_i2c_block_data.side_effect = [[before, 0, 0], [after, 0, 0]]
                cal = OxygenFreshAirCalibration(clock=lambda: self.now)
                cal.start(bus, 0x70)
                self.now += 2
                self.assertEqual(cal.update(bus, 0x70), "uncertain")

    def test_io_errors_do_not_cause_automatic_write_retries(self):
        self.bus.read_i2c_block_data.side_effect = OSError("read failed")
        with self.assertRaises(OSError):
            self.cal.start(self.bus, 0x70)
        self.assertEqual(self.cal.state, "idle")
        self.bus.write_i2c_block_data.assert_not_called()
        self.bus.read_i2c_block_data.side_effect = [[0, 0, 0]]
        self.bus.write_i2c_block_data.side_effect = OSError("write failed")
        with self.assertRaises(OSError):
            self.cal.start(self.bus, 0x70)
        self.assertEqual(self.cal.state, "uncertain")
        self.bus.write_i2c_block_data.assert_called_once()

    def test_dashboard_claim_never_sends_co2_command(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.o2_calibration = self.cal
        node.co2_calibration = Mock(state="idle")
        node.session_state_known = True
        node.remote_session_active = False
        node.oxygen_available = True
        node.oxygen_raw_pct = 20.9
        node.bus = self.bus
        node.bus.read_i2c_block_data.side_effect = [[0, 0, 0], [1, 0, 0]]
        node.remote_calibration_inflight = True
        node.remote_calibration_next_poll = time.monotonic() + 60
        node.remote_calibration_results = queue.Queue()
        node.remote_calibration_results.put(("o2", {"calibration": {"id": "o2-id", "status": "dispatched"}}, time.monotonic()))
        node.send_remote_calibration_result = Mock()
        node.co2_serial = Mock()
        node.poll_remote_calibration()
        node.co2_serial.write.assert_not_called()
        node.bus.write_i2c_block_data.assert_called_once_with(main.OXYGEN_I2C_ADDRESS, 0x18, [1])
        node.send_remote_calibration_result.assert_not_called()
        self.now += 2
        state = self.cal.update(node.bus, main.OXYGEN_I2C_ADDRESS)
        node.finish_o2_calibration(state)
        node.send_remote_calibration_result.assert_called_once_with("o2-id", "acknowledged", "o2")

    def test_o2_calibration_rejected_if_co2_calibration_pending(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.o2_calibration = self.cal
        node.co2_calibration = Mock(state="pending")
        self.assertFalse(node.begin_o2_calibration("x", "gui")[0])
        self.bus.write_i2c_block_data.assert_not_called()

    def test_old_software_offset_is_disabled(self):
        self.assertEqual(main.O2_CALIBRATION_INTERCEPT, 0.0)
        self.assertAlmostEqual(main.O2_CALIBRATION_SLOPE * 20.9 + main.O2_CALIBRATION_INTERCEPT, 20.9)

    def test_pending_calibration_hides_oxygen_reading_but_sht_still_updates(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.o2_calibration = Mock(state="pending")
        node.oxygen = Mock()
        node.sht31 = Mock()
        node.sht31.read.return_value = (25.0, 50.0)
        node.read_i2c_sensors()
        node.oxygen.read_concentration.assert_not_called()
        self.assertTrue(math.isnan(node.oxygen_corrected_pct))
        self.assertEqual(node.temp_corrected_c, 25.0)

    def test_local_o2_request_uses_only_i2c_and_reports_result(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.o2_calibration = self.cal
        node.co2_calibration = Mock(state="idle")
        node.session_state_known = True
        node.remote_session_active = False
        node.oxygen_available = True
        node.oxygen_raw_pct = 20.9
        node.bus = self.bus
        node.bus.read_i2c_block_data.side_effect = [[0, 0, 0], [1, 0, 0]]
        node.co2_serial = Mock()
        node.service_instance = "current"
        node.local_o2_calibration_next_poll = 0
        with patch.object(main, "consume_oxygen_request", return_value=("request", True, "current")):
            node.service_local_o2_calibration()
        self.assertEqual(node.local_o2_calibration_status["state"], "pending")
        self.assertTrue(math.isnan(node.oxygen_raw_pct))
        node.co2_serial.write.assert_not_called()
        self.now += 2
        node.finish_o2_calibration(self.cal.update(node.bus, main.OXYGEN_I2C_ADDRESS))
        self.assertEqual(node.local_o2_calibration_status["state"], "acknowledged")

    def test_request_from_old_instance_is_rejected(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.service_instance = "current"
        node.local_o2_calibration_next_poll = 0
        node.begin_o2_calibration = Mock()
        with patch.object(main, "consume_oxygen_request", return_value=("request", True, "old")):
            node.service_local_o2_calibration()
        node.begin_o2_calibration.assert_not_called()
        self.assertEqual(node.local_o2_calibration_status["state"], "rejected")


if __name__ == "__main__":
    unittest.main()
