import unittest

from obd2_serial import BridgeError, ObdResponse, parse_line, parse_request


class RequestParsingTests(unittest.TestCase):
    def test_parses_live_data_request(self):
        self.assertEqual(parse_request("01 0c"), b"\x01\x0c")

    def test_rejects_writes(self):
        with self.assertRaisesRegex(BridgeError, "read-only"):
            parse_request("02 01 0C")

    def test_rejects_mode_without_pid(self):
        with self.assertRaisesRegex(BridgeError, "requires a PID"):
            parse_request("09")

    def test_rejects_missing_leading_zero(self):
        with self.assertRaisesRegex(BridgeError, "two hex digits"):
            parse_request("1 0C")


class ResponseParsingTests(unittest.TestCase):
    def test_parses_bridge_response(self):
        self.assertEqual(
            parse_line("OK ECU=7E8 DATA=41 0C 12 34"),
            ObdResponse(0x7E8, bytes.fromhex("41 0C 12 34")),
        )

    def test_rejects_bridge_error(self):
        with self.assertRaisesRegex(BridgeError, "timeout"):
            parse_line("ERR timeout")

    def test_rejects_incomplete_response(self):
        with self.assertRaises(BridgeError):
            parse_line("OK ECU=7E8")


if __name__ == "__main__":
    unittest.main()
