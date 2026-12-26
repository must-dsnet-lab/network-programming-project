"""Edition-specific driver controls and preferences for the two desktop launchers."""

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea,
    QSlider, QTabWidget, QVBoxLayout, QWidget,
)

from rover.desktop.appearance import desktop_font
from rover.desktop.tianmen_focus import install_menu_focus
from rover.desktop.tianmen_ue_style import MenuScale, menu_style


_PRESETS = {
    "ue5": {"epic": "最高", "high": "高", "medium": "中"},
    "pyside6": {"auto": "自动", "gpu": "硬件加速", "software": "软件绘制"},
}
_STYLE = """
    QDialog#keyGuide { background: #132629; }
    QLabel { color: #e6efeb; }
    QLabel#groupTitle { color: #ffc46b; font-weight: bold; padding-top: 6px; }
    QLabel#keycap { background: #273f43; color: #f0f8f6; padding: 4px 8px;
        border: 1px solid #406064; border-radius: 4px; font-weight: bold; }
    QLabel#hint { color: #b7cfcb; }
    QLabel#error { color: #ffc46b; }
    QScrollArea, QWidget#keyRows { background: #122529; border: none; }
    QScrollBar:vertical { background: #1b3033; width: 10px; }
    QScrollBar::handle:vertical { background: #66898a; border-radius: 4px; min-height: 30px; }
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: #1b3033; }
    QTabWidget::pane { border: 1px solid #385356; background: #122529; }
    QTabBar::tab { background: #203639; color: #c8dcd8; padding: 8px 22px;
        border: 1px solid #385356; border-bottom: 2px solid transparent; }
    QTabBar::tab:selected { background: #293d3e; color: #ffc46b; border-bottom-color: #ffc46b; }
    QTabBar::tab:hover { background: #345152; }
    QTabBar::tab:selected:focus { background: #ffc45c; color: #071a21; border-color: #ffc45c; }
    QPushButton { background: #21393d; color: #ecf4ed; border: 1px solid #466164;
        border-radius: 5px; padding: 8px 12px; }
    QPushButton:hover, QPushButton:focus { border-color: #ffc46b; }
    QPushButton:checked { color: #ffcd7c; border-color: #ffc46b; background: #34413b; }
    QPushButton#applySettings { background: #ffc15e; color: #122529; font-weight: bold; }
    QPushButton#applySettings:hover { background: #ffd58f; }
    QSlider::groove:horizontal { height: 5px; background: #426166; border-radius: 2px; }
    QSlider::sub-page:horizontal { background: #ffc15e; border-radius: 2px; }
    QSlider::handle:horizontal { width: 16px; background: #ffda95; margin: -6px 0; border-radius: 8px; }
"""


def _preferences() -> QSettings:
    return QSettings("Rover", "TianmenDelivery")


def load_settings(edition: str) -> tuple[str, int]:
    presets = _PRESETS[edition]
    settings = _preferences()
    selection = settings.value(f"display/{edition}")
    if not isinstance(selection, str) or selection not in presets:
        selection = next(iter(presets))
    if edition == "pyside6":
        return selection, 100
    try:
        volume = int(settings.value("audio/ue5", 100))
    except (TypeError, ValueError, OverflowError):
        volume = 100
    return selection, max(0, min(100, volume))


def key_sections(edition: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Only list controls available from the delivery entry, excluding sandbox hotkeys."""
    ue = edition == "ue5"
    steering = [
        ("A / D", "向左或向右转向，按得越久角度越大"),
        ("鼠标右键", "按住保舵，松开方向键和右键后逐渐回正"),
    ] if ue else [
        ("↑ + ← / →", "先按住 ↑，再按 ← 或 → 转动方向盘"),
        ("↑", "保持舵角，松开后逐渐回正"),
        ("X", "立即回正方向盘"),
        ("左键拖动", "在本车驾驶室拖动方向盘，松手回正"),
        ("G", "切换自动挡"),
        ("1 / 2 / 3", "选择一、二、三挡"),
        ("N", "切换空挡滑行"),
    ]
    views = [
        ("F", "切换驾驶室和第三人称"),
        ("左键拖动", "在第三人称下环视车辆"),
        ("V", "打开或收起全图"),
        ("左键拖动", "在全图上平移"),
        ("右键拖动", "在全图上旋转并调整俯仰"),
        ("滚轮", "缩放全图"),
        ("C", "当前视角回正，全图恢复初始构图" if ue else "回到跟车视角，全图中重置构图"),
    ]
    views += ([("移动鼠标", "在驾驶室转头观察"), ("N", "收起或展开驾驶室导航屏")]
              if ue else [("Tab", "切换观察 A 车或 B 车，驾驶权不变")])
    menu = [
        ("Esc", "本机暂停整局，联机打开菜单并制动本车"),
        ("↑ / ↓", "在行车菜单中切换选项"),
        ("Enter", "确认行车菜单中选中的操作"),
    ]
    menu += ([
        ("H", "在主菜单隐藏或恢复界面，保持原镜头"),
        ("左键拖动", "在菜单背景环视车辆"),
    ] if ue else [("R", "本机运输中确认后重新开始")])
    recovery = [
        ("R", "提示可重连时，重连本局"),
        ("Enter", "仅收到本车锁定提示时，确认复位并重连"),
    ] if ue else [("点击按钮", "按本车提示选择重连本局或复位并重连")]
    return [
        ("行驶与装卸", [
            ("W / S", "前进或倒车，反向输入时先减速"),
            ("空格", "行车制动"),
            ("Shift", "点按提高限速，长按逐级降低"),
            ("P", "停稳后驻车，再按解除驻车"),
            ("E" if ue else "L", "整车进站并驻车后，A 车卸货、B 车装货"),
        ]),
        ("转向" if ue else "转向与挡位", steering),
        ("驾驶视角与全图", views),
        ("菜单", menu),
        ("联机恢复", recovery + [("P", "复位后确认环境安全，再解除驻车")]),
    ]


def _guide(edition: str) -> QScrollArea:
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    body = QWidget(objectName="keyRows")
    if edition == "ue5":
        columns = QHBoxLayout(body)
        columns.setContentsMargins(0, 0, 0, 0)
        columns.setSpacing(12)
        panes = [QWidget(objectName="keyPane") for _ in range(2)]
        for pane in panes:
            columns.addWidget(pane, 1)
        grids = [QGridLayout(pane) for pane in panes]
    else:
        grids = [QGridLayout(body)]
    for grid in grids:
        grid.setContentsMargins(11, 7, 11, 13)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
    for index, (title, items) in enumerate(key_sections(edition)):
        # Keep steering and the driving menu together opposite the view controls.
        grid = grids[1] if edition == "ue5" and index in (2, 4) else grids[0]
        grid.addWidget(QLabel(title, objectName="groupTitle"), grid.rowCount(), 0, 1, 2)
        for key, description in items:
            row = grid.rowCount()
            cap = QLabel(key, objectName="keycap", alignment=Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(cap, row, 0)
            grid.addWidget(QLabel(description, wordWrap=True), row, 1)
    for grid in grids:
        grid.setRowStretch(grid.rowCount(), 1)
    scroll.setWidget(body)
    return scroll


def show_key_guide(parent: QWidget, edition: str = "pyside6") -> QDialog:
    """Keep the room event loop live, and yield when a disconnect closes the menu."""
    dialog = QDialog(parent, objectName="keyGuide")
    dialog.setWindowTitle("按键说明")
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    dialog.setStyleSheet(_STYLE)
    dialog.setFont(desktop_font(14))
    dialog.resize(480, min(544, parent.screen().availableGeometry().height() - 72))
    layout = QVBoxLayout(dialog)
    layout.addWidget(_guide(edition), 1)
    back = QPushButton("返回菜单", objectName="applySettings")
    back.clicked.connect(dialog.reject)
    layout.addWidget(back)
    if isinstance(parent, QDialog):
        parent.finished.connect(dialog.reject)
    install_menu_focus(dialog)
    dialog.open()
    return dialog


class SettingsPanel(QWidget):
    applied = Signal()

    def __init__(self, edition: str, parent: QWidget | None = None):
        super().__init__(parent)
        self.edition = edition
        self.setFont(desktop_font(14))
        self.setStyleSheet(_STYLE)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs, 1)
        self.guide = _guide(edition)
        self.tabs.addTab(self.guide, "按键")
        self._add_display()
        self._add_audio()
        self.error = QLabel("设置保存失败，请检查本机配置权限。", objectName="error", wordWrap=True)
        self.error.hide()
        layout.addWidget(self.error)
        self.apply_button = QPushButton("应用并返回", objectName="applySettings")
        self.apply_button.setAutoDefault(False)
        self.apply_button.clicked.connect(self._apply)
        layout.addWidget(self.apply_button)
        self.reload()

    def style_ue(self, s: MenuScale) -> None:
        """Scale both the visible tab and the hidden ones before switching."""
        guide = self.tabs.currentIndex() == 0
        self.layout().setAlignment(Qt.AlignmentFlag(0) if guide else Qt.AlignmentFlag.AlignTop)
        self.layout().setSpacing(s.px(26, 7))
        self.tabs.setMaximumHeight(16777215 if guide else s.px(516, 235))
        bar = self.tabs.tabBar()
        bar.setExpanding(True)
        bar.setFont(s.font("option", True))
        sheet = menu_style(s) + f"""
        QTabWidget::pane, QScrollArea, QWidget#keyRows {{ background:transparent; border:0; }}
        QTabWidget::tab-bar {{ alignment:left; }}
        QTabBar::tab {{ background:#152d37; color:#e8f3f5; border:1px solid #45616a;
            font-size:{s.body}px; font-weight:bold;
            padding:{s.px(18,5)}px {s.px(50,14)}px; margin-right:{s.px(9,3)}px; }}
        QTabBar::tab:selected {{ background:#493e2e; color:#ffc45c; border-color:#dba353; }}
        QTabBar::tab:selected:focus {{ background:#ffc45c; color:#071a21; border-color:#ffc45c; }}
        QWidget#keyPane, QWidget#preferencePane {{ background:#ed142d36; border-radius:{s.px(12,4)}px; }}
        QLabel#groupTitle {{ color:#ffcb70; padding-top:{s.px(9,3)}px; }}
        QLabel#keycap {{ background:#24434c; color:#f5fcfc; border:1px solid #52727a;
            padding:{s.px(5,2)}px {s.px(12,4)}px; border-radius:{s.px(6,3)}px; }}
        QLabel#hint {{ color:#b6d0d2; }}
        QLabel#error {{ color:#ffbd83; }}
        QScrollBar:vertical {{ background:#10242c; width:10px; }}
        QScrollBar::handle:vertical {{ background:#54777a; min-height:20px; }}
        QSlider::groove:horizontal {{ height:6px; background:#426166; }}
        QSlider::sub-page:horizontal {{ background:#ffc45c; height:6px; }}
        QSlider::handle:horizontal {{ width:18px; background:#ffda95; margin:-6px 0; border-radius:8px; }}
        QSlider:focus::handle:horizontal {{ background:#ffc45c; border:2px solid #fff0c2; }}
        """
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)
        for pane in self.findChildren(QWidget, "preferencePane"):
            margin = s.px(36, 12)
            pane.layout().setContentsMargins(margin, margin, margin, margin)
            pane.layout().setSpacing(s.px(30, 9))
        for pane in self.guide.findChildren(QWidget, "keyPane"):
            margin = s.px(28, 10)
            pane.layout().setContentsMargins(margin, margin // 2, margin, margin)
            pane.layout().setVerticalSpacing(s.px(12, 4))
        for label in self.findChildren(QLabel):
            role = label.objectName()
            tier = {"keycap": "hint", "hint": "hint", "groupTitle": "option"}.get(role, "body")
            label.setFont(s.font(tier, role in ("groupTitle", "keycap")))
        for button in self.presets.values():
            button.setFont(s.font("option", True))
            button.setMinimumHeight(s.px(100, 36))
        self.apply_button.setFont(s.font("action", True))
        self.apply_button.setMinimumHeight(s.px(100, 38))

    def _add_display(self) -> None:
        page = QWidget(objectName="preferencePane")
        self.tabs.addTab(page, "画面")
        rows = QVBoxLayout(page)
        rows.setContentsMargins(16, 14, 16, 14)
        rows.setSpacing(13)
        ue = self.edition == "ue5"
        rows.addWidget(QLabel("画质预设" if ue else "渲染方式", objectName="groupTitle"))
        choices = QHBoxLayout()
        rows.addLayout(choices)
        self.presets: dict[str, QPushButton] = {}
        self._group = QButtonGroup(self)
        for key, label in _PRESETS[self.edition].items():
            button = QPushButton(label, checkable=True, autoDefault=False)
            self._group.addButton(button)
            self.presets[key] = button
            choices.addWidget(button, 1)
        description = ("默认使用最高画质。帧率不稳定时可尝试降低一档。" if ue else
                       "自动模式优先使用硬件加速。显卡不兼容时可选择软件绘制。")
        rows.addWidget(QLabel(description, wordWrap=True))
        rows.addWidget(QLabel("应用后，下次进入运输时生效。", objectName="hint"))
        rows.addStretch(1)

    def _add_audio(self) -> None:
        page = QWidget(objectName="preferencePane")
        self.tabs.addTab(page, "声音")
        rows = QVBoxLayout(page)
        rows.setContentsMargins(16, 14, 16, 14)
        rows.setSpacing(13)
        self.volume = None
        if self.edition == "ue5":
            heading = QHBoxLayout()
            heading.addWidget(QLabel("主音量", objectName="groupTitle"))
            heading.addStretch(1)
            amount = QLabel()
            heading.addWidget(amount)
            rows.addLayout(heading)
            self.volume = QSlider(Qt.Orientation.Horizontal)
            self.volume.setAccessibleName("主音量")
            self.volume.setRange(0, 100)
            self.volume.valueChanged.connect(lambda v: amount.setText(f"{v}%"))
            amount.setText("0%")
            rows.addWidget(self.volume)
            rows.addWidget(QLabel("应用后，下次进入运输时生效。", objectName="hint"))
        else:
            rows.addWidget(QLabel("轻量版目前通过画面提示驾驶和联机状态，暂无独立音效。", wordWrap=True))
        rows.addStretch(1)

    def reload(self) -> None:
        preset, volume = load_settings(self.edition)
        self.presets[preset].setChecked(True)
        if self.volume is not None:
            self.volume.setValue(volume)
        self.tabs.setCurrentIndex(0)
        self.guide.verticalScrollBar().setValue(0)
        self.error.hide()

    def _apply(self) -> None:
        settings = _preferences()
        choice = next(key for key, button in self.presets.items() if button.isChecked())
        settings.setValue(f"display/{self.edition}", choice)
        if self.volume is not None:
            settings.setValue("audio/ue5", self.volume.value())
        settings.sync()
        if settings.status() != QSettings.Status.NoError:
            self.error.show()
            return
        self.applied.emit()
