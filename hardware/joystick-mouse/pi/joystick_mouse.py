#!/usr/bin/env python3
"""Receive Ridgeline joystick packets and expose a Linux virtual mouse."""

from __future__ import annotations

import argparse
import fcntl
import logging
import os
import select
import socket
import struct
import time
from dataclasses import dataclass
from typing import Final

MAGIC: Final = b"RJM\x01"
PACKET: Final = struct.Struct("<4sHhhBB")
DEFAULT_PORT: Final = 42100
REGISTRATION_PORT: Final = 42101
REGISTRATION_PACKET: Final = b"RPM1"
DEFAULT_SENSITIVITY: Final = 0.012
DEFAULT_TIMEOUT: Final = 0.35
MOTION_TICK_SECONDS: Final = 0.008

EV_SYN: Final = 0
EV_KEY: Final = 1
EV_REL: Final = 2
REL_X: Final = 0
REL_Y: Final = 1
BTN_LEFT: Final = 0x110
SYN_REPORT: Final = 0

UI_DEV_CREATE: Final = 0x5501
UI_DEV_DESTROY: Final = 0x5502
UI_DEV_SETUP: Final = 0x405C5503
UI_SET_EVBIT: Final = 0x40045564
UI_SET_KEYBIT: Final = 0x40045565
UI_SET_RELBIT: Final = 0x40045566
BUS_USB: Final = 0x03
INPUT_EVENT: Final = struct.Struct("@llHHi")
ETHERNET_IP: Final = b"\x08\x00"
IP_UDP: Final = 17
ETH_P_ALL: Final = 0x0003


@dataclass(frozen=True)
class JoystickPacket:
    sequence: int
    x: int
    y: int
    pressed: bool


def crc8(data: bytes) -> int:
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x07) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc


def decode_packet(data: bytes) -> JoystickPacket | None:
    if len(data) != PACKET.size:
        return None
    magic, sequence, x, y, pressed, checksum = PACKET.unpack(data)
    if magic != MAGIC or pressed not in (0, 1) or crc8(data[:-1]) != checksum:
        return None
    return JoystickPacket(sequence, x, y, bool(pressed))


def decode_ethernet_packet(frame: bytes, port: int) -> JoystickPacket | None:
    if len(frame) < 14 + 20 + 8 or frame[12:14] != ETHERNET_IP:
        return None
    ip = frame[14:]
    header_length = (ip[0] & 0x0F) * 4
    if header_length < 20 or len(ip) < header_length + 8 or ip[9] != IP_UDP:
        return None
    _, destination_port, udp_length, _ = struct.unpack(
        "!HHHH", ip[header_length:header_length + 8]
    )
    if destination_port != port or udp_length < 8:
        return None
    payload = ip[header_length + 8:header_length + udp_length]
    return decode_packet(payload)


def ethernet_source(frame: bytes) -> str | None:
    if len(frame) < 34 or frame[12:14] != ETHERNET_IP:
        return None
    return socket.inet_ntoa(frame[26:30])


class VirtualMouse:
    def __init__(self) -> None:
        self.fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
        try:
            for capability in (EV_KEY, EV_REL):
                fcntl.ioctl(self.fd, UI_SET_EVBIT, capability)
            fcntl.ioctl(self.fd, UI_SET_KEYBIT, BTN_LEFT)
            for axis in (REL_X, REL_Y):
                fcntl.ioctl(self.fd, UI_SET_RELBIT, axis)

            name = b"Ridgeline ESP8266 Joystick Mouse"
            setup = struct.pack("<HHHH80sI", BUS_USB, 0x1D50, 0x6018, 1, name, 0)
            fcntl.ioctl(self.fd, UI_DEV_SETUP, setup)
            fcntl.ioctl(self.fd, UI_DEV_CREATE)
            time.sleep(0.15)
        except BaseException:
            os.close(self.fd)
            raise

    def _emit(self, event_type: int, code: int, value: int) -> None:
        event = INPUT_EVENT.pack(0, 0, event_type, code, value)
        os.write(self.fd, event)

    def update(self, dx: int, dy: int, pressed: bool | None = None) -> None:
        if dx:
            self._emit(EV_REL, REL_X, dx)
        if dy:
            self._emit(EV_REL, REL_Y, dy)
        if pressed is not None:
            self._emit(EV_KEY, BTN_LEFT, int(pressed))
        if dx or dy or pressed is not None:
            self._emit(EV_SYN, SYN_REPORT, 0)

    def close(self) -> None:
        try:
            fcntl.ioctl(self.fd, UI_DEV_DESTROY)
        finally:
            os.close(self.fd)


class MouseBridge:
    def __init__(
        self,
        mouse: VirtualMouse,
        sensitivity: float = DEFAULT_SENSITIVITY,
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        self.mouse = mouse
        self.sensitivity = sensitivity
        self.timeout = timeout
        self.last_packet_at = 0.0
        self.last_pressed = False
        self.remainder_x = 0.0
        self.remainder_y = 0.0
        self.velocity_x = 0.0
        self.velocity_y = 0.0
        self.last_motion_at = 0.0

    def process(self, packet: JoystickPacket, now: float) -> None:
        self.last_packet_at = now
        ideal_x = self._accelerated_delta(packet.x)
        ideal_y = self._accelerated_delta(packet.y)
        self.remainder_x += ideal_x
        self.remainder_y += ideal_y
        dx = int(self.remainder_x)
        dy = int(self.remainder_y)
        self.remainder_x -= dx
        self.remainder_y -= dy
        self.velocity_x = ideal_x * 100.0 * 0.20
        self.velocity_y = ideal_y * 100.0 * 0.20
        self.last_motion_at = now
        click_change = packet.pressed if packet.pressed != self.last_pressed else None
        self.mouse.update(dx, dy, click_change)
        self.last_pressed = packet.pressed

    def _accelerated_delta(self, value: int) -> float:
        magnitude = abs(value)
        if magnitude == 0:
            return 0.0
        acceleration = 1.0 + min(magnitude, 500) / 1500.0
        return value * self.sensitivity * acceleration

    def tick(self, now: float) -> None:
        if self.last_motion_at == 0.0:
            self.last_motion_at = now
            return
        elapsed = now - self.last_motion_at
        if elapsed < MOTION_TICK_SECONDS or (
            self.velocity_x == 0.0 and self.velocity_y == 0.0
        ):
            return
        self.remainder_x += self.velocity_x * elapsed
        self.remainder_y += self.velocity_y * elapsed
        dx = int(self.remainder_x)
        dy = int(self.remainder_y)
        self.remainder_x -= dx
        self.remainder_y -= dy
        self.mouse.update(dx, dy)
        self.last_motion_at = now

    def expire(self, now: float) -> None:
        if not self.last_packet_at or now - self.last_packet_at <= self.timeout:
            return
        if self.last_pressed:
            self.mouse.update(0, 0, False)
            self.last_pressed = False
        self.last_packet_at = 0.0
        self.velocity_x = 0.0
        self.velocity_y = 0.0
        self.remainder_x = 0.0
        self.remainder_y = 0.0


def run(port: int, sensitivity: float, timeout: float) -> None:
    mouse = VirtualMouse()
    bridge = MouseBridge(mouse, sensitivity, timeout)
    receiver = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(ETH_P_ALL))
    receiver.bind(("wlan0", 0))
    receiver.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 262144)
    registration = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    logging.info("Listening for joystick packets on UDP port %d", port)
    last_movement_log = 0.0
    last_registration_at = 0.0
    try:
        while True:
            readable, _, _ = select.select([receiver], [], [], MOTION_TICK_SECONDS)
            now = time.monotonic()
            if readable:
                while True:
                    try:
                        frame = receiver.recv(2048, socket.MSG_DONTWAIT)
                    except BlockingIOError:
                        break
                    packet = decode_ethernet_packet(frame, port)
                    if packet is None:
                        continue
                    source = ethernet_source(frame)
                    if source is not None and now - last_registration_at >= 1.0:
                        registration.sendto(
                            REGISTRATION_PACKET, (source, REGISTRATION_PORT)
                        )
                        last_registration_at = now
                    bridge.process(packet, now)
                    if (
                        (packet.x or packet.y or packet.pressed)
                        and now - last_movement_log >= 0.5
                    ):
                        logging.debug(
                            "Joystick input X=%d Y=%d click=%s",
                            packet.x,
                            packet.y,
                            packet.pressed,
                        )
                        last_movement_log = now
            bridge.tick(time.monotonic())
            bridge.expire(time.monotonic())
    finally:
        receiver.close()
        registration.close()
        mouse.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--sensitivity", type=float, default=DEFAULT_SENSITIVITY)
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args()
    if not 0 < args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    if not 0 < args.sensitivity <= 0.2:
        parser.error("--sensitivity must be between 0 and 0.2")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    run(args.port, args.sensitivity, args.timeout)


if __name__ == "__main__":
    main()
