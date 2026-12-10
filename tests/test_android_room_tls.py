import ssl
from importlib.util import find_spec
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from tests.test_managed_tls import verify_tls


_CERTIFICATE_PROVIDER = Path(__file__).resolve().parents[1].joinpath(
    "examples/android_tianmen_preflight/app/src/main/python/android_room_tls.py",
)


@skipUnless(find_spec("cryptography"), "requires the Android user build's optional cryptography package")
class TestAndroidRoomTLS(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ensure_certificate = staticmethod(run_path(str(_CERTIFICATE_PROVIDER))["ensure_android_room_certificate"])

    def test_invitation_ca_validates_only_the_correct_address(self):
        with TemporaryDirectory() as temp:
            certs = self.ensure_certificate(Path(temp), "192.0.2.10")
            ca = certs / "ca.pem"
            self.assertEqual({path.name for path in certs.iterdir()}, {"ca.pem", "server.pem", "server.key"})
            verify_tls(certs, ca, "192.0.2.10")
            with self.assertRaises(ssl.SSLCertVerificationError):
                verify_tls(certs, ca, "192.0.2.11")

    def test_rooms_at_the_same_address_use_distinct_trust(self):
        with TemporaryDirectory() as temp:
            first = self.ensure_certificate(Path(temp), "192.0.2.10")
            second = self.ensure_certificate(Path(temp), "192.0.2.10")
            self.assertNotEqual((first / "ca.pem").read_bytes(), (second / "ca.pem").read_bytes())
            with self.assertRaises(ssl.SSLCertVerificationError):
                verify_tls(second, first / "ca.pem", "192.0.2.10")

    def test_bad_address_does_not_create_store(self):
        with TemporaryDirectory() as temp:
            store = Path(temp) / "tls"
            with self.assertRaises(ValueError):
                self.ensure_certificate(store, "0.0.0.0")
            self.assertFalse(store.exists())
