import math
import pathlib
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'raspi'))
import main


class PressureSensorTests(unittest.TestCase):
    def setUp(self):
        self.node = main.RespirometerNode.__new__(main.RespirometerNode)
        self.node.ads = Mock()
        self.node.ads.read_single_ended.return_value = 1000

    def sample(self, sensor_voltage):
        self.node.ads.compute_volts.return_value = sensor_voltage / main.PRESSURE_MODULE_FACTOR
        self.node.read_pressure()

    def test_dp101a_linear_points(self):
        for volts, expected in ((1.0, -100.0), (2.0, -50.0), (3.0, 0.0), (3.01, 0.5), (4.0, 50.0), (5.0, 100.0)):
            with self.subTest(volts=volts):
                self.sample(volts)
                self.assertTrue(self.node.pressure_available)
                self.assertAlmostEqual(self.node.pressure_raw_kpa, expected)
                calibrated = 1.0472 * expected + 5.9836
                self.assertAlmostEqual(self.node.pressure_corrected_kpa, calibrated)
                self.assertAlmostEqual(self.node.pressure_corrected_mpa, calibrated / 1000)

    def test_extrapolates_without_clamping_or_voltage_filter(self):
        for voltage, expected in ((0.0, -150.0), (0.8, -110.0), (5.1, 105.0)):
            with self.subTest(voltage=voltage):
                self.sample(voltage)
                self.assertTrue(self.node.pressure_available)
                self.assertAlmostEqual(self.node.pressure_raw_kpa, expected)
                self.assertAlmostEqual(self.node.pressure_corrected_kpa, 1.0472 * expected + 5.9836)

    def test_nonfinite_input_is_not_reported(self):
        self.node.ads.compute_volts.return_value = float('nan')
        self.node.read_pressure()
        self.assertFalse(self.node.pressure_available)
        self.assertTrue(math.isnan(self.node.pressure_corrected_kpa))

    def test_real_adc_quantization_at_endpoints(self):
        adc = main.ADS1115Driver(None)
        self.node.ads.compute_volts.side_effect = adc.compute_volts
        for voltage, expected in ((1.0, -100.0), (3.0, 0.0), (5.0, 100.0)):
            counts = round((voltage / main.PRESSURE_MODULE_FACTOR) * 32768 / adc.FS_VOLTAGE)
            self.node.ads.read_single_ended.return_value = counts
            self.node.read_pressure()
            self.assertTrue(self.node.pressure_available)
            self.assertAlmostEqual(self.node.pressure_raw_kpa, expected, delta=0.01)
            self.assertAlmostEqual(self.node.pressure_corrected_kpa, 1.0472 * expected + 5.9836, delta=0.01)


if __name__ == '__main__':
    unittest.main()
