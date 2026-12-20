#!/usr/bin/env python3
"""Show recent joystick packet values without creating a second receiver."""

from __future__ import annotations

import socket
import struct
import time

ENDPOINT = ("", 42100)


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 7) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def main() -> None:
    with socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(3)) as raw:
        raw.bind(("wlan0", 0))
        deadline = time.monotonic() + 15
        last_print = 0.0
        while time.monotonic() < deadline:
            frame = raw.recv(65535)
            if len(frame) < 54 or frame[12:14] != b"\x08\x00":
                continue
            ip = frame[14:]
            header_length = (ip[0] & 0x0F) * 4
            if len(ip) < header_length + 20 or ip[9] != 17:
                continue
            source, destination, length, _ = struct.unpack(
                "!HHHH", ip[header_length:header_length + 8]
            )
            payload = ip[header_length + 8:header_length + length]
            if destination != 42100 or len(payload) != 12:
                continue
            magic, sequence, x, y, pressed, checksum = struct.unpack(
                "<4sHhhBB", payload
            )
            if magic != b"RJM\x01" or crc8(payload[:-1]) != checksum:
                continue
            now = time.monotonic()
            if now - last_print >= 0.2:
                print(
                    f"X={x:4d} Y={y:4d} click={bool(pressed)} "
                    f"sequence={sequence}",
                    flush=True,
                )
                last_print = now


if __name__ == "__main__":
    main()
