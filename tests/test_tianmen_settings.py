from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QSlider

from rover.desktop import tianmen_settings as settings
from tests.qt_fixture import dispose_widget


class TestDriverPreferences(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.store = QSettings(str(folder / "test.ini"), QSettings.Format.IniFormat)
        self.enterContext(patch.object(settings, "_preferences", return_value=self.store))

    def panel(self, edition):
        widget = settings.SettingsPanel(edition)
        self.addCleanup(dispose_widget, widget)
        widget.resize(440, 342)
        widget.show()
        self.app.processEvents()
        self.assertLessEqual(widget.minimumSizeHint().width(), 440)
        self.assertEqual(widget.tabs.tabText(widget.tabs.currentIndex()), "按键")
        self.assertEqual(widget.guide.horizontalScrollBar().maximum(), 0)
        self.assertGreater(widget.guide.verticalScrollBar().maximum(), 0)
        return widget

    def test_changes_are_per_entry_and_only_saved_after_apply(self):
        ue = self.panel("ue5")
        self.assertEqual(settings.load_settings("ue5"), ("epic", 100))
        self.assertEqual(settings.load_settings("pyside6"), ("auto", 100))
        ue.presets["medium"].click()
        ue.volume.setValue(30)
        self.assertEqual(settings.load_settings("ue5"), ("epic", 100))
        ue.reload()
        self.assertTrue(ue.presets["epic"].isChecked())
        self.assertEqual(ue.volume.value(), 100)
        seen = []
        ue.applied.connect(lambda: seen.append(settings.load_settings("ue5")))
        ue.presets["high"].click()
        ue.volume.setValue(0)
        ue.apply_button.click()
        self.assertEqual(seen, [("high", 0)])
        lite = self.panel("pyside6")
        self.assertIsNone(lite.findChild(QSlider))
        lite.presets["software"].click()
        lite.apply_button.click()
        self.assertEqual(settings.load_settings("pyside6"), ("software", 100))
        self.assertEqual(settings.load_settings("ue5"), ("high", 0))

    def test_invalid_values_cannot_escape_supported_preferences(self):
        self.store.setValue("display/ue5", "invalid")
        self.store.setValue("audio/ue5", "NaN")
        self.assertEqual(settings.load_settings("ue5"), ("epic", 100))
        self.store.setValue("audio/ue5", -20)
        self.assertEqual(settings.load_settings("ue5"), ("epic", 0))
        self.store.setValue("audio/ue5", 300)
        self.assertEqual(settings.load_settings("ue5"), ("epic", 100))

    def test_key_guide_distinguishes_delivery_and_editor_trial_shortcuts(self):
        for edition in ("ue5", "pyside6"):
            sections = settings.key_sections(edition)
            rows = [(key, desc) for _, group in sections for key, desc in group]
            keys = {key for key, _ in rows}
            for key in ("W / S", "空格", "Shift", "Esc", "P", "F", "V", "C", "滚轮", "N", "R"):
                self.assertIn(key, keys)
            text = " ".join(desc for _, desc in rows)
            if edition == "ue5":
                self.assertIn("E", keys)
                self.assertIn("H", keys)
                self.assertIn("Enter", keys)
                self.assertIn("复位", text)
                self.assertIn("导航", text)
                self.assertNotIn("Tab", keys)
            else:
                self.assertIn("Tab", keys)
                self.assertIn("L", keys)
                self.assertIn("↑", keys)
                self.assertIn("X", keys)
                self.assertIn("空挡", text)
                self.assertNotIn("H", keys)

    def test_dismissing_room_menu_closes_guide_too(self):
        parent = QDialog()
        self.addCleanup(dispose_widget, parent)
        parent.show()
        guide = settings.show_key_guide(parent)
        self.assertTrue(guide.isVisible())
        self.assertIn("↑", {item.text() for item in guide.findChildren(QLabel)})
        parent.reject()
        self.assertFalse(guide.isVisible())
