"""One-shot fresh-air calibration command for the SprintIR-W UART."""

import json
import os
import stat
import tempfile
import time
import uuid


REQUEST_PATH = "/tmp/respiro-co2-calibration-request.json"


def queue_local_request(instance, path=REQUEST_PATH, stage=None):
    """Publish one request atomically; do not replace a pending request."""
    if not isinstance(instance, str) or not instance:
        raise ValueError("Service sensor belum siap")
    request = {"id": uuid.uuid4().hex, "created": time.time(), "instance": instance}
    if stage is not None:
        if stage not in ("air", "pure"):
            raise ValueError("Tahap kalibrasi tidak dikenal")
        request["stage"] = stage
    fd, temporary = tempfile.mkstemp(prefix=".respiro-cal-", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(request, output)
            output.flush()
            os.fsync(output.fileno())
        os.link(temporary, path)
    finally:
        os.unlink(temporary)
    return request["id"]


def consume_local_request(path=REQUEST_PATH, now=None, include_stage=False):
    """Consume a same-user request once, rejecting stale or malformed files."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 1024:
            raise ValueError("Berkas permintaan kalibrasi tidak valid")
        with os.fdopen(fd, "r", encoding="utf-8") as source:
            fd = None
            request = json.load(source)
        current = time.time() if now is None else now
        created = request.get("created")
        request_id = request.get("id")
        instance = request.get("instance")
        if (not isinstance(request_id, str) or len(request_id) != 32 or
                not isinstance(created, (int, float)) or not isinstance(instance, str) or not instance):
            raise ValueError("Isi permintaan kalibrasi tidak valid")
        result = (request_id, 0 <= current - created <= 30, instance)
        if include_stage:
            return result + (request.get("stage"),)
        return result
    finally:
        if fd is not None:
            os.close(fd)
        os.unlink(path)


class FreshAirCalibration:
    def __init__(self, timeout=15.0, clock=time.monotonic):
        self.timeout = timeout
        self.clock = clock
        self.state = "idle"
        self.sent_at = None
        self.response = None

    def start(self, port):
        if self.state == "pending":
            raise RuntimeError("Kalibrasi sebelumnya masih menunggu respons")
        if port is None or not port.is_open:
            raise RuntimeError("Port serial CO₂ tidak tersedia")
        # Never retry automatically: a write error may occur after transmission.
        self.state = "uncertain"
        self.response = None
        self.sent_at = self.clock()
        sent = port.write(b"G\r\n")
        if sent != 3:
            raise OSError("Pengiriman tidak lengkap; hasil kalibrasi tidak pasti")
        self.state = "pending"

    def accept_line(self, line):
        if self.state != "pending":
            return False
        parts = line.strip().split()
        if len(parts) != 2 or parts[0] != "G":
            return False
        try:
            number = int(parts[1])
        except ValueError:
            return False
        if not 0 <= number <= 65535:
            return False
        self.response = number
        self.state = "acknowledged"
        return True

    def update(self):
        if self.state == "pending" and self.clock() - self.sent_at >= self.timeout:
            # Missing acknowledgement does not mean the sensor ignored the command.
            self.state = "uncertain"
        return self.state
