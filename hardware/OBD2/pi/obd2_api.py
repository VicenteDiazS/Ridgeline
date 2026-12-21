#!/usr/bin/env python3
"""Expose read-only wireless OBD-II telemetry for the local Ridgeline site."""

from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from obd2_wifi import WifiBridge, discover_bridge
from obd2_serial import BridgeError

HTTP_HOST = "0.0.0.0"
HTTP_PORT = 42104
FAST_POLL_INTERVAL_SECONDS = 0.15
AUXILIARY_RETRY_SECONDS = 300.0
FAST_PIDS = {
    "rpm": 0x0C,
    "speed_kph": 0x0D,
    "throttle_percent": 0x11,
}
AUXILIARY_PIDS = {
    "fuel_system": 0x03,
    "engine_load": 0x04,
    "fuel_trim_1_short": 0x06,
    "fuel_trim_1_long": 0x07,
    "fuel_trim_2_short": 0x08,
    "fuel_trim_2_long": 0x09,
    "intake_kpa": 0x0B,
    "oxygen_sensors_present": 0x13,
    "oxygen_sensors_present_mode": 0x19,
    "timing_advance_deg": 0x0E,
    "runtime_seconds": 0x1F,
    "distance_since_mil_km": 0x21,
    "fuel_rail_pressure_kpa": 0x23,
    "oxygen_sensor_b1s2": 0x15,
    "obd_standard": 0x1C,
    "air_fuel_sensor_b1s1": 0x24,
    "air_fuel_sensor_b2s1": 0x28,
    "commanded_egr_percent": 0x2C,
    "egr_error_percent": 0x2D,
    "evap_purge_percent": 0x2E,
    "fuel_percent": 0x2F,
    "warmups_since_codes": 0x30,
    "distance_since_codes_km": 0x31,
    "evap_vapor_pressure_pa": 0x32,
    "barometric_kpa": 0x33,
    "catalyst_b1_s1_c": 0x3C,
    "catalyst_b2_s1_c": 0x3D,
    "battery_v": 0x42,
    "absolute_load_percent": 0x43,
    "commanded_equivalence_ratio": 0x44,
    "throttle_b_percent": 0x47,
    "accelerator_d_percent": 0x49,
    "accelerator_e_percent": 0x4A,
    "fuel_type": 0x51,
    "secondary_fuel_trim_1_short": 0x55,
    "secondary_fuel_trim_2_short": 0x56,
    "secondary_fuel_trim_1_long": 0x57,
    "secondary_fuel_trim_2_long": 0x58,
    "monitor_status_raw": 0x41,
    "extended_monitor_status_raw": 0x9F,
}


def unsigned_response(data: bytes, mode: int, pid: int) -> bytes:
    expected = bytes((mode + 0x40, pid))
    if len(data) < 2 or data[:2] != expected:
        raise BridgeError(f"unexpected response for mode {mode:02X} PID {pid:02X}")
    return data[2:]


def decode_pid(
    pid: int, data: bytes
) -> float | int | str | dict[str, float]:
    values = unsigned_response(data, 0x01, pid)
    one_byte_pids = {
        0x03, 0x04, 0x06, 0x07, 0x08, 0x09, 0x0B, 0x0D, 0x0E, 0x11,
        0x05, 0x0F, 0x13, 0x1C, 0x2C, 0x2D, 0x2E, 0x2F, 0x30, 0x33,
        0x47, 0x49, 0x4A, 0x51, 0x55, 0x56, 0x57, 0x58,
    }
    two_byte_pids = {
        0x0C, 0x15, 0x19, 0x1F, 0x21, 0x23, 0x31, 0x32, 0x3C, 0x3D,
        0x42, 0x43, 0x44,
    }
    four_byte_pids = {0x24, 0x28, 0x41}
    required_length = (
        1
        if pid in one_byte_pids
        else 2
        if pid in two_byte_pids
        else 4
        if pid in four_byte_pids
        else 0
    )
    if pid == 0x9F and len(values) < 9:
        raise BridgeError(f"short response for PID {pid:02X}")
    if required_length and len(values) < required_length:
        raise BridgeError(f"short response for PID {pid:02X}")
    if pid == 0x03:
        return values[0]
    if pid == 0x04:
        return round(values[0] * 100.0 / 255.0, 1)
    if pid in (0x05, 0x0F):
        return values[0] - 40
    if pid in (0x06, 0x07, 0x08, 0x09, 0x2D):
        return round((values[0] - 128) * 100.0 / 128.0, 1)
    if pid == 0x0B:
        return values[0]
    if pid == 0x0C:
        return round((values[0] * 256 + values[1]) / 4.0)
    if pid == 0x0D:
        return values[0]
    if pid == 0x0E:
        return round(values[0] / 2.0 - 64.0, 1)
    if pid == 0x13:
        return values[0]
    if pid == 0x19:
        return int.from_bytes(values[:2], "big")
    if pid == 0x15:
        return {
            "voltage": round(values[0] * 0.005, 3),
            "trim": round((values[1] - 128) * 100.0 / 128.0, 1),
        }
    if pid == 0x1C:
        return values[0]
    if pid in (0x11, 0x2C, 0x2E, 0x2F):
        return round(values[0] * 100.0 / 255.0, 1)
    if pid == 0x1F:
        return values[0] * 256 + values[1]
    if pid in (0x21, 0x31):
        return values[0] * 256 + values[1]
    if pid == 0x23:
        return (values[0] * 256 + values[1]) * 10
    if pid in (0x24, 0x28):
        ratio = ((values[0] * 256 + values[1]) * 2.0) / 65536.0
        voltage = ((values[2] * 256 + values[3]) * 8.0) / 65536.0
        return {"ratio": round(ratio, 3), "voltage": round(voltage, 3)}
    if pid == 0x30:
        return values[0]
    if pid == 0x32:
        signed = values[0] * 256 + values[1]
        if signed & 0x8000:
            signed -= 0x10000
        return round(signed / 4.0, 2)
    if pid == 0x33:
        return values[0]
    if pid in (0x3C, 0x3D):
        return round((values[0] * 256 + values[1]) / 10.0 - 40.0, 1)
    if pid == 0x41:
        return int.from_bytes(values[:4], "big")
    if pid == 0x42:
        return round((values[0] * 256 + values[1]) / 1000.0, 2)
    if pid == 0x43:
        return round((values[0] * 256 + values[1]) * 100.0 / 255.0, 1)
    if pid == 0x44:
        return round((values[0] * 256 + values[1]) * 2.0 / 65536.0, 3)
    if pid == 0x47:
        return round(values[0] * 100.0 / 255.0, 1)
    if pid in (0x49, 0x4A):
        return round(values[0] * 100.0 / 255.0, 1)
    if pid in (0x55, 0x56, 0x57, 0x58):
        return round((values[0] - 128) * 100.0 / 128.0, 1)
    if pid == 0x51:
        return values[0]
    if pid == 0x9F:
        return values.hex().upper()
    raise BridgeError(f"unsupported PID {pid:02X}")


def decode_vin(data: bytes) -> str:
    if len(data) < 4 or data[:3] != b"\x49\x02\x01":
        raise BridgeError("unexpected VIN response")
    return data[3:].decode("ascii", errors="strict").strip("\0 ")


def decode_calibration_id(data: bytes) -> str:
    if len(data) < 3 or data[:3] != b"\x49\x04\x01":
        raise BridgeError("unexpected calibration ID response")
    return data[3:].decode("ascii", errors="strict").strip("\0 ")


def status_snapshot(bridge: WifiBridge) -> tuple[bool, int]:
    response = bridge.query(b"\x01\x01")
    values = unsigned_response(response.data, 0x01, 0x01)
    if not values:
        raise BridgeError("empty MIL status response")
    status = values[0]
    return bool(status & 0x80), status & 0x7F


class Telemetry:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot: dict[str, object] = {
            "online": False,
            "truck_connected": False,
            "message": "Waiting for the ESP8266 bridge",
            "updated_at": None,
        }

    def snapshot(self) -> dict[str, object]:
        with self._lock:
            return dict(self._snapshot)

    def update(self, snapshot: dict[str, object]) -> None:
        with self._lock:
            self._snapshot = snapshot


class Poller(threading.Thread):
    def __init__(self, telemetry: Telemetry) -> None:
        super().__init__(name="ridgeline-obd-poller", daemon=True)
        self.telemetry = telemetry
        self.stop_event = threading.Event()
        self.host: str | None = None
        self.port = 0
        self.vin: str | None = None
        self.values: dict[str, float | int | str | dict[str, float]] = {}
        self.failures: dict[str, tuple[float, str]] = {}
        self.mil_on = False
        self.stored_codes = 0
        self.auxiliary_index = 0
        self.last_auxiliary_sample = 0.0
        self.last_status_sample = 0.0
        self.last_vin_sample = 0.0
        self.initial_auxiliary_complete = False
        self.calibration_id: str | None = None
        self.calibration_verification: str | None = None

    def stop(self) -> None:
        self.stop_event.set()

    def run(self) -> None:
        while not self.stop_event.is_set():
            cycle_started = time.monotonic()
            try:
                if not self.host:
                    self.host, self.port = discover_bridge(1.5)
                self._read_cycle()
            except (BridgeError, OSError, UnicodeDecodeError) as error:
                self.host = None
                self.telemetry.update({
                    "online": False,
                    "truck_connected": False,
                    "bridge": {
                        "host": self.host,
                        "port": self.port,
                    },
                    "message": str(error),
                    "updated_at": time.time(),
                })
            elapsed = time.monotonic() - cycle_started
            self.stop_event.wait(max(0.0, FAST_POLL_INTERVAL_SECONDS - elapsed))

    def _read_cycle(self) -> None:
        if not self.host:
            raise BridgeError("ESP8266 bridge not discovered")
        with WifiBridge(self.host, self.port, timeout=1.0) as bridge:
            bridge.ping()
            for name, pid in FAST_PIDS.items():
                try:
                    self.values[name] = decode_pid(
                        pid, bridge.query(bytes((0x01, pid))).data
                    )
                    self.failures.pop(name, None)
                except BridgeError as error:
                    self.failures[name] = (time.monotonic(), str(error))
            self.telemetry.update(self._snapshot())

            now = time.monotonic()
            auxiliary = list(AUXILIARY_PIDS.items())
            if auxiliary:
                candidate_indexes = (
                    range(len(auxiliary))
                    if not self.initial_auxiliary_complete
                    else [
                        (self.auxiliary_index + offset) % len(auxiliary)
                        for offset in range(len(auxiliary))
                    ]
                )
                for index in candidate_indexes:
                    name, pid = auxiliary[index]
                    failed_at = self.failures.get(name, (0.0, ""))[0]
                    if now - failed_at >= AUXILIARY_RETRY_SECONDS:
                        try:
                            self.values[name] = decode_pid(
                                pid, bridge.query(bytes((0x01, pid))).data
                            )
                            self.failures.pop(name, None)
                        except BridgeError as error:
                            self.failures[name] = (now, str(error))
                        self.last_auxiliary_sample = now
                        if self.initial_auxiliary_complete:
                            self.auxiliary_index = (index + 1) % len(auxiliary)
                            break
                if not self.initial_auxiliary_complete:
                    self.initial_auxiliary_complete = True

            if now - self.last_status_sample >= 5.0:
                status = bridge.command("STATUS")
                if not status.startswith("OK can=ready"):
                    raise BridgeError(f"CAN controller unavailable: {status}")
                try:
                    self.mil_on, self.stored_codes = status_snapshot(bridge)
                    self.failures.pop("mil", None)
                except BridgeError as error:
                    self.failures["mil"] = (now, str(error))
                self.last_status_sample = now

            if (
                self.values
                and (
                    self.vin is None
                    or self.calibration_id is None
                    or self.calibration_verification is None
                )
                and now - self.last_vin_sample >= 5.0
            ):
                try:
                    if self.vin is None:
                        self.vin = decode_vin(bridge.query(b"\x09\x02").data)
                    if self.calibration_id is None:
                        self.calibration_id = decode_calibration_id(
                            bridge.query(b"\x09\x04").data
                        )
                    if self.calibration_verification is None:
                        cvn = unsigned_response(
                            bridge.query(b"\x09\x06").data, 0x09, 0x06
                        )
                        if len(cvn) < 5 or cvn[0] != 1:
                            raise BridgeError("unexpected CVN response")
                        self.calibration_verification = cvn[1:].hex().upper()
                except (BridgeError, UnicodeDecodeError):
                    pass
                self.last_vin_sample = now
            self.telemetry.update(self._snapshot())

    def _snapshot(self) -> dict[str, object]:
        values = dict(self.values)
        truck_connected = bool(values)
        if "speed_kph" in values:
            values["speed_mph"] = round(
                float(values["speed_kph"]) * 0.621371, 1
            )
        if "coolant_c" in values:
            values["coolant_f"] = round(
                float(values["coolant_c"]) * 9 / 5 + 32, 1
            )
        for name in ("catalyst_b1_s1_c", "catalyst_b2_s1_c"):
            if name in values:
                values[name.replace("_c", "_f")] = round(
                    float(values[name]) * 9 / 5 + 32, 1
                )
        for name in ("distance_since_mil_km", "distance_since_codes_km"):
            if name in values:
                values[name.replace("_km", "_mi")] = round(
                    float(values[name]) * 0.621371, 1
                )
        return {
            "online": True,
            "truck_connected": truck_connected,
            "bridge": {"host": self.host, "port": self.port},
            "vehicle": {
                "name": "2019 Honda Ridgeline",
                "vin": self.vin,
                "calibration_id": self.calibration_id,
                "calibration_verification": self.calibration_verification,
            },
            "values": values,
            "warnings": {
                "mil": self.mil_on,
                "stored_dtc_count": self.stored_codes,
            },
            "partial_failures": [
                f"{name}: {error}"
                for name, (_, error) in self.failures.items()
                if name not in self.values
            ],
            "message": (
                "Live OBD-II gauges"
                if truck_connected
                else "Bridge ready; connect OBD-II and turn ignition on"
            ),
            "updated_at": time.time(),
        }


class ApiHandler(BaseHTTPRequestHandler):
    telemetry: Telemetry
    cors_origin = "https://vicentediazs.github.io"

    def do_GET(self) -> None:
        path = urlsplit(self.path).path
        if path == "/health":
            self._json({"ok": True})
            return
        if path == "/api/obd":
            self._json(self.telemetry.snapshot())
            return
        self.send_error(404)

    def do_OPTIONS(self) -> None:
        self.send_response(204)
        self._cors_headers()
        self.end_headers()

    def log_message(self, message: str, *args: object) -> None:
        print(f"obd2-api: {message % args}")

    def _cors_headers(self) -> None:
        origin = self.headers.get("Origin", "")
        if (
            origin == self.cors_origin
            or origin.startswith("http://127.0.0.1:")
            or origin.startswith("http://localhost:")
            or origin.startswith("http://192.168.")
            or origin.startswith("http://10.")
        ):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Accept")

    def _json(self, payload: dict[str, object]) -> None:
        body = json.dumps(payload, separators=(",", ":")).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self._cors_headers()
        self.end_headers()
        self.wfile.write(body)


def main() -> None:
    telemetry = Telemetry()
    poller = Poller(telemetry)
    ApiHandler.telemetry = telemetry
    poller.start()
    server = ThreadingHTTPServer((HTTP_HOST, HTTP_PORT), ApiHandler)
    print(f"Ridgeline OBD2 API listening on {HTTP_HOST}:{HTTP_PORT}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        poller.stop()
        server.server_close()


if __name__ == "__main__":
    main()
