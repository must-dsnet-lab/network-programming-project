import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from rover.desktop.mountain_lan_invite import DeliveryRoomInvite


_CA = "-----BEGIN CERTIFICATE-----\nAQID\n-----END CERTIFICATE-----\n"


class TestDeliveryRoomInvite(unittest.TestCase):
    def test_round_trip_restores_explicit_guest_seat_and_public_ca(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "room.rover-room"
            wanted = DeliveryRoomInvite("192.168.0.12", 19477, "B", "private-seat-credential", _CA)
            wanted.save(path)
            loaded = DeliveryRoomInvite.load(path)
            self.assertEqual(wanted, loaded)
            config = loaded.connection_config()
            self.assertEqual(config.management_address, ("192.168.0.12", 19478))
            self.assertEqual(config.ca_pem, _CA)
            self.assertFalse(config.reset_fault)
            with self.assertRaises(TypeError):
                loaded.connection_config(reset_fault=True)
            self.assertNotIn("private-seat-credential", repr(loaded))

    def test_rejects_invalid_seat_and_private_key_material(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "room.rover-room"
            wanted = DeliveryRoomInvite("127.0.0.1", 19477, "A", "credential", _CA)
            wanted.save(path)
            data = json.loads(path.read_bytes())
            data["seat"] = "C"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "座位"):
                DeliveryRoomInvite.load(path)
            data["seat"] = "A"
            data["ca_pem"] = _CA + "-----BEGIN PRIVATE KEY-----\nAQID\n-----END PRIVATE KEY-----\n"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "证书"):
                DeliveryRoomInvite.load(path)

    def test_rejects_numeric_ipv4_instead_of_passing_it_to_the_socket(self):
        with self.assertRaisesRegex(ValueError, "IPv4"):
            DeliveryRoomInvite(2130706433, 19477, "A", "credential", _CA)
