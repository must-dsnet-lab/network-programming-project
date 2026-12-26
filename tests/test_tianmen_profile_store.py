from dataclasses import replace
import errno
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from rover.desktop.tianmen_profile_store import TianmenProfileStore
from rover.protocol.tianmen_accounts import TianmenAccountError, TianmenAccountProfile
from rover.vehicle.managed_tls import ensure_vehicle_certificate


class TianmenProfileStoreTest(TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(TemporaryDirectory()))
        certs = ensure_vehicle_certificate(root / "service", "127.0.0.1")
        cls.profile = TianmenAccountProfile("127.0.0.1", 19476, (certs / "ca.pem").read_text("ascii"))
        cls.other = replace(cls.profile, port=19477)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.directory = self.root / "本机数据"
        self.store = TianmenProfileStore(self.directory)

    def test_restart_can_use_private_copy_after_download_removed(self):
        self.assertEqual(self.store.entries(), [])
        downloaded = self.root / "tianmen-accounts.json"
        downloaded.write_text(self.profile.to_json(), encoding="utf-8")
        self.store.remember(TianmenAccountProfile.load(downloaded))
        downloaded.unlink()
        self.assertEqual(TianmenProfileStore(self.directory).entries(), [self.profile])

    def test_switching_then_reimporting_rotated_ca_replaces_only_its_endpoint(self):
        self.store.remember(self.profile)
        self.store.remember(self.other)
        self.assertEqual(self.store.entries(), [self.other, self.profile])
        self.store.remember(self.profile)
        self.assertEqual(self.store.entries(), [self.profile, self.other])
        rotated = ensure_vehicle_certificate(self.root / "new", "127.0.0.1")
        replacement = replace(self.profile, ca_pem=(rotated / "ca.pem").read_text("ascii"))
        self.store.remember(replacement)
        self.assertEqual(self.store.entries(), [replacement, self.other])

    def test_oldest_server_expires_after_ten_more_recent_selections(self):
        for port in range(10000, 10011):
            self.store.remember(replace(self.profile, port=port))
        self.assertEqual([p.port for p in self.store.entries()], list(range(10010, 10000, -1)))

    def test_one_bad_or_duplicate_entry_preserves_other_verified_servers(self):
        self.store.remember(self.other)
        self.store.remember(self.profile)
        history, = self.directory.iterdir()
        valid = history.read_bytes()
        for kind, changed, expected in (
            ("bad certificate", valid.replace(b"BEGIN CERTIFICATE", b"BROKEN CERTIFICATE", 1), self.other),
            ("bad encoding", valid.replace(b"-----END", "坏-----END".encode(), 1), self.other),
            ("bad port", valid.replace(b"19477", b"65536"), self.profile),
            ("unknown field", valid.replace(b'"host"', b'"username"', 1), self.other),
            ("duplicate endpoint", valid.replace(b"19477", b"19476"), self.profile),
        ):
            with self.subTest(kind=kind):
                history.write_bytes(changed)
                self.assertEqual(self.store.entries(), [expected])

    def test_corrupt_history_can_be_repaired_by_explicit_import(self):
        self.store.remember(self.profile)
        history, = self.directory.iterdir()
        valid = history.read_bytes()
        for kind, broken in {
            "invalid certificate": valid.replace(b"BEGIN CERTIFICATE", b"BROKEN CERTIFICATE", 1),
            "truncated": b"[",
            "nested": b"[" * 4096,
            "oversized": b"x" * 200_000,
        }.items():
            with self.subTest(kind=kind):
                history.write_bytes(broken)
                with self.assertRaises(TianmenAccountError):
                    self.store.entries()
                self.store.remember(self.profile)
                self.assertEqual(self.store.entries(), [self.profile])

    def test_read_error_must_not_reset_previously_saved_servers(self):
        self.store.remember(self.profile)
        with patch.object(Path, "open", side_effect=PermissionError):
            with self.assertRaises(TianmenAccountError):
                self.store.remember(self.other)
        self.assertEqual(self.store.entries(), [self.profile])

    def test_failed_replace_keeps_good_copy_without_partial_files(self):
        self.store.remember(self.profile)
        files = list(self.directory.iterdir())
        with patch("os.replace", side_effect=OSError(errno.ENOSPC, "no space")):
            with self.assertRaises(TianmenAccountError):
                self.store.remember(self.other)
        self.assertEqual(list(self.directory.iterdir()), files)
        self.assertEqual(self.store.entries(), [self.profile])
