#!/usr/bin/env python3
"""
CAS Research Firmware V1.2 - Raspberry Pi Python Edition
Sensors:
  - CO2:      GSS SprintIR-W GC-0018 (0-100% CO2) via UART (/dev/serial0, 9600 8N1)
  - Pressure: Wisner WPT-83G (0.5-4.5V, -100 to +100 kPa) via ADS1115 (0x48, A0, divider 5:1)
  - O2:       DFRobot EOxygen Sensor I2C (address 0x73 / E_OXYGEN_ADDRESS_3)
  - Temp/RH:  SHT31 I2C (address 0x44)
Output:
  - Google Apps Script (POST data & GET ?action=sessions)
  - Local JSON (/tmp/respiro_latest.json) untuk GUI Tkinter 5 inch
"""

import json
import math
import os
import time
from datetime import datetime, timezone
import requests
import serial
import smbus2

# ==================== GOOGLE SHEETS CONFIGURATION ====================
GOOGLE_SCRIPT_URL = (
    "https://script.google.com/macros/s/"
    "AKfycbwWKTKMs-cY_IhsWdWRIninFB2lxziJbZUIuzR9NTB4F-pGXuTUNPjMVElwWI-8yUwt0w/exec"
)
LATEST_DATA_FILE = "/tmp/respiro_latest.json"

# ==================== HARDWARE CONFIGURATION ====================
I2C_BUS_NUM = 1
OXYGEN_I2C_ADDRESS = 0x70   # Alamat I²C modul O₂
SHT31_I2C_ADDRESS = 0x44
ADS1115_I2C_ADDRESS = 0x48
ADS1115_PRESSURE_CHANNEL = 0  # A0

CO2_SERIAL_PORT = "/dev/serial0"
CO2_BAUD = 9600

# ==================== SENSOR CONFIGURATION ====================
EXPECTED_CO2_SCALE_FACTOR = 100   # GC-0018, 0-100% full scale
MAX_CO2_RAW_COUNT = 10000         # 1,000,000 ppm / 100
MAX_CO2_PPM = 1_000_000.0

MIN_VALID_PRESSURE_SENSOR_V = 0.45
MAX_VALID_PRESSURE_SENSOR_V = 4.65
PRESSURE_MIN_KPA = -100.0
PRESSURE_MAX_KPA = 100.0
PRESSURE_ADC_SAMPLES = 8
ADS_SATURATION_COUNT = 32700      # mendekati +32767 pada gain +-1.024 V

# ==================== TIMING (detik) ====================
SENSOR_INTERVAL_S = 1.0
NORMAL_UPLOAD_INTERVAL_S = 15.0
SESSION_UPLOAD_INTERVAL_S = 5.0
SESSION_FAST_PHASE_S = 15 * 60.0
SESSION_POLL_INTERVAL_S = 5.0
CO2_STALE_AFTER_S = 1.5
CO2_RECOVERY_TIMEOUT_S = 5.0
CO2_RECOVERY_RETRY_S = 10.0
CO2_COMMAND_GAP_S = 0.1
HTTP_TIMEOUT_S = 5.0

# ==================== CALIBRATION COEFFICIENTS ====================
SHT_HUMIDITY_SLOPE = 1.0
SHT_HUMIDITY_INTERCEPT = 0.0
SHT_TEMPERATURE_SLOPE = 1.0
SHT_TEMPERATURE_INTERCEPT = 0.0

CO2_CALIBRATION_SLOPE = 1.0
CO2_CALIBRATION_INTERCEPT = 0.0

O2_CALIBRATION_SLOPE = 1.0
O2_CALIBRATION_INTERCEPT = -0.29

PRESSURE_MODULE_FACTOR = 5.0
PRESSURE_CALIBRATION_SLOPE = 0.997
PRESSURE_CALIBRATION_INTERCEPT = 0.102
PRESSURE_CALIBRATION_OFFSET = 0.0
ERROR_VOLTAGE_SENSOR = 0.0
PRESSURE_SLOPE = 50.0
PRESSURE_INTERCEPT = -125.0

FIRMWARE_VERSION = "CAS_Research_V1.2_RASPI_PYTHON"
CO2_SENSOR_MODEL = "SprintIR-W_GC-0018"
PRESSURE_SENSOR_MODEL = "Wisner_WPT-83G"

START_MONOTONIC = time.monotonic()


def millis() -> int:
    return int((time.monotonic() - START_MONOTONIC) * 1000)


def is_finite(val) -> bool:
    return val is not None and math.isfinite(val)


def fmt_num(val, decimals: int = 2) -> str:
    if not is_finite(val):
        return ""
    return f"{val:.{decimals}f}"


def clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ==================== I2C SENSOR DRIVERS (smbus2) ====================
class SHT31Driver:
    def __init__(self, bus: smbus2.SMBus, address: int = 0x44):
        self.bus = bus
        self.address = address

    def read(self):
        # Single-shot high repeatability measurement, clock stretching disabled (0x24 0x00)
        self.bus.write_i2c_block_data(self.address, 0x24, [0x00])
        time.sleep(0.015)
        data = self.bus.read_i2c_block_data(self.address, 0x00, 6)
        raw_t = (data[0] << 8) | data[1]
        raw_rh = (data[3] << 8) | data[4]
        temp_c = -45.0 + (175.0 * raw_t / 65535.0)
        rh = 100.0 * raw_rh / 65535.0
        return temp_c, rh


class DFRobotEOxygenDriver:
    OXYGEN_DATA_REGISTER = 0x03
    GET_KEY_REGISTER = 0x0A
    DEFAULT_KEY = 20.9 / 120.0

    def __init__(self, bus: smbus2.SMBus, address: int = 0x73):
        self.bus = bus
        self.address = address

    def read_concentration(self) -> float:
        # DFRobot SEN0322 menyimpan faktor konversi sebagai uint16 little-endian.
        key_bytes = self.bus.read_i2c_block_data(self.address, self.GET_KEY_REGISTER, 2)
        key_raw = key_bytes[0] | (key_bytes[1] << 8)
        key = key_raw / 1000.0 if key_raw else self.DEFAULT_KEY
        time.sleep(0.1)  # Jeda seperti pustaka resmi Raspberry Pi.
        data = self.bus.read_i2c_block_data(self.address, self.OXYGEN_DATA_REGISTER, 3)
        current = float(data[0]) + (float(data[1]) / 10.0) + (float(data[2]) / 100.0)
        return key * current


class ADS1115Driver:
    REG_CONVERSION = 0x00
    REG_CONFIG = 0x01
    FS_VOLTAGE = 1.024
    # Single-shot, channel A0, PGA=011 (+-1.024V), MODE=1, DR=100 (128SPS), comp off
    CONFIG_SINGLE_A0_GAIN4_128SPS = 0xC783

    def __init__(self, bus: smbus2.SMBus, address: int = 0x48):
        self.bus = bus
        self.address = address

    def read_single_ended(self, channel: int = 0) -> int:
        mux_bits = (0x04 + (channel & 0x03)) << 12
        config = (self.CONFIG_SINGLE_A0_GAIN4_128SPS & 0x8FFF) | mux_bits
        self.bus.write_i2c_block_data(
            self.address,
            self.REG_CONFIG,
            [(config >> 8) & 0xFF, config & 0xFF],
        )
        time.sleep(0.009)
        raw = self.bus.read_i2c_block_data(self.address, self.REG_CONVERSION, 2)
        val = (raw[0] << 8) | raw[1]
        if val & 0x8000:
            val -= 65536
        return val

    def compute_volts(self, counts: int) -> float:
        return counts * (self.FS_VOLTAGE / 32768.0)


# ==================== MAIN NODE ====================
class RespirometerNode:
    def __init__(self):
        self.bus = smbus2.SMBus(I2C_BUS_NUM)
        self.sht31 = SHT31Driver(self.bus, SHT31_I2C_ADDRESS)
        self.oxygen = DFRobotEOxygenDriver(self.bus, OXYGEN_I2C_ADDRESS)
        self.ads = ADS1115Driver(self.bus, ADS1115_I2C_ADDRESS)

        self.co2_serial = None
        self.open_co2_serial()

        self.oxygen_available = False
        self.sht31_available = False
        self.ads_available = False
        self.pressure_available = False

        self.co2_scale_received = False
        self.co2_scale_valid = False
        self.co2_has_reading = False

        self.co2_scale_factor = 0
        self.co2_filtered_raw = -1
        self.co2_digital_filter = -1
        self.co2_pressure_comp = -1

        self.co2_raw_ppm = math.nan
        self.co2_corrected_ppm = math.nan
        self.co2_raw_pct_vol = math.nan
        self.co2_corrected_pct_vol = math.nan

        self.oxygen_raw_pct = math.nan
        self.oxygen_corrected_pct = math.nan

        self.temp_raw_c = math.nan
        self.temp_corrected_c = math.nan
        self.rh_raw_pct = math.nan
        self.rh_corrected_pct = math.nan

        self.pressure_adc_v = math.nan
        self.pressure_sensor_v = math.nan
        self.pressure_raw_kpa = math.nan
        self.pressure_kpa = math.nan
        self.pressure_corrected_kpa = math.nan
        self.pressure_corrected_mpa = math.nan

        self.co2_last_update = 0.0
        self.co2_prev_frame = 0.0
        self.co2_frame_interval_ms = 0
        self.co2_frame_interval_min_ms = 0
        self.co2_frame_interval_max_ms = 0
        self.co2_has_prev_frame = False

        self.co2_recovery_last = 0.0
        self.co2_recovery_count = 0
        self.co2_uart_bytes = 0
        self.co2_recovery_cmd_at = 0.0
        self.co2_recovery_step = 0
        self.co2_recovery_in_progress = False
        self.co2_recovery_attempted = False
        self.co2_measurement_count = 0

        self.last_sensor_read = 0.0
        self.last_upload = 0.0
        self.last_applied_upload_interval = NORMAL_UPLOAD_INTERVAL_S
        self.last_session_poll = 0.0
        self.session_state_received_at = 0.0
        self.session_elapsed_at_poll_s = 0.0
        self.session_poll_attempted = False
        self.session_state_known = False
        self.remote_session_active = False
        self.remote_session_label = ""
        self.session_sync_ok = False
        self.sample_counter = 0

        self.co2_buffer = ""
        self.session = requests.Session()

    def open_co2_serial(self):
        try:
            self.co2_serial = serial.Serial(
                CO2_SERIAL_PORT, CO2_BAUD, timeout=0, write_timeout=1
            )
            print(f"[CO2] Serial opened: {CO2_SERIAL_PORT} @ {CO2_BAUD}")
        except Exception as e:
            print(f"[CO2] Failed to open serial {CO2_SERIAL_PORT}: {e}")
            self.co2_serial = None

    # -------------------- CO2 LOGIC --------------------
    def update_co2_derived(self):
        self.co2_raw_ppm = math.nan
        self.co2_corrected_ppm = math.nan
        self.co2_raw_pct_vol = math.nan
        self.co2_corrected_pct_vol = math.nan

        if (
            not self.co2_scale_valid
            or self.co2_filtered_raw < 0
            or self.co2_filtered_raw > MAX_CO2_RAW_COUNT
        ):
            return

        raw_ppm = float(self.co2_filtered_raw) * float(self.co2_scale_factor)
        if not is_finite(raw_ppm) or raw_ppm < 0.0 or raw_ppm > MAX_CO2_PPM:
            return

        self.co2_raw_ppm = raw_ppm
        self.co2_corrected_ppm = CO2_CALIBRATION_SLOPE * raw_ppm + CO2_CALIBRATION_INTERCEPT
        self.co2_raw_pct_vol = raw_ppm / 10000.0
        self.co2_corrected_pct_vol = self.co2_corrected_ppm / 10000.0

    def co2_is_fresh(self) -> bool:
        if not self.co2_has_reading or not self.co2_scale_valid:
            return False
        if not is_finite(self.co2_raw_ppm) or not is_finite(self.co2_corrected_ppm):
            return False
        return (time.monotonic() - self.co2_last_update) <= CO2_STALE_AFTER_S

    def fresh_co2_ppm(self) -> float:
        return self.co2_corrected_ppm if self.co2_is_fresh() else math.nan

    def process_co2_line(self, line: str):
        line = line.strip()
        if not line:
            return
        tokens = line.split()
        i = 0
        while i < len(tokens):
            tok = tokens[i]
            if tok == "." and i + 1 < len(tokens):
                try:
                    scale = int(tokens[i + 1])
                    if scale > 0:
                        self.co2_scale_factor = scale
                        self.co2_scale_received = True
                        self.co2_scale_valid = scale == EXPECTED_CO2_SCALE_FACTOR
                        status = "VALID" if self.co2_scale_valid else "MISMATCH"
                        print(f"[CO2 CONFIG] Scale={scale} | expected={EXPECTED_CO2_SCALE_FACTOR} | {status}")
                        self.update_co2_derived()
                except ValueError:
                    pass
                i += 2
                continue
            if tok == "Z" and i + 1 < len(tokens):
                try:
                    filtered = int(tokens[i + 1])
                    now = time.monotonic()
                    if self.co2_has_prev_frame:
                        iv = int((now - self.co2_prev_frame) * 1000)
                        self.co2_frame_interval_ms = iv
                        if self.co2_frame_interval_min_ms == 0 or iv < self.co2_frame_interval_min_ms:
                            self.co2_frame_interval_min_ms = iv
                        if iv > self.co2_frame_interval_max_ms:
                            self.co2_frame_interval_max_ms = iv
                    else:
                        self.co2_frame_interval_ms = 0
                        self.co2_has_prev_frame = True

                    self.co2_prev_frame = now
                    self.co2_filtered_raw = filtered
                    self.co2_has_reading = True
                    self.co2_last_update = now
                    self.co2_measurement_count += 1
                    self.update_co2_derived()
                except ValueError:
                    pass
                i += 2
                continue
            if tok == "a" and i + 1 < len(tokens):
                try:
                    self.co2_digital_filter = int(tokens[i + 1])
                except ValueError:
                    pass
                i += 2
                continue
            if tok == "s" and i + 1 < len(tokens):
                try:
                    self.co2_pressure_comp = int(tokens[i + 1])
                except ValueError:
                    pass
                i += 2
                continue
            i += 1

    def read_co2_uart(self):
        if not self.co2_serial:
            return
        try:
            waiting = self.co2_serial.in_waiting
            if waiting <= 0:
                return
            chunk = self.co2_serial.read(waiting).decode("ascii", errors="ignore")
            self.co2_uart_bytes += len(chunk)
            for ch in chunk:
                if ch == "\n":
                    self.process_co2_line(self.co2_buffer)
                    self.co2_buffer = ""
                elif ch != "\r":
                    if len(self.co2_buffer) < 120:
                        self.co2_buffer += ch
                    else:
                        self.co2_buffer = ""
        except Exception as e:
            print(f"[CO2 UART ERROR] {e}")

    def begin_co2_recovery(self):
        self.co2_recovery_count += 1
        self.co2_recovery_in_progress = True
        self.co2_recovery_step = 0
        self.co2_recovery_cmd_at = 0.0
        self.co2_recovery_last = time.monotonic()
        self.co2_recovery_attempted = True
        print("[CO2 RECOVERY] Starting stream reinitialization.")

    def service_co2_recovery(self):
        if not self.co2_serial:
            return
        now = time.monotonic()
        has_recent = self.co2_has_reading and (now - self.co2_last_update) <= CO2_RECOVERY_TIMEOUT_S

        if has_recent and not self.co2_recovery_in_progress:
            return
        if not has_recent and not self.co2_recovery_in_progress:
            if (not self.co2_recovery_attempted) or (now - self.co2_recovery_last >= CO2_RECOVERY_RETRY_S):
                self.begin_co2_recovery()

        if not self.co2_recovery_in_progress:
            return

        cmds = [b"K 1\r\n", b".\r\n", b"a\r\n", b"s\r\n"]
        if self.co2_recovery_step == 0:
            self.co2_serial.write(cmds[0])
            self.co2_recovery_step = 1
            self.co2_recovery_cmd_at = now
            return

        if (now - self.co2_recovery_cmd_at) < CO2_COMMAND_GAP_S:
            return

        if self.co2_recovery_step < len(cmds):
            self.co2_serial.write(cmds[self.co2_recovery_step])
            self.co2_recovery_step += 1
            self.co2_recovery_cmd_at = now
        else:
            self.co2_recovery_in_progress = False

    # -------------------- I2C SENSORS --------------------
    def invalidate_pressure(self):
        self.pressure_available = False
        self.pressure_adc_v = math.nan
        self.pressure_sensor_v = math.nan
        self.pressure_raw_kpa = math.nan
        self.pressure_kpa = math.nan
        self.pressure_corrected_kpa = math.nan
        self.pressure_corrected_mpa = math.nan

    def read_pressure(self):
        try:
            total = 0
            for _ in range(PRESSURE_ADC_SAMPLES):
                total += self.ads.read_single_ended(ADS1115_PRESSURE_CHANNEL)
            self.ads_available = True
            avg_counts = int(total / PRESSURE_ADC_SAMPLES)

            if avg_counts >= ADS_SATURATION_COUNT:
                self.invalidate_pressure()
                return

            self.pressure_adc_v = self.ads.compute_volts(avg_counts) + ERROR_VOLTAGE_SENSOR
            v_sens = self.pressure_adc_v * PRESSURE_MODULE_FACTOR
            self.pressure_sensor_v = v_sens

            if is_finite(v_sens) and MIN_VALID_PRESSURE_SENSOR_V <= v_sens <= MAX_VALID_PRESSURE_SENSOR_V:
                self.pressure_available = True
                self.pressure_raw_kpa = (v_sens - 0.5) * 50.0 - 100.0
                self.pressure_kpa = (PRESSURE_SLOPE * v_sens) + PRESSURE_INTERCEPT
                corr = (
                    PRESSURE_CALIBRATION_SLOPE * self.pressure_kpa
                    + PRESSURE_CALIBRATION_INTERCEPT
                    + PRESSURE_CALIBRATION_OFFSET
                )
                if -1.5 <= corr <= 1.5:
                    corr = 0.0
                self.pressure_corrected_kpa = clamp(corr, PRESSURE_MIN_KPA, PRESSURE_MAX_KPA)
                self.pressure_corrected_mpa = self.pressure_corrected_kpa / 1000.0
            else:
                self.pressure_available = False
                self.pressure_raw_kpa = math.nan
                self.pressure_corrected_kpa = math.nan
                self.pressure_corrected_mpa = math.nan
        except Exception:
            self.ads_available = False
            self.invalidate_pressure()

    def read_i2c_sensors(self):
        # O2
        try:
            reading = self.oxygen.read_concentration()
            self.oxygen_available = True
            if is_finite(reading):
                self.oxygen_raw_pct = reading
                corr = O2_CALIBRATION_SLOPE * reading + O2_CALIBRATION_INTERCEPT
                self.oxygen_corrected_pct = clamp(corr, 0.0, 100.0)
            else:
                self.oxygen_raw_pct = math.nan
                self.oxygen_corrected_pct = math.nan
        except Exception:
            self.oxygen_available = False
            self.oxygen_raw_pct = math.nan
            self.oxygen_corrected_pct = math.nan

        # SHT31
        try:
            t, rh = self.sht31.read()
            self.sht31_available = True
            self.temp_raw_c = t if is_finite(t) else math.nan
            self.rh_raw_pct = rh if is_finite(rh) else math.nan
            self.temp_corrected_c = (
                clamp(SHT_TEMPERATURE_SLOPE * t + SHT_TEMPERATURE_INTERCEPT, -40.0, 125.0)
                if is_finite(t)
                else math.nan
            )
            self.rh_corrected_pct = (
                clamp(SHT_HUMIDITY_SLOPE * rh + SHT_HUMIDITY_INTERCEPT, 0.0, 100.0)
                if is_finite(rh)
                else math.nan
            )
        except Exception:
            self.sht31_available = False
            self.temp_raw_c = math.nan
            self.rh_raw_pct = math.nan
            self.temp_corrected_c = math.nan
            self.rh_corrected_pct = math.nan

    # -------------------- LOCAL JSON FOR GUI --------------------
    def save_latest_for_gui(self):
        status = {
            "sample": self.sample_counter,
            "co2_ppm": fmt_num(self.fresh_co2_ppm(), 1),
            "co2_fresh": self.co2_is_fresh(),
            "o2_pct": fmt_num(self.oxygen_corrected_pct, 2),
            "temp_c": fmt_num(self.temp_corrected_c, 2),
            "rh_pct": fmt_num(self.rh_corrected_pct, 1),
            "pressure_kpa": fmt_num(self.pressure_corrected_kpa, 1),
            "session_active": self.remote_session_active,
            "session_label": self.remote_session_label,
            "session_known": self.session_state_known,
            "session_sync_ok": self.session_sync_ok,
            "updated_at": datetime.now().strftime("%H:%M:%S"),
        }
        try:
            temp_file = LATEST_DATA_FILE + ".tmp"
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(status, f, ensure_ascii=False)
            os.replace(temp_file, LATEST_DATA_FILE)
        except Exception as e:
            print(f"[GUI JSON] Write error: {e}")

    # -------------------- CLOUD & SESSION --------------------
    def make_payload(self) -> dict:
        co2_fresh = self.fresh_co2_ppm()
        last_age_ms = (
            int((time.monotonic() - self.co2_last_update) * 1000)
            if self.co2_has_reading
            else -1
        )
        return {
            "co2": fmt_num(co2_fresh, 2),
            "o2": fmt_num(self.oxygen_corrected_pct, 3),
            "humidity": fmt_num(self.rh_corrected_pct, 2),
            "temperature": fmt_num(self.temp_corrected_c, 2),
            "pressure_kpa": fmt_num(self.pressure_corrected_kpa, 1),
            "pressure_mpa": fmt_num(self.pressure_corrected_mpa, 4),
            "sample_id": str(self.sample_counter),
            "uptime_ms": str(millis()),
            "timestamp_utc": utc_timestamp(),
            "firmware": FIRMWARE_VERSION,
            "co2_sensor": CO2_SENSOR_MODEL,
            "pressure_sensor": PRESSURE_SENSOR_MODEL,
            "co2_raw_uart": str(self.co2_filtered_raw),
            "co2_scale": str(self.co2_scale_factor),
            "co2_scale_valid": "1" if self.co2_scale_valid else "0",
            "co2_raw_ppm": fmt_num(self.co2_raw_ppm, 2),
            "co2_corrected_ppm": fmt_num(co2_fresh, 2),
            "co2_percent_volume": fmt_num(self.co2_raw_pct_vol, 4),
            "co2_valid": "1" if self.co2_is_fresh() else "0",
            "co2_filter": str(self.co2_digital_filter),
            "co2_pressure_comp": str(self.co2_pressure_comp),
            "co2_frame_interval_ms": str(self.co2_frame_interval_ms),
            "co2_frame_interval_min_ms": str(self.co2_frame_interval_min_ms),
            "co2_frame_interval_max_ms": str(self.co2_frame_interval_max_ms),
            "esp_reset_reason_code": "0",
            "esp_reset_reason": "RASPI_LINUX",
            "wifi_rssi": "0",
            "co2_uart_bytes": str(self.co2_uart_bytes),
            "co2_recovery_attempts": str(self.co2_recovery_count),
            "co2_last_frame_age_ms": str(last_age_ms),
            "o2_raw": fmt_num(self.oxygen_raw_pct, 4),
            "o2_valid": "1" if is_finite(self.oxygen_corrected_pct) else "0",
            "temperature_raw": fmt_num(self.temp_raw_c, 3),
            "humidity_raw": fmt_num(self.rh_raw_pct, 3),
            "sht_valid": (
                "1"
                if is_finite(self.temp_corrected_c) and is_finite(self.rh_corrected_pct)
                else "0"
            ),
            "pressure_v_sensor": fmt_num(self.pressure_sensor_v, 3),
            "pressure_v_adc": fmt_num(self.pressure_adc_v, 3),
            "pressure_valid": "1" if self.pressure_available else "0",
        }

    def upload_to_sheets(self):
        payload = self.make_payload()
        try:
            resp = self.session.post(
                GOOGLE_SCRIPT_URL,
                data=payload,
                timeout=HTTP_TIMEOUT_S,
                allow_redirects=True,
            )
            print(f"[Cloud] HTTP {resp.status_code} | {resp.text[:120]}")
        except Exception as e:
            print(f"[Cloud] Upload error: {e}")

    def poll_remote_session_state(self):
        sep = "&" if "?" in GOOGLE_SCRIPT_URL else "?"
        url = f"{GOOGLE_SCRIPT_URL}{sep}action=sessions"
        self.session_sync_ok = False

        try:
            resp = self.session.get(url, timeout=HTTP_TIMEOUT_S, allow_redirects=True)
            if resp.status_code != 200:
                raise ValueError(f"HTTP {resp.status_code}")

            data = resp.json()
            if not isinstance(data, dict) or data.get("ok") is not True:
                raise ValueError("Respons sesi tidak valid")
            if "active" not in data:
                raise ValueError("Field active tidak tersedia")

            active_obj = data["active"]
            server_time = data.get("serverTime")
            if not isinstance(server_time, (int, float)) or not math.isfinite(server_time):
                raise ValueError("serverTime tidak valid")

            if active_obj is None:
                active = False
                label = ""
                elapsed = 0.0
            elif isinstance(active_obj, dict):
                start_time = active_obj.get("start")
                if not isinstance(start_time, (int, float)) or not math.isfinite(start_time):
                    raise ValueError("Waktu mulai sesi tidak valid")
                active = True
                label = str(active_obj.get("label") or "Sesi tanpa nama")
                elapsed = max(0.0, (server_time - start_time) / 1000.0)
            else:
                raise ValueError("Status active tidak valid")

            # Terapkan status hanya setelah seluruh respons berhasil divalidasi.
            self.remote_session_active = active
            self.remote_session_label = label
            self.session_elapsed_at_poll_s = elapsed
            self.session_state_received_at = time.monotonic()
            self.session_state_known = True
            self.session_sync_ok = True

        except Exception as e:
            # Pertahankan status terakhir agar gangguan jaringan tidak mereset sesi.
            print(f"[Session] Poll error: {e}")

    def is_fast_window(self) -> bool:
        if not self.session_state_known or not self.remote_session_active:
            return False
        elapsed = self.session_elapsed_at_poll_s + (time.monotonic() - self.session_state_received_at)
        return elapsed < SESSION_FAST_PHASE_S

    def print_summary(self):
        print(
            f"[Sample #{self.sample_counter}] "
            f"CO2={fmt_num(self.fresh_co2_ppm(), 1)} ppm ({'FRESH' if self.co2_is_fresh() else 'STALE'}) | "
            f"O2={fmt_num(self.oxygen_corrected_pct, 2)}% | "
            f"T={fmt_num(self.temp_corrected_c, 2)}C | "
            f"RH={fmt_num(self.rh_corrected_pct, 1)}% | "
            f"P={fmt_num(self.pressure_corrected_kpa, 1)} kPa"
        )

    def run(self):
        print("========================================")
        print(FIRMWARE_VERSION)
        print("========================================")
        self.begin_co2_recovery()

        while True:
            self.read_co2_uart()
            self.service_co2_recovery()
            now = time.monotonic()

            if (now - self.last_sensor_read) >= SENSOR_INTERVAL_S:
                self.last_sensor_read = now
                self.sample_counter += 1
                self.read_i2c_sensors()
                self.read_pressure()
                self.read_co2_uart()
                self.save_latest_for_gui()
                self.print_summary()

            if (not self.session_poll_attempted) or (now - self.last_session_poll >= SESSION_POLL_INTERVAL_S):
                self.session_poll_attempted = True
                self.last_session_poll = now
                self.poll_remote_session_state()

            active_interval = (
                SESSION_UPLOAD_INTERVAL_S if self.is_fast_window() else NORMAL_UPLOAD_INTERVAL_S
            )
            if active_interval != self.last_applied_upload_interval:
                self.last_applied_upload_interval = active_interval
                self.last_upload = now
                print(f"[Cloud] Upload interval changed -> {active_interval}s")

            if (now - self.last_upload) >= active_interval:
                self.last_upload = now
                self.upload_to_sheets()

            time.sleep(0.01)


if __name__ == "__main__":
    try:
        node = RespirometerNode()
        node.run()
    except KeyboardInterrupt:
        print("\nStopped by user.")
