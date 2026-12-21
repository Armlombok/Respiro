"""Persistent software calibration for the DFRobot oxygen sensor."""

import json
import math
import os
import tempfile
from pathlib import Path

from co2_calibration import queue_local_request, consume_local_request

REQUEST_PATH = "/tmp/respiro-o2-calibration-request.json"
CALIBRATION_PATH = Path.home() / ".local/share/respiro/o2_calibration.json"
REFERENCE_PERCENT = 20.9


def queue_oxygen_request(instance):
    return queue_local_request(instance, REQUEST_PATH)


def consume_oxygen_request():
    return consume_local_request(REQUEST_PATH)


class OxygenFreshAirCalibration:
    def __init__(self, path=CALIBRATION_PATH):
        self.path = Path(path)
        self.state = "idle"
        self.factor = 1.0
        self.valid = True
        try:
            with self.path.open(encoding="utf-8") as f:
                data = json.load(f)
            factor = float(data["factor"])
            if data.get("version") != 1 or not math.isfinite(factor) or not 0.5 <= factor <= 2.0:
                raise ValueError("Faktor kalibrasi tidak valid")
            self.factor = factor
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
            self.valid = False
            print(f"[O2 CAL] File kalibrasi tidak dapat dibaca: {error}", flush=True)

    def start(self, reading):
        if self.state == "pending":
            raise RuntimeError("Kalibrasi O₂ sebelumnya masih menunggu")
        if not math.isfinite(reading) or not 10.45 <= reading <= 41.8:
            raise ValueError("Pembacaan O₂ tidak sesuai untuk kalibrasi udara segar")
        factor = REFERENCE_PERCENT / reading
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".o2-cal-", delete=False) as f:
                tmp_name = f.name
                json.dump({"version": 1, "factor": factor, "reference_pct": REFERENCE_PERCENT,
                           "raw_pct": reading}, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if tmp_name and os.path.exists(tmp_name):
                os.unlink(tmp_name)
        self.factor = factor
        self.valid = True
        self.state = "pending"

    def update(self):
        if self.state == "pending":
            self.state = "acknowledged"
        return self.state

    def correct(self, reading):
        return reading * self.factor if self.valid else math.nan
