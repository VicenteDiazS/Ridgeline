#!/usr/bin/env python3
"""Query the Ridgeline ESP8266 OBD-II bridge over USB serial."""

from __future__ import annotations

import argparse
import json
import os
import select
import sys
import termios
import time
from dataclasses import dataclass

DEFAULT_DEVICE = "/dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0"
READ_ONLY_MODES = {0x01, 0x03, 0x09}


@dataclass(frozen=True)
class ObdResponse:
    ecu: int
    data: bytes

    def as_dict(self) -> dict[str, object]:
        return {
            "ecu": f"0x{self.ecu:03X}",
            "data_hex": self.data.hex(" ").upper(),
        }


class BridgeError(RuntimeError):
    pass


def parse_request(text: str) -> bytes:
    fields = text.split()
    if not 1 <= len(fields) <= 7:
        raise BridgeError("request must contain 1 to 7 hexadecimal bytes")
    try:
        request = bytes(int(field, 16) for field in fields)
    except (OverflowError, ValueError) as error:
        raise BridgeError(f"invalid hexadecimal request: {text!r}") from error
    if len(fields) != sum(1 for field in fields if len(field) == 2):
        raise BridgeError("each request byte must have exactly two hex digits")
    if request[0] not in READ_ONLY_MODES:
        raise BridgeError("only read-only OBD-II modes 01, 03, and 09 are allowed")
    if request[0] in (0x01, 0x09) and len(request) < 2:
        raise BridgeError(f"mode {request[0]:02X} requires a PID")
    return request


def parse_line(line: str) -> ObdResponse:
    fields = line.split()
    if not fields:
        raise BridgeError("empty response")
    if fields[0] == "ERR":
        raise BridgeError("bridge error: " + " ".join(fields[1:]))
    if len(fields) < 3 or fields[0] != "OK" or not fields[1].startswith("ECU="):
        raise BridgeError(f"unexpected bridge response: {line!r}")
    try:
        ecu = int(fields[1][4:], 16)
        first_data = fields[2][5:]
        data_fields = ([first_data] if first_data else []) + fields[3:]
        data = bytes(int(field, 16) for field in data_fields)
    except ValueError as error:
        raise BridgeError(f"malformed bridge response: {line!r}") from error
    if not fields[2].startswith("DATA="):
        raise BridgeError(f"missing DATA field in response: {line!r}")
    return ObdResponse(ecu, data)


class SerialBridge:
    def __init__(self, device: str, timeout: float = 1.0) -> None:
        self.device = device
        self.timeout = timeout
        self.fd = os.open(device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        attributes = termios.tcgetattr(self.fd)
        attributes[0] = termios.IGNPAR
        attributes[1] = 0
        attributes[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        attributes[3] = 0
        attributes[4] = termios.B115200
        attributes[5] = termios.B115200
        attributes[6][termios.VMIN] = 0
        attributes[6][termios.VTIME] = 1
        termios.tcsetattr(self.fd, termios.TCSANOW, attributes)
        termios.tcflush(self.fd, termios.TCIOFLUSH)
        time.sleep(0.15)

    def close(self) -> None:
        os.close(self.fd)

    def __enter__(self) -> SerialBridge:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def command(self, command: str) -> list[str]:
        encoded = (command + "\n").encode("ascii")
        os.write(self.fd, encoded)
        deadline = time.monotonic() + self.timeout
        buffered = b""
        lines: list[str] = []
        while time.monotonic() < deadline:
            readable, _, _ = select.select(
                [self.fd], [], [], max(0.0, deadline - time.monotonic())
            )
            if not readable:
                break
            try:
                chunk = os.read(self.fd, 4096)
            except BlockingIOError:
                continue
            if not chunk:
                continue
            buffered += chunk
            while b"\n" in buffered:
                raw, buffered = buffered.split(b"\n", 1)
                line = raw.rstrip(b"\r").decode("ascii", errors="replace").strip()
                if line.startswith(("READY", "RIDGELINE", "CAN ")):
                    continue
                lines.append(line)
                if line.startswith(("PONG ", "OK ", "ERR ")):
                    return lines
        raise BridgeError(f"timed out waiting for response to {command!r}")

    def ping(self) -> None:
        response = self.command("PING")
        if not response or not response[-1].startswith("PONG "):
            raise BridgeError(f"unexpected ping response: {response!r}")

    def query(self, request: bytes) -> ObdResponse:
        text = "Q " + " ".join(f"{byte:02X}" for byte in request)
        response = self.command(text)
        return parse_line(response[-1])


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read diagnostic data through the Ridgeline ESP8266 OBD-II bridge."
    )
    parser.add_argument("--device", default=DEFAULT_DEVICE, help="ESP8266 serial device")
    parser.add_argument(
        "--timeout", type=float, default=1.0, help="response timeout in seconds"
    )
    parser.add_argument(
        "request",
        nargs="*",
        default=["01", "0C"],
        help="read-only OBD-II bytes (default: mode 01 PID 0C, RPM)",
    )
    parser.add_argument(
        "--json", action="store_true", help="print the response as JSON"
    )
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        request = parse_request(" ".join(args.request))
        with SerialBridge(args.device, args.timeout) as bridge:
            bridge.ping()
            response = bridge.query(request)
        if args.json:
            print(json.dumps(response.as_dict()))
        else:
            print(f"ECU: 0x{response.ecu:03X}")
            print(f"Data: {response.data.hex(' ').upper()}")
        return 0
    except (BridgeError, OSError) as error:
        print(f"obd2: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
