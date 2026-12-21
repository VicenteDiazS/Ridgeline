import unittest

from obd2_api import decode_calibration_id, decode_pid, decode_vin
from obd2_serial import BridgeError


class ObdDecodingTests(unittest.TestCase):
    def test_decodes_engine_rpm(self):
        self.assertEqual(decode_pid(0x0C, b"\x41\x0c\x12\x34"), 1165)

    def test_decodes_coolant_temperature(self):
        self.assertEqual(decode_pid(0x05, b"\x41\x05\x50"), 40)

    def test_decodes_battery_voltage(self):
        self.assertEqual(decode_pid(0x42, b"\x41\x42\x37\xB8"), 14.26)

    def test_decodes_extended_live_data(self):
        self.assertEqual(decode_pid(0x0E, b"\x41\x0e\x89"), 4.5)
        self.assertEqual(decode_pid(0x13, b"\x41\x13\x33"), 0x33)
        self.assertEqual(decode_pid(0x15, b"\x41\x15\x7d\x7e"), {
            "voltage": 0.625,
            "trim": -1.6,
        })
        self.assertEqual(decode_pid(0x19, b"\x41\x19\x2d\x81"), 0x2D81)
        self.assertEqual(decode_pid(0x1F, b"\x41\x1f\x06\x88"), 1672)
        self.assertEqual(decode_pid(0x23, b"\x41\x23\x01\x5b"), 3470)
        self.assertEqual(decode_pid(0x24, b"\x41\x24\x80\x32\x40\x42"), {
            "ratio": 1.002,
            "voltage": 2.008,
        })
        self.assertEqual(decode_pid(0x32, b"\x41\x32\xff\x2c"), -53.0)
        self.assertEqual(decode_pid(0x3C, b"\x41\x3c\x16\x1a"), 525.8)
        self.assertEqual(decode_pid(0x44, b"\x41\x44\x80\x00"), 1.0)
        self.assertEqual(decode_pid(0x49, b"\x41\x49\x80"), 50.2)
        self.assertEqual(decode_pid(0x9F, bytes.fromhex(
            "41 9F 05 FF 00 FF 00 00 00 00 00"
        )), "05FF00FF0000000000")

    def test_rejects_short_extended_response(self):
        with self.assertRaises(BridgeError):
            decode_pid(0x1F, b"\x41\x1f\x06")

    def test_decodes_vin(self):
        data = b"\x49\x02\x01" + b"5FPYK2F64KB002267"
        self.assertEqual(decode_vin(data), "5FPYK2F64KB002267")

    def test_decodes_calibration_id(self):
        data = b"\x49\x04\x01" + b"37805-5MJ-A210"
        self.assertEqual(decode_calibration_id(data), "37805-5MJ-A210")

    def test_rejects_wrong_pid(self):
        with self.assertRaises(BridgeError):
            decode_pid(0x0C, b"\x41\x0d\x01")


if __name__ == "__main__":
    unittest.main()
