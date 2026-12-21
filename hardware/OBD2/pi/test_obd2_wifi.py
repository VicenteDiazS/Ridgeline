import unittest
from unittest.mock import patch

from obd2_wifi import DISCOVERY_REQUEST, discover_bridge
from obd2_serial import BridgeError


class DiscoveryTests(unittest.TestCase):
    @patch("obd2_wifi.socket.socket")
    def test_discovers_bridge_address_and_port(self, socket_factory):
        discovery = socket_factory.return_value.__enter__.return_value
        discovery.recvfrom.return_value = (
            b"RIDGELINE-OBD2 42102",
            ("192.168.1.42", 42103),
        )

        self.assertEqual(discover_bridge(), ("192.168.1.42", 42102))
        discovery.sendto.assert_called_once_with(
            DISCOVERY_REQUEST, ("255.255.255.255", 42103)
        )

    @patch("obd2_wifi.socket.socket")
    def test_rejects_unknown_discovery_response(self, socket_factory):
        discovery = socket_factory.return_value.__enter__.return_value
        discovery.recvfrom.return_value = (b"OTHER", ("192.168.1.42", 42103))

        with self.assertRaises(BridgeError):
            discover_bridge()


if __name__ == "__main__":
    unittest.main()
