from concurrent.futures import ThreadPoolExecutor
from json import loads
from pathlib import Path
from runpy import run_path
from socket import AF_INET, SOCK_DGRAM, socket
from tempfile import TemporaryDirectory
from unittest import TestCase

from rover.core.mountain_simulation import MAX_STEP_S
from rover.protocol.tianmen_accounts import TianmenAccountProfile
from rover.vehicle.accounts import AccountStore
from rover.vehicle.managed_tls import ensure_vehicle_certificate
from rover.vehicle.tianmen_accounts import tianmen_account_listener


_PREFLIGHT = Path(__file__).resolve().parents[1].joinpath(
    "examples/android_tianmen_preflight/app/src/main/python/preflight.py",
)


class AndroidTianmenPreflightTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = run_path(str(_PREFLIGHT))

    def test_simulation_advances_the_real_short_route_at_the_room_timestep(self):
        result = loads(self.probe["run_simulation"]())
        metrics = result["metrics"]
        self.assertTrue(result["ok"], result["detail"])
        self.assertEqual(metrics["route"], "short")
        self.assertAlmostEqual(metrics["route_length_m"], 775.0)
        self.assertGreater(metrics["road_samples"], 1000)
        self.assertGreater(metrics["terrain_rows"], 10)
        self.assertEqual(metrics["step_s"], MAX_STEP_S)
        self.assertEqual(metrics["steps"], 100)
        self.assertAlmostEqual(metrics["elapsed_s"], MAX_STEP_S * metrics["steps"])
        self.assertGreater(metrics["truck_a_distance_m"], 0)
        self.assertEqual(metrics["truck_b_speed_mps"], 0)
        self.assertGreater(metrics["wall_ms"], 0)

    def test_invalid_account_profile_rejects_both_checks(self):
        result = loads(self.probe["check_network"]('{"version":1}', 19480))
        self.assertFalse(result["ok"])
        self.assertFalse(result["tls_ok"])
        self.assertFalse(result["udp_ok"])

    def test_real_account_tls_response_and_udp_echo_can_pass_independently(self):
        with TemporaryDirectory() as temp, socket(AF_INET, SOCK_DGRAM) as responder:
            directory = Path(temp)
            certificates = ensure_vehicle_certificate(directory / "certs", "127.0.0.1")
            ca = (certificates / "ca.pem").read_text(encoding="ascii")
            other_certificates = ensure_vehicle_certificate(directory / "other-certs", "127.0.0.1")
            other_ca = (other_certificates / "ca.pem").read_text(encoding="ascii")
            db = directory / "accounts.sqlite3"
            responder.bind(("127.0.0.1", 0))
            responder.settimeout(4.0)

            def echo(mismatch=False):
                message, sender = responder.recvfrom(256)
                responder.sendto(b"different" if mismatch else message, sender)
                return message

            with tianmen_account_listener(certificates, ("127.0.0.1", 0), db) as endpoint:
                profile = TianmenAccountProfile(*endpoint, ca).to_json()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    port = responder.getsockname()[1]
                    sent = pool.submit(echo)
                    passed = loads(self.probe["check_network"](profile, port))
                    self.assertTrue(passed["ok"], passed["detail"])
                    self.assertTrue(passed["tls_ok"], passed["tls_detail"])
                    self.assertTrue(passed["udp_ok"], passed["udp_detail"])
                    self.assertRegex(sent.result(), rb"^rover-tianmen-preflight-v1:[0-9a-f]{32}$")

                    mismatch = pool.submit(echo, True)
                    failed = loads(self.probe["check_network"](profile, port))
                    self.assertNotEqual(mismatch.result(), sent.result())
                    self.assertFalse(failed["ok"])
                    self.assertTrue(failed["tls_ok"], failed["tls_detail"])
                    self.assertFalse(failed["udp_ok"])

                    wrong_profile = TianmenAccountProfile(*endpoint, other_ca).to_json()
                    sent = pool.submit(echo)
                    wrong_ca = loads(self.probe["check_network"](wrong_profile, port))
                    self.assertRegex(sent.result(), rb"^rover-tianmen-preflight-v1:[0-9a-f]{32}$")
                    self.assertFalse(wrong_ca["ok"])
                    self.assertFalse(wrong_ca["tls_ok"])
                    self.assertTrue(wrong_ca["udp_ok"], wrong_ca["udp_detail"])

            self.assertEqual(AccountStore(db).list_accounts(), [])
