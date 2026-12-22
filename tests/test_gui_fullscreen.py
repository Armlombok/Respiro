import pathlib
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'raspi'))
from gui import RespiroGUI


class FullscreenTests(unittest.TestCase):
    def setUp(self):
        self.gui = RespiroGUI.__new__(RespiroGUI)
        self.gui.root = Mock()
        self.gui.minimized = False
        self.gui.startup_fullscreen_pending = True

    def test_startup_retries_fullscreen_then_stops(self):
        self.gui.ensure_startup_fullscreen()
        self.gui.ensure_startup_fullscreen(final=True)
        self.assertEqual(self.gui.root.attributes.call_count, 2)
        self.gui.root.attributes.assert_called_with('-fullscreen', True)
        self.assertFalse(self.gui.startup_fullscreen_pending)
        self.gui.ensure_startup_fullscreen()
        self.assertEqual(self.gui.root.attributes.call_count, 2)

    def test_escape_prevents_delayed_fullscreen(self):
        self.gui.exit_fullscreen()
        self.gui.ensure_startup_fullscreen()
        self.gui.root.attributes.assert_called_once_with('-fullscreen', False)

    def test_minimize_prevents_delayed_fullscreen_and_restore_still_works(self):
        self.gui.minimize()
        self.gui.ensure_startup_fullscreen()
        self.gui.root.attributes.assert_called_once_with('-fullscreen', False)
        self.gui.root.after.assert_called_once_with(100, self.gui.root.iconify)
        self.gui.restore_fullscreen(Mock(widget=self.gui.root))
        self.assertFalse(self.gui.minimized)
        self.gui.root.after_idle.call_args.args[0]()
        self.gui.root.attributes.assert_called_with('-fullscreen', True)


if __name__ == '__main__':
    unittest.main()
