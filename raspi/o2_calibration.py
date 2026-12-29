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


def queue_oxygen_request(instance, stage="air"):
    return queue_local_request(instance, REQUEST_PATH, stage=stage)


def consume_oxygen_request():
    return consume_local_request(REQUEST_PATH, include_stage=True)


class OxygenFreshAirCalibration:
    def __init__(self, path=CALIBRATION_PATH):
        self.path = Path(path)
        self.state = "idle"
        self.factor = 1.0
        self.intercept = 0.0
        self.air_raw = None
        self.valid = True
        try:
            with self.path.open(encoding="utf-8") as f:
                data = json.load(f)
            factor = float(data["factor"])
            version = data.get("version")
            intercept = float(data.get("intercept", 0.0))
            air_raw = float(data["raw_pct"])
            if (version not in (1, 2) or not math.isfinite(factor) or not 0.5 <= factor <= 2.0
                    or not math.isfinite(intercept) or not -100 <= intercept <= 100
                    or not math.isfinite(air_raw) or not 10.45 <= air_raw <= 41.8):
                raise ValueError("Faktor kalibrasi tidak valid")
            self.factor = factor
            self.intercept = intercept
            self.air_raw = air_raw
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
            self.valid = False
            print(f"[O2 CAL] File kalibrasi tidak dapat dibaca: {error}", flush=True)

    def start(self, reading, stage="air"):
        if self.state == "pending":
            raise RuntimeError("Kalibrasi O₂ sebelumnya masih menunggu")
        if not math.isfinite(reading):
            raise ValueError("Pembacaan O₂ tidak valid")
        if stage == "air":
            if not 10.45 <= reading <= 41.8:
                raise ValueError("Pembacaan O₂ tidak sesuai untuk udara segar")
            air_raw = reading
            factor = REFERENCE_PERCENT / reading
            intercept = 0.0
            data = {"version": 1, "factor": factor, "reference_pct": REFERENCE_PERCENT,
                    "raw_pct": air_raw}
        elif stage == "pure":
            if not self.valid or self.air_raw is None:
                raise ValueError("Kalibrasi udara segar diperlukan terlebih dahulu")
            if not 80.0 <= reading <= 100.0 or reading - self.air_raw < 30.0:
                raise ValueError("Pembacaan O₂ murni tidak valid atau terlalu dekat dengan titik udara")
            air_raw = self.air_raw
            factor = (100.0 - REFERENCE_PERCENT) / (reading - air_raw)
            intercept = REFERENCE_PERCENT - factor * air_raw
            if not 0.5 <= factor <= 2.0:
                raise ValueError("Faktor dua titik tidak valid")
            data = {"version": 2, "factor": factor, "intercept": intercept,
                    "reference_pct": REFERENCE_PERCENT, "raw_pct": air_raw,
                    "pure_raw_pct": reading, "pure_reference_pct": 100.0}
        else:
            raise ValueError("Tahap kalibrasi tidak dikenal")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_name = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                             prefix=".o2-cal-", delete=False) as f:
                tmp_name = f.name
                json.dump(data, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_name, self.path)
        finally:
            if tmp_name and os.path.exists(tmp_name):
                os.unlink(tmp_name)
        self.factor = factor
        self.intercept = intercept
        self.air_raw = air_raw
        self.valid = True
        self.state = "pending"

    def update(self):
        if self.state == "pending":
            self.state = "acknowledged"
        return self.state

    def correct(self, reading):
        return reading * self.factor + self.intercept if self.valid else math.nan
