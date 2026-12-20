import pathlib
import sys
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
import main


class OxygenDriverTests(unittest.TestCase):
    def test_default_key_uses_module_data(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[0, 0], [1, 112, 0]]
        with patch.object(main.time, "sleep") as sleep:
            result = main.DFRobotEOxygenDriver(bus, 0x70).read_concentration()
        self.assertAlmostEqual(result, 2.1248333333)
        self.assertEqual(bus.read_i2c_block_data.call_args_list,
                         [call(0x70, 0x0A, 2), call(0x70, 0x03, 3)])
        sleep.assert_called_once_with(0.1)

    def test_stored_key_and_changing_readings(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[0xFA, 0x00], [10, 0, 0],
                                               [0xFA, 0x00], [12, 0, 0]]
        driver = main.DFRobotEOxygenDriver(bus, 0x70)
        with patch.object(main.time, "sleep"):
            self.assertAlmostEqual(driver.read_concentration(), 2.5)
            self.assertAlmostEqual(driver.read_concentration(), 3.0)

    def test_stored_key_is_little_endian(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = [[0x34, 0x12], [1, 0, 0]]
        with patch.object(main.time, "sleep"):
            self.assertAlmostEqual(main.DFRobotEOxygenDriver(bus, 0x70).read_concentration(), 4.66)

    def test_i2c_error_does_not_return_a_value(self):
        bus = Mock()
        bus.read_i2c_block_data.side_effect = OSError("I2C error")
        with self.assertRaises(OSError):
            main.DFRobotEOxygenDriver(bus, 0x70).read_concentration()


if __name__ == "__main__":
    unittest.main()
