"""Low-poly roadside scenery and pavement markings for the delivery stations."""

from functools import cache
from math import ceil
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from rover.desktop.appearance import desktop_font

if TYPE_CHECKING:
    from rover.core.mountain_road import MountainRoad
    from rover.core.tianmen_delivery import DeliveryRoute
    from rover.desktop.mountain_view import _Face


@cache
def _station_sign(label: str, worksite: bool) -> QImage:
    image = QImage(504, 180, QImage.Format.Format_RGB32)
    image.fill(QColor("#234745" if worksite else "#423822"))
    ink = QColor("#abd9c9" if worksite else "#f7ce87")
    with QPainter(image) as painter:
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.setPen(ink)
        painter.drawRect(QRectF(8, 8, 488, 164))
        painter.fillRect(QRectF(28, 27, 64, 126), ink)
        painter.setPen(QColor("#23342e"))
        painter.setFont(desktop_font(40, bold=True))
        painter.drawText(QRectF(28, 27, 64, 126), Qt.AlignmentFlag.AlignCenter, "卸" if worksite else "装")
        painter.setPen(QColor("#faf5e7"))
        painter.setFont(desktop_font(50, bold=True))
        painter.drawText(QRectF(115, 30, 365, 67), Qt.AlignmentFlag.AlignVCenter, label)
        painter.setPen(ink)
        painter.setFont(desktop_font(29))
        caption = "工程卸料区" if worksite else "碎石装车区"
        painter.drawText(QRectF(118, 102, 362, 40), Qt.AlignmentFlag.AlignVCenter, caption)
    return image


def delivery_station_faces(road: "MountainRoad", route: "DeliveryRoute", face: "type[_Face]") -> "list[_Face]":
    faces = []

    def road_vertex(station, lateral, height):
        point = road.at(station)
        return (*point.offset_xy(lateral), point.z_m + height)

    def edge_vertex(station, outward, height, side=1):
        right, left = road.bounds(station)
        edge = left if side == 1 else right
        return road_vertex(station, edge + side * outward, height)

    def ground_marking(vertices, color):
        faces.append(face(tuple(road_vertex(s, lateral, 0.045) for s, lateral in vertices), QColor(color), -0.28))

    def box(start, end, inner, outer, bottom, top, color, *, side=1):
        corners = ((start, inner), (end, inner), (end, outer), (start, outer))
        base = [edge_vertex(s, offset, bottom, side) for s, offset in corners]
        cover = [edge_vertex(s, offset, top, side) for s, offset in corners]
        paint = QColor(color)
        faces.append(face(tuple(cover), paint.lighter(116)))
        for i, shade in enumerate((106, 93, 83, 95)):
            j = (i + 1) % 4
            faces.append(face((base[i], base[j], cover[j], cover[i]), paint.lighter(shade)))

    def aggregate(station):
        corners = ((station - 1.9, 0.76), (station + 1.7, 0.70), (station + 2.0, 2.72),
                   (station - 0.6, 3.28), (station - 2.1, 2.12))
        footprint = [edge_vertex(s, q, 0.16) for s, q in corners]
        tip = edge_vertex(station + 0.35, 1.98, 1.68)
        for i, color in enumerate(("#a49e8a", "#8d8979", "#9f9885", "#c2b69d", "#b4ab95")):
            faces.append(face((footprint[i], footprint[(i + 1) % 5], tip), QColor(color)))

    for worksite, center, label in ((False, route.start_m, route.start_label), (True, route.end_m, "山顶工点")):
        paint = "#8bc9ba" if worksite else "#f4c779"
        near, far = route.station_zone(worksite=worksite)
        # Break the long decals into road-sized sections so painted guides sit on the graded deck.
        for lateral in (-2.7, 2.7):
            for i in range(ceil((far - near - 8.0) / 4.0)):
                start = near + 4.0 + 4.0 * i
                end = min(far - 4.0, start + 2.7)
                ground_marking(((start, lateral - 0.12), (end, lateral - 0.12),
                                (end, lateral + 0.12), (start, lateral + 0.12)), paint)

        for direction in (-1, 1):
            station = center - direction * 19.0
            lane = -direction * 2.05
            tail, neck, tip = station - direction * 1.9, station + direction * 0.43, station + direction * 2.0
            ground_marking(((tail, lane - 0.19), (neck, lane - 0.19), (neck, lane - 0.70), (tip, lane),
                            (neck, lane + 0.70), (neck, lane + 0.19), (tail, lane + 0.19)), "#fff3d9")

            # Each approach has a grounded sign outside the truck's turning space.
            # The uphill approach bends across the wide summit, so its board sits deeper in the apron.
            sign = center + 9.0 if worksite and direction == 1 else center - direction * 12.0
            outer = 6.0 if worksite else 5.55
            bottom, top = (2.06, 4.05) if worksite else (3.19, 5.02)
            box(sign - 0.75, sign + 0.75, 0.29, outer + 0.12, -2.0, 0.05, "#797d72", side=direction)
            for offset in (0.70, outer - 0.33):
                box(sign - 0.09, sign + 0.09, offset, offset + 0.12, 0.05, top - 0.19, "#474f4a", side=direction)
            top_left = edge_vertex(sign, outer, top, direction)
            top_right = edge_vertex(sign, 0.41, top, direction)
            bottom_right = edge_vertex(sign, 0.41, bottom, direction)
            bottom_left = edge_vertex(sign, outer, bottom, direction)
            faces.append(face((top_left, top_right, bottom_right, bottom_left), QColor("#2c3f38"),
                              -0.13, _station_sign(label, worksite)))

        # Loading shed or field office, on a short platform cut into the roadside.
        shed_length = {"short": 5.0, "medium": 7.0, "long": 9.0}[route.key] if not worksite else 6.6
        start, end = center - 4.0, center - 4.0 + shed_length
        box(start - 0.28, end + 0.28, 0.26, 3.82, -2.4, 0.16, "#828378")
        box(start, end, 0.48, 3.54, 0.16, 2.86, "#9eab9f" if worksite else "#9c8061")
        box(start - 0.21, end + 0.21, 0.33, 3.68, 2.86, 3.04, "#344443")
        if worksite:
            box(start + 0.64, end - 2.0, 0.42, 0.48, 1.36, 2.29, "#466c6c")
            for i in range(3):
                barrier = center + 6.0 + 0.86 * i
                box(barrier, barrier + 0.65, 0.54, 0.86, 0.16, 0.80, "#f1a958" if i != 1 else "#eee1bc")
        else:
            box(start + 0.58, end - 0.58, 0.40, 0.48, 0.16, 2.32, "#454742")
            for height in (0.52, 1.03, 1.54, 2.05):
                box(start + 0.60, end - 0.60, 0.37, 0.40, height, height + 0.037, "#8f8b79")

        pile = center - 7.4 if worksite else center + 7.2
        box(pile - 2.4, pile + 2.3, 0.34, 3.6, -2.0, 0.16, "#7a7a6b")
        aggregate(pile)
    return faces
