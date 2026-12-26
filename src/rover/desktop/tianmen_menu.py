"""Tianmen's shared navigation, with a live UE backdrop or lightweight desktop styling."""
from time import monotonic

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)
from shiboken6 import isValid

from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_cargo import cargo_name
from rover.desktop.mountain_delivery_launch import DeliveryChoice, _DIFFICULTIES
from rover.desktop.tianmen_backdrop import MenuBackdrop
from rover.desktop.tianmen_focus import install_menu_focus
from rover.desktop.tianmen_menu_art import MenuAction, RouteSummary
from rover.desktop.tianmen_settings import SettingsPanel
from rover.desktop.tianmen_ue_style import MenuScale, draw_scene, menu_style


_CHOICES = (
    ("单人运输", "选择驾驶位，与 AI 队友协作"),
    ("同机双人", "一台电脑，两扇驾驶窗口"),
    ("局域网联机", "创建房间或加入队友"),
    ("运输记录", "查看本机和联机记录"),
    ("游戏设置", "按键、画面与声音"),
    ("退出游戏", "返回桌面"),
)

_STYLE = """
QDialog#tianmenMenu QLabel { color: #f0f6f8; }
QLabel#gold { color: #ffc259; font-weight: bold; }
QLabel#detail { background: #da20363e; border-radius: 5px; padding: 14px; }
QLabel#warning { color: #ffcf7c; }
QLabel#subtitle { color: #b8cdd1; }
QPushButton#action, QPushButton#segment, QPushButton#camera {
    color: #e8f2f3; border: 1px solid #496269; background: #ef152931;
    border-radius: 5px; padding: 8px 13px;
}
QPushButton#camera { border: 1px solid transparent; background: transparent; padding: 5px 8px; }
QPushButton#camera:checked, QPushButton#camera:hover { color: #ffc259; }
QPushButton#go { color: #0c202a; background: #ffc25c; border-radius: 5px; padding: 10px; font-weight: bold; }
QPushButton#go:hover, QPushButton#go:focus { background: #ffd68b; }
QPushButton#action:focus, QPushButton#action:hover, QPushButton#camera:focus,
QPushButton#segment:hover, QPushButton#segment:focus { border: 1px solid #ffc259; }
QPushButton#segment:checked { color: #ffca70; border: 1px solid #d8a352; background: #493e31; }
QScrollArea#lanScroll, QWidget#lanViewport { background: transparent; border: none; }
QWidget#foot { border-top: 1px solid #4a6065; }
"""


def _button(label, kind="action"):
    b = QPushButton(label, objectName=kind)
    b.setAutoDefault(False)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _column(parent, gap=10):
    layout = QVBoxLayout(parent)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(gap)
    return layout


class TransportMenu(QDialog):
    ue_requested = Signal()
    settings_applied = Signal()

    def __init__(self, routes, edition):
        super().__init__()
        if edition not in ("pyside6", "ue5"):
            raise ValueError("未知的运输入口")
        self.edition = edition
        self.immersive = edition == "ue5"
        if self.immersive:
            # A Windows dialog keeps its non-client frame and may remain in the taskbar work area.
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self._routes = {route.key: route for route in routes}
        self.choice = None
        self._dual = self._pure = False
        self._last_focus = self._drag = None
        self._frame = QImage()
        self._still = QImage()
        self._selection = {"seat": "A", "route": "short", "difficulty": "normal"}
        self._buttons = {}
        self.setObjectName("tianmenMenu")
        self.setWindowTitle("天门山运输 · " + ("UE5" if self.immersive else "轻量版"))
        self.setFont(desktop_font(15))
        self.setStyleSheet(_STYLE)
        self.setMinimumSize(740, 550)
        self.resize(1024, 640)
        self.chrome = QWidget(self)
        self._layout = _column(self.chrome, 12)
        self._content = QHBoxLayout()
        self._layout.addLayout(self._content, 1)
        self._pages = QStackedWidget()
        self._pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self._content.addWidget(self._pages)
        self._content.addStretch()
        self.account_button = _button("联机账号　│　未登录")
        if self.immersive:
            self._content.addWidget(self.account_button, 0, Qt.AlignmentFlag.AlignTop)
        self._home = self._make_home()
        self._setup = self._make_setup()
        self._settings = SettingsPanel(edition)
        self._settings.applied.connect(self._apply)
        self._settings_page = self._page("游戏设置", self._settings)
        if self.immersive:
            self._settings.tabs.currentChanged.connect(self._arrange)
        self._lan = QScrollArea(objectName="lanScroll")
        self._lan.viewport().setObjectName("lanViewport")
        self._lan.setWidgetResizable(True)
        self._exit = self._make_exit()
        self._driving = self._make_driving()
        for page in (self._home, self._setup, self._settings_page, self._lan, self._exit, self._driving):
            self._pages.addWidget(page)
        self.ue_error = QLabel(objectName="warning", wordWrap=True)
        self.ue_error.setTextFormat(Qt.TextFormat.PlainText)
        self._layout.addWidget(self.ue_error)
        self._make_footer()
        self.backdrop = None
        self._intro = QTimer(self, interval=40)
        self._intro_started = 0.
        self._cold = True
        self._failed = False
        if self.immersive:
            self.backdrop = MenuBackdrop(self)
            self.backdrop.frame_ready.connect(self._update_frame)
            self.backdrop.status.connect(self._status.setText)
            self.backdrop.failed.connect(self._scene_failed)
            self._intro.timeout.connect(self._advance_intro)
            self._hide_key = QShortcut("H", self, activated=self._toggle_ui)
            self._hide_key.setAutoRepeat(False)
        install_menu_focus(self)
        self.prepare_setup()

    def _make_home(self):
        page = QWidget()
        home = _column(page, 7)
        brand = QHBoxLayout()
        self._wordmark = QLabel("◢◣   T I A N M E N   H A U L A G E", objectName="gold")
        self._wordmark.setFont(desktop_font(12, bold=True))
        self._title = QLabel("天门山运输")
        if self.immersive:
            self._wordmark.setText('<span style="color:#ffc45c">◢◣</span>　T I A N M E N　 H A U L A G E')
            home.addWidget(self._wordmark)
        else:
            self._wordmark.setText("轻量版")
            self._wordmark.setStyleSheet("background:#244242;color:#97ded5;padding:4px 9px;border-radius:4px")
        brand.addWidget(self._title)
        if not self.immersive:
            brand.addSpacing(8)
            brand.addWidget(self._wordmark)
            brand.addStretch()
            brand.addWidget(self.account_button)
        home.addLayout(brand)
        home.addStretch(1)
        tools = QHBoxLayout()
        self._actions = []
        for index, (name, hint) in enumerate(_CHOICES):
            button = MenuAction(index, name, hint, self.immersive)
            self._actions.append(button)
            button.pointed.connect(self._highlight)
            button.installEventFilter(self)
            if index == 3:
                home.addSpacing(8)
                if self.immersive:
                    divider = QWidget()
                    divider.setStyleSheet("background: #507399a0;")
                    divider.setFixedHeight(1)
                    home.addWidget(divider)
            if self.immersive or index < 3:
                home.addWidget(button)
            else:
                tools.addWidget(button)
        if not self.immersive:
            home.addLayout(tools)
        (self.local_button, self.dual_button, self.lan_button, self.history_button,
         self.settings_button, self.exit_button) = self._actions
        self.local_button.clicked.connect(lambda: self._configure(False))
        self.dual_button.clicked.connect(lambda: self._configure(True))
        self.settings_button.clicked.connect(self._open_settings)
        self.exit_button.clicked.connect(self._confirm_exit)
        home.addStretch(1 if self.immersive else 2)
        self._hint = QLabel(objectName="subtitle")
        self._hint.setVisible(not self.immersive)
        home.addWidget(self._hint)
        return page

    def _page(self, title, widget):
        page = QWidget()
        layout = _column(page, 14)
        back = _button("←  返回主菜单", "back" if self.immersive else "action")
        back.clicked.connect(self.prepare_setup)
        if self.immersive:
            top = QHBoxLayout()
            top.addWidget(back)
            top.addStretch()
            tag = QLabel("S E T T I N G S" if title else "", objectName="pageTag")
            top.addWidget(tag)
            layout.addLayout(top)
            if not title:
                self._setup_tag = tag
        else:
            layout.addWidget(back, alignment=Qt.AlignmentFlag.AlignLeft)
        header = QLabel(title, objectName="pageTitle")
        header.setFont(desktop_font(24, bold=True))
        layout.addWidget(header)
        layout.addWidget(widget, 1)
        if not title:
            self.back_button, self._heading = back, header
        return page

    def _make_setup(self):
        body = QWidget()
        layout = _column(body, 9)
        for field, title, choices in (
            ("seat", "我的驾驶位", {"A": "A 车 · 上山", "B": "B 车 · 下山"}),
            ("route", "运输路线", {k: r.label for k, r in self._routes.items()}),
            ("difficulty", "难度", _DIFFICULTIES),
        ):
            caption = QLabel(title, objectName="subtitle")
            layout.addWidget(caption)
            if field == "seat":
                self._seat_title = caption
            row = QHBoxLayout()
            group = QButtonGroup(body)
            self._buttons[field] = {}
            for key, name in choices.items():
                button = _button(name, "segment")
                button.setCheckable(True)
                button.clicked.connect(lambda _, f=field, k=key: self.select(f, k))
                group.addButton(button)
                row.addWidget(button)
                self._buttons[field][key] = button
                button.setChecked(self._selection[field] == key)
            layout.addLayout(row)
            layout.addSpacing(4)
        self._summary = RouteSummary() if self.immersive else QLabel(objectName="detail", wordWrap=True)
        layout.addWidget(self._summary)
        self.continue_button = _button("出发", "go")
        self.continue_button.clicked.connect(self._start)
        layout.addWidget(self.continue_button)
        layout.addStretch(1)
        return self._page("", body)

    def _make_footer(self):
        self._foot = QWidget(objectName="foot")
        row = QHBoxLayout(self._foot)
        row.setContentsMargins(0, 10, 0, 0)
        self._help = QLabel(objectName="subtitle")
        row.addWidget(self._help)
        row.addStretch()
        self._status = QLabel(objectName="subtitle")
        row.addWidget(self._status)
        if self.immersive:
            group = QButtonGroup(self)
            for name in ("前侧", "侧面", "车尾"):
                button = _button(name, "camera")
                button.clicked.connect(lambda _, n=name: self.backdrop.preset(n))
                button.setCheckable(True)
                group.addButton(button)
                button.setChecked(name == "前侧")
                row.addWidget(button)
            self._camera_buttons = group
            self._pure_button = _button("纯享   H", "action")
            self._pure_button.clicked.connect(self._toggle_ui)
            row.addWidget(self._pure_button)
        self._layout.addWidget(self._foot)

    def _make_exit(self):
        panel = QWidget()
        col = _column(panel, 16)
        if self.immersive:
            col.addStretch(1)
            col.addWidget(QLabel("◢◣　 T I A N M E N　 H A U L A G E", objectName="pageTag"))
        else:
            col.addStretch()
        title = QLabel("退出天门山运输？", objectName="pageTitle")
        title.setFont(desktop_font(24, bold=True))
        col.addWidget(title)
        col.addWidget(QLabel("退出后将关闭本机创建的房间。", objectName="subtitle"))
        self.stay_button = _button("返回主菜单", "go")
        self.stay_button.clicked.connect(self.prepare_setup)
        leave = _button("退出游戏")
        leave.clicked.connect(self.reject)
        col.addWidget(self.stay_button)
        col.addWidget(leave)
        col.addStretch(5 if self.immersive else 0)
        return panel

    def _make_driving(self):
        panel = QWidget()
        col = _column(panel, 16)
        if self.immersive:
            col.addWidget(QLabel("运 输 中　 /　 I N　T R A N S I T", objectName="pageTag"))
        else:
            col.addStretch()
        self._driving_title = QLabel(objectName="pageTitle")
        self._driving_title.setFont(desktop_font(23, bold=True))
        self._mission = RouteSummary() if self.immersive else QLabel(wordWrap=True, objectName="detail")
        self.ue_stop_button = _button("结束运输并返回主菜单")
        col.addWidget(self._driving_title)
        col.addWidget(self._mission)
        col.addWidget(QLabel("驾驶窗口中按 Esc 打开菜单。", objectName="subtitle"))
        col.addWidget(self.ue_stop_button)
        col.addStretch()
        return panel

    def _apply(self):
        self.settings_applied.emit()
        self.prepare_setup()

    def _highlight(self, index):
        self._hint.setText(_CHOICES[index][1] if self.immersive else "单人和同机双人可离线游玩，局域网联机需要登录。")

    def _confirm_exit(self):
        self._go(self._exit)
        self.stay_button.setFocus()

    def _open_settings(self):
        self._settings.reload()
        self._go(self._settings_page)
        self._settings.tabs.tabBar().setFocus()

    def _configure(self, dual):
        self._dual = dual
        if self.immersive:
            self._setup_tag.setText("L O C A L　D U O" if dual else "S O L O")
        self._heading.setText("同机双人" if dual else "单人运输")
        self._seat_title.setText("先操作的窗口" if dual else "我的驾驶位")
        self.continue_button.setText("开启双窗" if dual else "出发")
        self._go(self._setup)
        self._buttons["seat"][self._selection["seat"]].setFocus()
        self._describe()

    def select(self, field, value):
        self._buttons[field][value].setChecked(True)
        self._selection[field] = value
        self._describe()

    def current_choice(self):
        seat = self._selection["seat"]
        return DeliveryChoice(self._selection["route"], self._selection["difficulty"],
                              None if self._dual else ("B" if seat == "A" else "A"), seat)

    def _describe(self):
        choice = self.current_choice()
        route = self._routes[choice.route]
        a = choice.host_truck == "A"
        stations = (route.start_label, "山顶工程站")
        if not a and not self._dual:
            stations = stations[::-1]
        task = (f"先操作 {choice.host_truck} 车" if self._dual else "满载上山卸货" if a else "空载下山装货")
        if self.immersive:
            detail = f"{route.length_m:,.0f} 米　·　{cargo_name(choice.route)}　·　{task}"
            for summary in (self._summary, self._mission):
                summary.describe(*stations, detail)
        else:
            trip = (" ⇄ " if self._dual else " → ").join(stations)
            self._summary.setText(f"{trip}　·　{task}\n{route.length_m:.0f} 米　·　{cargo_name(choice.route)}")
            self._mission.setText(self._summary.text())
        if self.backdrop:
            self.backdrop.empty = not a and not self._dual

    def _start(self):
        self.choice = self.current_choice()
        if self.immersive:
            self.ue_requested.emit()
        else:
            self.accept()

    def show_ue_drive(self):
        self.stop_backdrop()
        self._go(self._driving)
        self._driving_title.setText(f"{self._heading.text()}　·　{self.choice.difficulty_label}")
        self.ue_stop_button.setText("结束运输并返回主菜单")
        self.ue_stop_button.setEnabled(True)
        return self.choice

    def show_lan_page(self, dialog):
        previous = self._lan.takeWidget()
        if previous and previous is not dialog:
            previous.hide()
            previous.deleteLater()
        dialog.setParent(self._lan.viewport(), Qt.WindowType.Widget)
        self._lan.setWidget(dialog)
        install_menu_focus(dialog)
        self._go(self._lan)
        dialog.show()
        self._lan.verticalScrollBar().setValue(0)
        focus = dialog.focusWidget()
        if not focus or not focus.isVisible() or not focus.isEnabled():
            focus = next((b for b in dialog.findChildren(QPushButton)
                          if b.isVisible() and b.isEnabled()), dialog)
        focus.setFocus()

    def _go(self, page):
        if self._pure:
            # A network reply can replace the focused form while the overlay is hidden.
            self._last_focus = None
            self._toggle_ui()
        self._pages.setCurrentWidget(page)
        self.account_button.setVisible(page is self._home)
        self.ue_error.hide()
        self._foot.setVisible(page is not self._driving)
        if self.immersive:
            self._pure_button.setVisible(page is not self._exit)
            self._hide_key.setEnabled(page in (self._home, self._setup, self._settings_page))
        self._help.setText("↑ ↓  选择      Enter  确认      Esc  退出" if page is self._home
                           else "Esc  返回" if page is self._lan else "Esc  返回主菜单")
        self._arrange()
        self.update()

    def prepare_setup(self):
        self.choice = None
        self._still = QImage()
        self._go(self._home)
        self._highlight(0)
        self.local_button.setFocus()
        if self.backdrop:
            self.backdrop.empty = False
            if self.isVisible():
                self._start_backdrop()

    def showEvent(self, event):
        super().showEvent(event)
        if self.immersive and self._pages.currentWidget() is not self._driving:
            self._start_backdrop()

    def _start_backdrop(self):
        if self._failed:
            return
        if self._frame.isNull() and not self._intro.isActive():
            self._intro_started = monotonic()
            self.chrome.hide()
            self._hide_key.setEnabled(False)
            self._intro.start()
            self.update()
        # showEvent can precede the native fullscreen resize on Windows.
        size = self.screen().size() if self.isFullScreen() else self.size()
        ratio = self.devicePixelRatioF()
        self.backdrop.start(round(size.width() * ratio), round(size.height() * ratio))

    def stop_backdrop(self):
        if self.backdrop:
            self._finish_intro()
            self._failed = False
            self.backdrop.stop()
            # Both LAN and local play can close the scene process before settlement.
            if not self._frame.isNull():
                self._still = self._frame
            self._frame = QImage()
            self._status.clear()
            self.update()

    def _update_frame(self, image):
        if image.isNull() or self._failed:
            return
        self._frame = image
        self._still = QImage()
        if not self._intro.isActive():
            self.update()

    def _advance_intro(self):
        if not self._intro.isActive():
            return
        elapsed = monotonic() - self._intro_started
        if not self._frame.isNull() and (not self._cold or elapsed >= 2):
            self._finish_intro()
        elif elapsed >= 60:
            self.backdrop.stop()
            self._scene_failed("车辆场景载入超时，请检查 UE5 试驾包。")
        else:
            self.update()

    def _finish_intro(self):
        if self._intro.isActive():
            self._intro.stop()
            self._cold = False
            self.chrome.show()
            self._hide_key.setEnabled(self._pages.currentWidget() in (self._home, self._setup, self._settings_page))
            if self._pages.currentWidget() is self._home:
                self.local_button.setFocus()
            self.update()

    def _scene_failed(self, message):
        self._failed = True
        self._finish_intro()
        if self._pure:
            self._toggle_ui()
        self._status.clear()
        self.ue_error.setText(message)
        self.ue_error.show()

    def _toggle_ui(self):
        if not self.immersive or self._intro.isActive():
            return
        self._pure = not self._pure
        if self._pure:
            self._last_focus = self.focusWidget()
            self._hide_key.setEnabled(True)
            self.chrome.hide()
            self.setFocus()
        else:
            self.chrome.show()
            self._hide_key.setEnabled(self._pages.currentWidget() is not self._lan)
            if self._last_focus is not None and isValid(self._last_focus) and self._last_focus.isVisible():
                self._last_focus.setFocus()
            self._last_focus = None
        self.update()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.KeyPress and obj in self._actions:
            if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down):
                step = 1 if event.key() == Qt.Key.Key_Down else -1
                actions = [b for b in self._actions if b.isVisible() and b.isEnabled()]
                if obj in actions:
                    actions[(actions.index(obj) + step) % len(actions)].setFocus()
                return True
        return super().eventFilter(obj, event)

    def keyPressEvent(self, event):
        if self._intro.isActive():
            if event.key() == Qt.Key.Key_Escape:
                self.reject()
            return
        page = self._pages.currentWidget()
        if (event.key() == Qt.Key.Key_H and self.immersive and not event.isAutoRepeat()
                and page not in (self._exit, self._driving)):
            self._toggle_ui()
            return
        if self._pure:
            if event.key() == Qt.Key.Key_Escape:
                self._toggle_ui()
            return
        if event.key() == Qt.Key.Key_Escape:
            if page is self._home:
                self._confirm_exit()
            elif page is self._lan and self._lan.widget():
                self._lan.widget().reject()
            elif page is not self._driving:
                self.prepare_setup()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if self.backdrop and not self._intro.isActive() and event.button() == Qt.MouseButton.LeftButton:
            self._drag = event.globalPosition()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            change = event.globalPosition() - self._drag
            self._drag = event.globalPosition()
            self.backdrop.orbit(change.x(), change.y())
            if button := self._camera_buttons.checkedButton():
                self._camera_buttons.setExclusive(False)
                button.setChecked(False)
                self._camera_buttons.setExclusive(True)

    def mouseReleaseEvent(self, event):
        self._drag = None
        super().mouseReleaseEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange()

    def _arrange(self):
        w, h = self.width(), self.height()
        if self.immersive:
            self._arrange_ue(w, h)
            return
        scale = min(2., w / 1024, h / 640)
        pad = int(w * .05)
        self.chrome.setGeometry(self.rect())
        self._layout.setContentsMargins(pad, int(h * .054), pad, int(h * .048))
        home = self._pages.currentWidget() is self._home
        width = w - pad * 2
        self._pages.setFixedWidth(width if home else min(width, 720))
        self.setFont(desktop_font(14))
        self._settings.setFont(desktop_font(14))
        self._heading.setFont(desktop_font(24, bold=True))
        self._wordmark.setFont(desktop_font(12, bold=True))
        self._setup.layout().setSpacing(14)
        self._summary.parentWidget().layout().setSpacing(10)
        self.continue_button.setMinimumHeight(43)
        for options in self._buttons.values():
            for button in options.values():
                button.setMinimumHeight(40)
        self._title.setFont(desktop_font(round(27 * scale), bold=True))
        for action in self._actions:
            size = 70 if action.index < 3 else 52
            action.setFixedHeight(round(size * min(1.45, scale)))

    def _arrange_ue(self, w, h):
        s = MenuScale(w, h)
        page = self._pages.currentWidget()
        home = page is self._home
        pad = round(w * .0455)
        self.chrome.setGeometry(self.rect())
        self._layout.setContentsMargins(pad, round(w * (.039 if home else .029)), pad, s.px(43))
        self._layout.setSpacing(s.px(24, 5))
        width = max(450, int(w * .367))
        if home:
            width = max(235, int(w * .258))
        elif page is self._lan:
            width = max(510, int(w * .375))
            if self._lan.widget() is not None:
                from rover.desktop.tianmen_lan_style import style_lan_page
                style_lan_page(self._lan.widget(), w, h)
        elif page is self._settings_page:
            width = max(650, int(w * .68)) if self._settings.tabs.currentIndex() == 0 else max(490, int(w * .42))
        self._pages.setFixedWidth(min(w - pad * 2, width))
        sheet = menu_style(s)
        if self.styleSheet() != sheet:
            self.setStyleSheet(sheet)
        self.setFont(s.font("body"))
        self._title.setFont(s.font("title", True))
        self._wordmark.setFont(s.font("hint", True))
        self._home.layout().setSpacing(s.px(13, 4))
        for action in self._actions:
            big = action.index < 3
            action.setFont(s.font("action" if big else "body", big))
            action.setFixedHeight(s.px(124, 40) if big else s.px(83, 31))
        self.account_button.setFont(s.font("hint"))
        self._status.setFont(s.font("hint"))
        self._help.setFont(s.font("body"))
        self._foot.layout().setContentsMargins(0, s.px(23, 6), 0, 0)
        for button in self._foot.findChildren(QPushButton):
            button.setFont(s.font("hint"))
        self._setup.layout().setSpacing(s.px(34, 7))
        self._summary.parentWidget().layout().setSpacing(s.px(22, 6))
        for block in (self._setup, self._exit, self._driving, self._settings_page):
            if block in (self._exit, self._driving):
                block.layout().setSpacing(s.px(32, 10))
            for label in block.findChildren(QLabel):
                if label.objectName() == "pageTitle":
                    label.setFont(s.font("heading", True))
                elif label.objectName() == "pageTag":
                    label.setFont(s.font("hint", True))
                elif block is not self._settings_page:
                    label.setFont(s.font("body"))
            for back in block.findChildren(QPushButton, "back"):
                back.setFont(s.font("body"))
        for summary in (self._summary, self._mission):
            summary.arrange(s)
        for options in self._buttons.values():
            for button in options.values():
                button.setFont(s.font("option", True))
                button.setMinimumHeight(s.px(100, 34))
        for button in self._exit.findChildren(QPushButton) + [self.continue_button]:
            button.setFont(s.font("action", True))
            button.setMinimumHeight(s.px(108, 40))
        self.ue_stop_button.setFont(s.font("option", True))
        self.ue_stop_button.setMinimumHeight(s.px(94, 37))
        if page is self._settings_page:
            self._settings.style_ue(s)

    def _paint_intro(self, p):
        """An independent loading view; never resize, crop or tint the first UE frame."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        sky = QLinearGradient(0, 0, self.width(), self.height() * .5)
        sky.setColorAt(0, QColor("#07131c"))
        sky.setColorAt(.63, QColor("#183941"))
        sky.setColorAt(1, QColor("#437174"))
        p.fillRect(self.rect(), sky)
        p.scale(self.width() / 1024, self.height() / 640)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#ffcd77"))
        p.drawEllipse(QPointF(782, 220), 69 * self.height() * 1.6 / self.width(), 69)
        for color, ridge in (
            ("#2a5057", ((0, 410), (372, 354), (538, 227), (625, 269), (738, 191), (819, 251), (1024, 144))),
            ("#183740", ((0, 454), (392, 334), (552, 390), (690, 288), (741, 326), (880, 221), (1024, 288))),
            ("#112c33", ((0, 408), (222, 477), (391, 422), (538, 459), (749, 353), (842, 411), (1024, 333))),
            ("#091d26", ((0, 507), (179, 444), (450, 543), (657, 462), (821, 517), (1024, 430))),
        ):
            p.setBrush(QColor(color))
            p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in (*ridge, (1024, 640), (0, 640))]))

        road = QPainterPath(QPointF(774, 349))
        road.cubicTo(905, 383, 578, 401, 748, 441)
        road.cubicTo(1020, 505, 404, 476, 582, 657)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#3b5c5e"), 9))
        p.drawPath(road)
        p.setPen(QPen(QColor("#ffc25c"), 2, Qt.PenStyle.DashLine))
        p.drawPath(road)

        p.resetTransform()
        unit = min(self.width() / 1024, self.height() / 640)
        p.translate(self.width() * .105, self.height() * .45)
        p.scale(unit, unit)
        p.setPen(QColor("#ffc25c"))
        p.setFont(desktop_font(13, bold=True))
        p.drawText(1, -62, "T I A N M E N    H A U L A G E")
        p.setPen(QColor("#f2f6f6"))
        p.setFont(desktop_font(53, bold=True))
        p.drawText(0, 0, "天门山运输")
        p.setFont(desktop_font(15))
        p.drawText(1, 72, "正在载入车辆场景…")
        p.fillRect(QRectF(1, 33, 264, 3), QColor("#35545c"))
        position = (monotonic() - self._intro_started) % 2
        p.fillRect(QRectF(1 + 200 * (1 - abs(position - 1)), 33, 64, 3), QColor("#ffc25c"))

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#102125"))
        if self._intro.isActive():
            self._paint_intro(p)
            p.end()
            return
        if self.immersive:
            draw_scene(p, self, self._frame if not self._frame.isNull() else self._still)
            if not self._pure:
                home = self._pages.currentWidget() is self._home
                shade = QLinearGradient(0, 0, self.width() * (.62 if home else .85), 0)
                shade.setColorAt(0, QColor("#ff06151d"))
                shade.setColorAt(.42, QColor("#e808161e"))
                shade.setColorAt(.58, QColor("#c008171e"))
                shade.setColorAt(1, QColor("#0008171e"))
                p.fillRect(self.rect(), shade)
                bottom = QLinearGradient(0, 0, 0, self.height())
                bottom.setColorAt(0, QColor("#2907161d"))
                bottom.setColorAt(.15, QColor("#0007161d"))
                bottom.setColorAt(.78, QColor("#0007161d"))
                bottom.setColorAt(.955, QColor("#bc07161d"))
                bottom.setColorAt(1, QColor("#07161d"))
                p.fillRect(self.rect(), bottom)
        p.end()
