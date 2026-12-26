"""Exercise only the descriptor generation step, without installing or launching Unreal."""

import json
from pathlib import Path
from shutil import which
import subprocess
from tempfile import TemporaryDirectory
import unittest


_SCRIPT = Path(__file__).resolve().parents[1] / "tools/tianmen_ue5/prepare_graybox.ps1"


@unittest.skipUnless(which("powershell.exe"), "Windows PowerShell is required to prepare Unreal projects")
class TestTianmenBuild(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.output = self.root / "Isolated Project"

    def prepare(self, minor):
        engine = self.root / f"UE_5.{minor}"
        version = engine / "Engine/Build/Build.version"
        version.parent.mkdir(parents=True, exist_ok=True)
        version.write_text(json.dumps(dict(MajorVersion=5, MinorVersion=minor)), encoding="ascii")
        return subprocess.run([
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_SCRIPT),
            "-EngineRoot", str(engine), "-OutputRoot", str(self.output), "-PrepareOnly",
        ], capture_output=True, timeout=40)

    def test_descriptors_agree_with_engine_and_only_game_has_native_modules(self):
        for minor in (8, 9):
            with self.subTest(minor=minor):
                self.output = self.root / f"Isolated {minor}"
                result = self.prepare(minor)
                self.assertEqual(result.returncode, 0, result.stderr)
                for kind in ("Authoring", "Project"):
                    path = self.output / kind / "TianmenGraybox.uproject"
                    descriptor = json.loads(path.read_text(encoding="utf-8-sig"))
                    self.assertEqual(descriptor["EngineAssociation"], f"5.{minor}")
                    self.assertEqual("Modules" in descriptor, kind == "Project")
                    self.assertFalse((path.parent / "Source/TianmenGraybox/Private/TianmenTwinMirrorLensData.inl").exists())
                self.assertFalse((self.output / "Build").exists())

    def test_old_authoring_project_blocks_upgrade_before_any_copy(self):
        old = self.output / "Authoring/TianmenGraybox.uproject"
        old.parent.mkdir(parents=True)
        original = b'{"EngineAssociation":"5.8"}'
        old.write_bytes(original)
        result = self.prepare(9)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b"Engine mismatch", result.stderr)
        self.assertEqual(old.read_bytes(), original)
        self.assertFalse((self.output / "Project").exists())

    def test_preparing_side_by_side_before_engine_installation(self):
        result = subprocess.run([
            "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(_SCRIPT),
            "-OutputRoot", str(self.output), "-PrepareOnly", "-TargetVersion", "5.9",
        ], capture_output=True, timeout=40)
        self.assertEqual(result.returncode, 0, result.stderr)
        project = self.output / "Project/TianmenGraybox.uproject"
        self.assertEqual(json.loads(project.read_text(encoding="ascii"))["EngineAssociation"], "5.9")
        self.assertFalse((self.output / "Build").exists())
