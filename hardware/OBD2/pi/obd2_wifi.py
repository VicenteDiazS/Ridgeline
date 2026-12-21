#!/usr/bin/env python3
"""Discover and query the Ridgeline ESP8266 OBD-II bridge over Wi-Fi."""

from __future__ import annotations

import argparse
import json
import select
import socket
import sys

from obd2_serial import BridgeError, ObdResponse, parse_line, parse_request

DEFAULT_TCP_PORT = 42102
DISCOVERY_PORT = 42103
DISCOVERY_REQUEST = b"RDGOBD1"
DISCOVERY_PREFIX = b"RIDGELINE-OBD2 "


def discover_bridge(timeout: float = 3.0) -> tuple[str, int]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as discovery:
        discovery.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        discovery.settimeout(timeout)
        discovery.sendto(DISCOVERY_REQUEST, ("255.255.255.255", DISCOVERY_PORT))
        payload, source = discovery.recvfrom(128)
    if not payload.startswith(DISCOVERY_PREFIX):
        raise BridgeError(f"unexpected discovery response: {payload!r}")
    try:
        port = int(payload[len(DISCOVERY_PREFIX):])
    except ValueError as error:
        raise BridgeError(f"invalid discovery port: {payload!r}") from error
    return source[0], port


class WifiBridge:
    def __init__(self, host: str, port: int, timeout: float = 2.0) -> None:
        self.socket = socket.create_connection((host, port), timeout=timeout)
        self.timeout = timeout

    def __enter__(self) -> WifiBridge:
        return self

    def __exit__(self, *_: object) -> None:
        self.socket.close()

    def command(self, command: str) -> str:
        self.socket.sendall(command.encode("ascii") + b"\n")
        readable, _, _ = select.select([self.socket], [], [], self.timeout)
        if not readable:
            raise BridgeError(f"timed out waiting for response to {command!r}")
        response = b""
        while b"\n" not in response:
            readable, _, _ = select.select([self.socket], [], [], self.timeout)
            if not readable:
                raise BridgeError(f"timed out waiting for response to {command!r}")
            chunk = self.socket.recv(4096)
            if not chunk:
                raise BridgeError("bridge closed the Wi-Fi connection")
            response += chunk
        return response.split(b"\n", 1)[0].rstrip(b"\r").decode("ascii")

    def ping(self) -> None:
        response = self.command("PING")
        if response != "PONG RIDGELINE-OBD2":
            raise BridgeError(f"unexpected ping response: {response!r}")

    def query(self, request: bytes) -> ObdResponse:
        text = "Q " + " ".join(f"{byte:02X}" for byte in request)
        return parse_line(self.command(text))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read diagnostic data through the wireless Ridgeline OBD-II bridge."
    )
    parser.add_argument("--host", help="ESP8266 address; omitted to auto-discover")
    parser.add_argument("--port", type=int, default=DEFAULT_TCP_PORT)
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("request", nargs="*", default=["01", "0C"])
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        request = parse_request(" ".join(args.request))
        host, port = (
            (args.host, args.port)
            if args.host
            else discover_bridge(args.timeout)
        )
        with WifiBridge(host, port, args.timeout) as bridge:
            bridge.ping()
            response = bridge.query(request)
        if args.json:
            print(json.dumps(response.as_dict()))
        else:
            print(f"Bridge: {host}:{port}")
            print(f"ECU: 0x{response.ecu:03X}")
            print(f"Data: {response.data.hex(' ').upper()}")
        return 0
    except (BridgeError, OSError) as error:
        print(f"obd2: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
