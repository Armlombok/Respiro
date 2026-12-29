import math
import pathlib
import queue
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
from o2_calibration import OxygenFreshAirCalibration
import o2_calibration
import main


class OxygenCalibrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = pathlib.Path(self.tmp.name) / "state" / "o2.json"
        self.cal = OxygenFreshAirCalibration(self.path)

    def node(self):
        node = main.RespirometerNode.__new__(main.RespirometerNode)
        node.o2_calibration = self.cal
        node.co2_calibration = Mock(state="idle")
        node.session_state_known = True
        node.remote_session_active = False
        node.oxygen_available = True
        node.oxygen_raw_pct = 22.31
        node.o2_calibration_request_id = ""
        node.bus = Mock()
        node.co2_serial = Mock()
        return node

    def test_factor_survives_restart_and_recalibration_uses_raw(self):
        self.cal.start(22.31)
        self.assertEqual(self.cal.update(), "acknowledged")
        self.assertAlmostEqual(self.cal.correct(22.31), 20.9)
        loaded = OxygenFreshAirCalibration(self.path)
        self.assertAlmostEqual(loaded.correct(22.31), 20.9)
        loaded.start(21.5)
        self.assertAlmostEqual(loaded.correct(21.5), 20.9)
        self.assertAlmostEqual(OxygenFreshAirCalibration(self.path).correct(21.5), 20.9)

    def test_invalid_data_does_not_replace_saved_calibration(self):
        self.cal.start(22.31)
        self.cal.update()
        before = self.path.read_text()
        for value in (0, float('nan'), float('inf'), 1, 80):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cal.start(value)
        self.assertEqual(self.path.read_text(), before)

    def test_optional_second_point_persists_and_air_resets_it(self):
        self.cal.start(22.45, "air")
        self.cal.update()
        self.cal.start(100.0, "pure")
        self.cal.update()
        self.assertAlmostEqual(self.cal.correct(22.45), 20.9)
        self.assertAlmostEqual(self.cal.correct(100.0), 100.0)
        reloaded = OxygenFreshAirCalibration(self.path)
        self.assertAlmostEqual(reloaded.correct(22.45), 20.9)
        self.assertAlmostEqual(reloaded.correct(100.0), 100.0)
        reloaded.start(22.0, "air")
        self.assertAlmostEqual(reloaded.intercept, 0.0)
        self.assertAlmostEqual(reloaded.correct(22.0), 20.9)

    def test_pure_requires_air_and_invalid_pure_preserves_calibration(self):
        with self.assertRaises(ValueError):
            self.cal.start(100.0, "pure")
        self.cal.start(22.45)
        self.cal.update()
        before = self.path.read_text()
        for value in (22.45, 79.9, 101, float('nan')):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cal.start(value, "pure")
        self.assertEqual(self.path.read_text(), before)

    def test_v1_calibration_is_compatible_and_can_add_pure_point(self):
        self.path.parent.mkdir()
        self.path.write_text('{"version": 1, "factor": 0.931, "raw_pct": 22.45}')
        cal = OxygenFreshAirCalibration(self.path)
        self.assertAlmostEqual(cal.correct(20), 18.62)
        cal.start(100.0, "pure")
        self.assertAlmostEqual(cal.correct(100.0), 100.0)

    def test_save_failure_preserves_prior_factor(self):
        self.cal.start(22.31)
        self.cal.update()
        old = self.cal.factor
        with patch('o2_calibration.os.replace', side_effect=OSError('disk error')):
            with self.assertRaises(OSError):
                self.cal.start(21.0)
        self.assertEqual(self.cal.factor, old)
        self.assertEqual(OxygenFreshAirCalibration(self.path).factor, old)

    def test_corrupt_file_does_not_display_uncorrected_as_calibrated(self):
        self.path.parent.mkdir()
        self.path.write_text('{broken')
        cal = OxygenFreshAirCalibration(self.path)
        self.assertFalse(cal.valid)
        self.assertTrue(math.isnan(cal.correct(22.31)))
        cal.start(22.31)
        self.assertTrue(cal.valid)

    def test_dashboard_request_writes_no_sensor_commands(self):
        node = self.node()
        node.remote_calibration_inflight = True
        node.remote_calibration_next_poll = time.monotonic() + 60
        node.remote_calibration_results = queue.Queue()
        node.remote_calibration_results.put(("o2", {"calibration": {"id": "o2-id", "stage": "air", "status": "dispatched"}}, time.monotonic()))
        node.send_remote_calibration_result = Mock()
        node.poll_remote_calibration()
        node.bus.write_i2c_block_data.assert_not_called()
        node.co2_serial.write.assert_not_called()
        node.finish_o2_calibration(self.cal.update())
        node.send_remote_calibration_result.assert_called_once_with("o2-id", "acknowledged", "o2")

    def test_dashboard_missing_stage_is_rejected_without_changing_calibration(self):
        node = self.node()
        node.remote_calibration_inflight = True
        node.remote_calibration_next_poll = time.monotonic() + 60
        node.remote_calibration_results = queue.Queue()
        node.remote_calibration_results.put(("o2", {"calibration": {"id": "old-id", "status": "dispatched"}}, time.monotonic()))
        node.send_remote_calibration_result = Mock()
        node.poll_remote_calibration()
        node.send_remote_calibration_result.assert_called_once_with("old-id", "rejected", "o2")
        self.assertFalse(self.path.exists())

    def test_gui_request_preserves_pure_stage(self):
        request_path = str(pathlib.Path(self.tmp.name) / "request.json")
        with patch.object(o2_calibration, "REQUEST_PATH", request_path):
            request_id = o2_calibration.queue_oxygen_request("instance", "pure")
            self.assertEqual(o2_calibration.consume_oxygen_request(), (request_id, True, "instance", "pure"))

    def test_dashboard_pure_stage_uses_saved_air_reference(self):
        self.cal.start(22.45)
        self.cal.update()
        node = self.node()
        node.oxygen_raw_pct = 100.0
        node.remote_calibration_inflight = True
        node.remote_calibration_next_poll = time.monotonic() + 60
        node.remote_calibration_results = queue.Queue()
        node.remote_calibration_results.put(("o2", {"calibration": {"id": "pure-id", "stage": "pure", "status": "dispatched"}}, time.monotonic()))
        node.send_remote_calibration_result = Mock()
        node.poll_remote_calibration()
        node.finish_o2_calibration(self.cal.update())
        node.send_remote_calibration_result.assert_called_once_with("pure-id", "acknowledged", "o2")
        self.assertAlmostEqual(self.cal.correct(22.45), 20.9)
        self.assertAlmostEqual(self.cal.correct(100), 100.0)

    def test_local_request_saves_and_reports(self):
        node = self.node()
        node.service_instance = "current"
        node.local_o2_calibration_next_poll = 0
        with patch.object(main, "consume_oxygen_request", return_value=("request", True, "current", "air")):
            node.service_local_o2_calibration()
        self.assertEqual(node.local_o2_calibration_status["state"], "pending")
        node.finish_o2_calibration(self.cal.update())
        self.assertEqual(node.local_o2_calibration_status["state"], "acknowledged")
        node.bus.write_i2c_block_data.assert_not_called()
        self.assertAlmostEqual(OxygenFreshAirCalibration(self.path).correct(22.31), 20.9)

    def test_active_session_and_other_calibration_rejected(self):
        node = self.node()
        node.remote_session_active = True
        self.assertFalse(node.begin_o2_calibration("x", "gui")[0])
        node.remote_session_active = False
        node.co2_calibration.state = "pending"
        self.assertFalse(node.begin_o2_calibration("x", "gui")[0])
        self.assertFalse(self.path.exists())

    def test_corrupt_factor_yields_missing_corrected_measurement(self):
        node = self.node()
        self.cal.valid = False
        node.oxygen = Mock()
        node.oxygen.read_concentration.return_value = 22.31
        node.sht31 = Mock()
        node.sht31.read.return_value = (25, 50)
        node.read_i2c_sensors()
        self.assertTrue(math.isnan(node.oxygen_corrected_pct))


if __name__ == '__main__':
    unittest.main()
