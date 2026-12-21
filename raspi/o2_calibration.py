"""One-shot DFRobot EOxygenSensor fresh-air calibration."""

import time

from co2_calibration import queue_local_request, consume_local_request


REQUEST_PATH = "/tmp/respiro-o2-calibration-request.json"
CALIBRATION_STATE_REGISTER = 0x13
CALIBRATION_COMMAND_REGISTER = 0x18
FRESH_AIR_FLAG = 0x01


def queue_oxygen_request(instance):
    return queue_local_request(instance, REQUEST_PATH)


def consume_oxygen_request():
    return consume_local_request(REQUEST_PATH)


class OxygenFreshAirCalibration:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.state = "idle"
        self.sent_at = None
        self.was_set = False

    def start(self, bus, address):
        if self.state == "pending":
            raise RuntimeError("Kalibrasi O₂ sebelumnya masih menunggu")
        self.state = "idle"
        # A pre-existing flag cannot prove this particular calibration succeeded.
        before = bus.read_i2c_block_data(address, CALIBRATION_STATE_REGISTER, 3)
        self.was_set = bool(before[0] & FRESH_AIR_FLAG)
        self.state = "uncertain"
        self.sent_at = self.clock()
        # A failed I²C write can still have reached the sensor: never auto-retry.
        bus.write_i2c_block_data(address, CALIBRATION_COMMAND_REGISTER, [FRESH_AIR_FLAG])
        self.state = "pending"

    def update(self, bus, address):
        if self.state != "pending" or self.clock() - self.sent_at < 2.0:
            return self.state
        try:
            after = bus.read_i2c_block_data(address, CALIBRATION_STATE_REGISTER, 3)
            self.state = "acknowledged" if not self.was_set and after[0] & FRESH_AIR_FLAG else "uncertain"
        except (OSError, ValueError, IndexError):
            self.state = "uncertain"
        return self.state
