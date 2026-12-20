import pathlib
import sys
import unittest
from unittest.mock import Mock, call

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
import main


class OxygenDriverTests(unittest.TestCase):
    def test_oxygen_register_and_conversion(self):
        bus = Mock()
        bus.read_i2c_block_data.return_value = [20, 9, 0]
        value = main.DFRobotEOxygenDriver(bus, 0x70).read_concentration()
        self.assertAlmostEqual(value, 20.9)
        bus.read_i2c_block_data.assert_called_once_with(0x70, 0x10, 3)

    def test_changing_data_changes_reading(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[20, 9, 0], [17, 7, 4]]
        driver = main.DFRobotEOxygenDriver(bus, 0x70)
        self.assertAlmostEqual(driver.read_concentration(), 20.9)
        self.assertAlmostEqual(driver.read_concentration(), 17.74)
        self.assertEqual(bus.read_i2c_block_data.call_args_list,
                         [call(0x70, 0x10, 3), call(0x70, 0x10, 3)])

    def test_zero_and_i2c_error(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[0, 0, 0], OSError("I2C error")]
        driver = main.DFRobotEOxygenDriver(bus, 0x70)
        self.assertEqual(driver.read_concentration(), 0.0)
        with self.assertRaises(OSError):
            driver.read_concentration()


if __name__ == "__main__":
    unittest.main()
