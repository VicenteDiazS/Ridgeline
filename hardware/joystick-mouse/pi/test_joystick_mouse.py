import struct
import unittest

from joystick_mouse import (
    MouseBridge,
    JoystickPacket,
    crc8,
    decode_ethernet_packet,
    decode_packet,
)


class FakeMouse:
    def __init__(self) -> None:
        self.events: list[tuple[int, int, bool | None]] = []

    def update(self, dx: int, dy: int, pressed: bool | None = None) -> None:
        self.events.append((dx, dy, pressed))


def packet_bytes(x: int, y: int, pressed: int = 0, sequence: int = 1) -> bytes:
    data = struct.pack("<4sHhhB", b"RJM\x01", sequence, x, y, pressed)
    return data + bytes([crc8(data)])


class PacketTests(unittest.TestCase):
    def test_accepts_valid_packet(self) -> None:
        self.assertEqual(
            decode_packet(packet_bytes(-120, 90, 1, 42)),
            JoystickPacket(42, -120, 90, True),
        )

    def test_rejects_corrupt_and_misframed_packets(self) -> None:
        valid = packet_bytes(1, 2)
        corrupt = valid[:-1] + bytes([valid[-1] ^ 1])
        self.assertIsNone(decode_packet(corrupt))
        self.assertIsNone(decode_packet(valid + b"\0"))

    def test_decodes_packet_from_ethernet_udp_frame(self) -> None:
        payload = packet_bytes(100, -80, 1, 7)
        ethernet = b"\0" * 12 + b"\x08\x00"
        ip = bytearray(20)
        ip[0] = 0x45
        ip[9] = 17
        udp = struct.pack("!HHHH", 42100, 42100, len(payload) + 8, 0)
        self.assertEqual(
            decode_ethernet_packet(ethernet + bytes(ip) + udp + payload, 42100),
            JoystickPacket(7, 100, -80, True),
        )

    def test_rejects_wrong_udp_port(self) -> None:
        payload = packet_bytes(10, 20)
        ethernet = b"\0" * 12 + b"\x08\x00"
        ip = bytearray(20)
        ip[0] = 0x45
        ip[9] = 17
        udp = struct.pack("!HHHH", 4000, 5000, len(payload) + 8, 0)
        self.assertIsNone(
            decode_ethernet_packet(ethernet + bytes(ip) + udp + payload, 42100)
        )


class BridgeTests(unittest.TestCase):
    def test_mouse_updates_on_small_movement(self) -> None:
        mouse = FakeMouse()
        bridge = MouseBridge(mouse, sensitivity=0.25)
        bridge.process(JoystickPacket(1, 2, -2, False), 1.0)
        bridge.process(JoystickPacket(2, 2, -2, True), 1.1)
        self.assertEqual(mouse.events, [(0, 0, None), (1, -1, True)])

    def test_small_movement_produces_an_immediate_event(self) -> None:
        mouse = FakeMouse()
        bridge = MouseBridge(mouse, sensitivity=0.16)
        bridge.process(JoystickPacket(1, 4, -4, False), 1.0)
        dx, dy, _ = mouse.events[-1]
        self.assertGreaterEqual(dx, 0)
        self.assertLessEqual(dy, 0)

    def test_default_sensitivity_accumulates_small_input(self) -> None:
        mouse = FakeMouse()
        bridge = MouseBridge(mouse)
        bridge.process(JoystickPacket(1, 1, -1, False), 1.0)
        self.assertEqual(mouse.events[-1][:2], (0, 0))
        bridge.process(JoystickPacket(2, 100, -100, False), 1.1)
        self.assertGreater(mouse.events[-1][0], 0)
        self.assertLess(mouse.events[-1][1], 0)

    def test_timeout_releases_pressed_button(self) -> None:
        mouse = FakeMouse()
        bridge = MouseBridge(mouse, timeout=0.3)
        bridge.process(JoystickPacket(1, 0, 0, True), 1.0)
        bridge.expire(1.31)
        self.assertFalse(bridge.last_pressed)
        self.assertEqual(mouse.events[-1], (0, 0, False))

    def test_motion_interpolates_between_network_packets(self) -> None:
        mouse = FakeMouse()
        bridge = MouseBridge(mouse)
        bridge.process(JoystickPacket(1, 100, 0, False), 1.0)
        bridge.tick(1.009)
        self.assertGreaterEqual(mouse.events[-1][0], 0)
        self.assertLessEqual(mouse.events[-1][0], 1)


if __name__ == "__main__":
    unittest.main()
