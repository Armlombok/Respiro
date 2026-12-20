import pathlib
import queue
import sys
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "raspi"))
import gui


class GraphDataTests(unittest.TestCase):
    def setUp(self):
        self.app = gui.RespiroGUI.__new__(gui.RespiroGUI)
        self.app.graph_results = queue.Queue()

    def test_partial_sensor_rows_do_not_discard_other_data(self):
        response = Mock()
        response.json.return_value = {
            "ok": True,
            "rows": [
                [1700000000000, 450, None, None, None, None],
                [1700000015000, 0],
                [None, 700, 20, 25, 50, 0],
                [1700000030000, "", 20.9, "invalid"],
            ],
        }
        with patch.object(gui.requests, "get", return_value=response):
            self.app.fetch_graph(1, 1699990000000, None)
        generation, rows, truncated, error = self.app.graph_results.get_nowait()
        self.assertEqual(generation, 1)
        self.assertFalse(truncated)
        self.assertIsNone(error)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0][1]["CO₂"], 450)
        self.assertIsNone(rows[0][1]["O₂"])
        self.assertEqual(rows[1][1]["CO₂"], 0)
        self.assertIsNone(rows[1][1]["Tekanan"])
        self.assertEqual(rows[2][1]["O₂"], 20.9)
        self.assertIsNone(rows[2][1]["Suhu"])

    def test_single_co2_point_is_drawn_when_other_sensors_are_missing(self):
        self.app.graph_panel = Mock()
        self.app.graph_canvas = Mock()
        self.app.graph_canvas.winfo_width.return_value = 800
        self.app.graph_canvas.winfo_height.return_value = 300
        self.app.graph_sensor = Mock()
        self.app.graph_sensor.get.return_value = "CO₂"
        self.app.graph_hours = Mock()
        self.app.graph_hours.get.return_value = 1
        self.app.history = [(1700000000, {name: 400 if name == "CO₂" else None
                                         for name in gui.SENSORS})]
        with patch.object(gui.time, "time", return_value=1700000010):
            self.app.draw_graph()
        self.app.graph_canvas.create_oval.assert_called_once()


if __name__ == "__main__":
    unittest.main()
