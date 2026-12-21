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
                self.assertAlmostEqual(self.node.pressure_corrected_kpa, expected)
                self.assertAlmostEqual(self.node.pressure_corrected_mpa, expected / 1000)

    def test_invalid_voltage_and_adc_saturation_are_not_reported(self):
        for voltage in (0.8, 5.1):
            with self.subTest(voltage=voltage):
                self.sample(voltage)
                self.assertFalse(self.node.pressure_available)
                self.assertTrue(math.isnan(self.node.pressure_corrected_kpa))
                self.assertTrue(math.isnan(self.node.pressure_kpa))
        self.node.ads.read_single_ended.return_value = main.ADS_SATURATION_COUNT
        self.node.read_pressure()
        self.assertFalse(self.node.pressure_available)

    def test_real_adc_quantization_at_endpoints(self):
        adc = main.ADS1115Driver(None)
        self.node.ads.compute_volts.side_effect = adc.compute_volts
        for voltage, expected in ((1.0, -100.0), (3.0, 0.0), (5.0, 100.0)):
            counts = round((voltage / main.PRESSURE_MODULE_FACTOR) * 32768 / adc.FS_VOLTAGE)
            self.node.ads.read_single_ended.return_value = counts
            self.node.read_pressure()
            self.assertTrue(self.node.pressure_available)
            self.assertAlmostEqual(self.node.pressure_corrected_kpa, expected, delta=0.01)


if __name__ == '__main__':
    unittest.main()
