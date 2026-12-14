import codecs
from contextlib import closing
import csv
import io
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QApplication, QWidget

from rover.core.mountain_traffic import DeliveryResult, DeliveryVehicleResult
from rover.desktop.mountain_delivery_launch import DeliveryChoice
from rover.desktop.tianmen_local_history import LocalDeliveryHistory, LocalHistoryDialog


class TestTianmenLocalCsv(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.history = LocalDeliveryHistory(directory / "local-history.sqlite3")
        self.csv_path = directory / "local-history.csv"
        self.opener = self.enterContext(patch("PySide6.QtGui.QDesktopServices.openUrl"))

    def _dialog(self):
        parent = QWidget()
        self.addCleanup(parent.deleteLater)
        dialog = LocalHistoryDialog(self.history, parent)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def _record(self, match_id):
        vehicles = (DeliveryVehicleResult("A", True, 3, 91.5), DeliveryVehicleResult("B", False, 1, 75.0))
        result = DeliveryResult('工区, "北门"\n支线', False, 29.1, 12.2, vehicles, "B")
        choice = DeliveryChoice("short", "hard", "B")
        return self.history.record_with_retry(match_id, choice, result)

    def test_settlement_writes_excel_csv_and_the_button_opens_it_without_rewriting(self):
        self.assertTrue(self._record("first"))
        self.assertTrue(self._record("second"))
        self.opener.return_value = True
        dialog = self._dialog()
        original_db = self.history.path.read_bytes()
        with patch.object(self.history, "export_csv", side_effect=AssertionError("fresh CSV should only be opened")):
            dialog.csv_button.click()
        self.opener.assert_called_once_with(QUrl.fromLocalFile(str(self.csv_path)))

        content = self.csv_path.read_bytes()
        self.assertTrue(content.startswith(codecs.BOM_UTF8))
        rows = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))
        self.assertEqual({row["对局编号"] for row in rows}, {"first", "second"})
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["路线"], '工区, "北门"\n支线')
        self.assertEqual(rows[0]["用时（秒）"], "29.1")
        self.assertEqual(rows[0]["A 车碰撞次数"], "3")
        self.assertEqual(rows[0]["B 车碰撞次数"], "1")
        self.assertEqual(rows[0]["B 车驾驶方式"], "AI")
        self.assertEqual(self.history.path.read_bytes(), original_db)

    def test_empty_history_shows_feedback_without_creating_a_file_or_opening_anything(self):
        dialog = self._dialog()
        dialog.csv_button.click()
        self.assertIn("暂无", dialog.csv_status.text())
        self.assertFalse(self.history.path.exists())
        self.assertFalse(self.csv_path.exists())
        self.opener.assert_not_called()

    def test_damage_persists_the_reason_and_names_the_truck_even_for_old_history(self):
        choice = DeliveryChoice("long", "hard", "B")
        vehicles = (DeliveryVehicleResult("A", False, 1, 0.0), DeliveryVehicleResult("B", False, 0, 100.0))
        result = DeliveryResult("长途", False, 5.0, 0.0, vehicles)
        self.assertTrue(self.history.record_with_retry("impact", choice, result))
        with closing(sqlite3.connect(self.history.path)) as db, db:
            self.assertEqual(db.execute("SELECT reason, falling_truck FROM local_matches").fetchone(), ("damage", None))
            db.execute("UPDATE local_matches SET reason=NULL")
        self.assertIn("A 车耐久耗尽", self._dialog().table.item(0, 3).text())
        self.history.export_csv()
        with self.csv_path.open(encoding="utf-8-sig", newline="") as export:
            row = next(csv.DictReader(export))
        self.assertEqual((row["结果"], row["失败原因"]), ("失败", "A 车耐久耗尽"))

    def test_fall_or_explicit_interruption_takes_priority_over_zero_health(self):
        choice = DeliveryChoice("short", "hard", "A", "B")
        vehicles = (DeliveryVehicleResult("A", False, 0, 100.0), DeliveryVehicleResult("B", False, 1, 0.0))
        self.history.record("fall", choice, DeliveryResult("短途", False, 5.0, 0.0, vehicles, "B"))
        self.history.record("left", choice, DeliveryResult("短途", False, 6.0, 0.0, vehicles, reason="both_left"))
        with closing(sqlite3.connect(self.history.path)) as db:
            self.assertEqual(db.execute("SELECT reason, falling_truck FROM local_matches ORDER BY rowid").fetchall(),
                             [("fall", "B"), ("both_left", None)])
        self.history.export_csv()
        with self.csv_path.open(encoding="utf-8-sig", newline="") as export:
            reasons = {row["对局编号"]: row["失败原因"] for row in csv.DictReader(export)}
        self.assertEqual(reasons["fall"], "B 车坠落")
        self.assertNotIn("耐久耗尽", reasons["left"])

    def test_replacement_and_opener_failures_leave_a_useful_status(self):
        self.assertTrue(self._record("first"))
        previous_export = self.csv_path.read_bytes()
        dialog = self._dialog()
        with patch.object(Path, "replace", side_effect=PermissionError("CSV is open")):
            self.assertIs(self._record("second"), False)
            # Mark the previous export visibly older even on coarse timestamp filesystems.
            os.utime(self.csv_path, (1_000_000_000, 1_000_000_000))
            dialog.csv_button.click()
        self.assertIn("更新失败", dialog.csv_status.text())
        self.assertEqual(self.csv_path.read_bytes(), previous_export)
        self.assertEqual(len(self.history.rows()), 2)
        self.assertEqual(set(self.csv_path.parent.iterdir()), {self.csv_path, self.history.path})
        self.opener.assert_not_called()

        self.opener.return_value = False
        dialog.csv_button.click()
        self.assertIn("手动打开", dialog.csv_status.text())
        self.assertIn(str(self.csv_path), dialog.csv_status.text())
        with self.csv_path.open(encoding="utf-8-sig", newline="") as export:
            self.assertEqual({row["对局编号"] for row in csv.DictReader(export)}, {"first", "second"})
