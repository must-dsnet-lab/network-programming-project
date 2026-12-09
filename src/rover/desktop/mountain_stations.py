"""Low-poly roadside scenery and pavement markings for the delivery stations."""

from functools import cache
from math import ceil
from typing import TYPE_CHECKING

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter

from rover.desktop.appearance import desktop_font
from rover.desktop.mountain_cargo import cargo_mesh, cargo_name

if TYPE_CHECKING:
    from rover.core.mountain_road import MountainRoad
    from rover.core.tianmen_delivery import DeliveryRoute
    from rover.desktop.mountain_view import _Face


_PICKUP_TERRACES = {
    "short": (-16.0, 17.0, 1, 8.7),
    "medium": (-17.0, 16.0, 1, 11.5),
    "long": (-23.0, 24.0, 1, 14.0),
}


def delivery_station_terraces(route: "DeliveryRoute") -> tuple[tuple[float, float, int, float], ...]:
    before, after, side, width = _PICKUP_TERRACES.get(route.key, _PICKUP_TERRACES["short"])
    return (
        (route.start_m + before, route.start_m + after, side, width),
        (route.end_m - 19.0, route.end_m + 18.0, 1, 11.0),
    )


@cache
def _station_sign(label: str, material: str, worksite: bool) -> QImage:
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
        caption = f"{material}卸料区" if worksite else f"{material}装车区"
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

    def box(start, end, inner, outer, bottom, top, color, *, side=1, road_wall=True):
        corners = ((start, inner), (end, inner), (end, outer), (start, outer))
        base = [edge_vertex(s, offset, bottom, side) for s, offset in corners]
        cover = [edge_vertex(s, offset, top, side) for s, offset in corners]
        paint = QColor(color)
        faces.append(face(tuple(cover), paint.lighter(116)))
        for i, shade in enumerate((106, 93, 83, 95)):
            if i == 0 and not road_wall:
                continue
            j = (i + 1) % 4
            faces.append(face((base[i], base[j], cover[j], cover[i]), paint.lighter(shade)))

    def roof(start, end, inner, outer, eaves, peak, color, *, side):
        ridge = (inner + outer) / 2
        corners = [edge_vertex(s, q, eaves, side) for s, q in
                   ((start, inner), (end, inner), (end, outer), (start, outer))]
        a, b = (edge_vertex(s, ridge, peak, side) for s in (start, end))
        faces.append(face((corners[0], corners[1], b, a), QColor(color).lighter(117)))
        faces.append(face((a, b, corners[2], corners[3]), QColor(color)))
        for section in ((corners[3], a, corners[0]), (corners[1], b, corners[2])):
            faces.append(face(section, QColor(color).darker(115)))

    def platform(start, end, width, depth, *, side):
        # Follow each change in the paved edge through the station widening.
        # A single chord between the ends cuts across the turning apron.
        segments = ceil((end - start) / 2.0)
        stations = (start + (end - start) * i / segments for i in range(segments + 1))
        sections = [tuple(edge_vertex(s, offset, height, side) for offset, height in (
            (.36, .08), (width, .08), (.36, -.64), (width, -.64),
        )) for s in stations]
        paint = QColor("#92958c")
        for near, far in zip(sections, sections[1:]):
            faces.append(face((near[0], far[0], far[1], near[1]), paint.lighter(116)))
            faces.append(face((near[2], far[2], far[0], near[0]), paint.lighter(106)))
            faces.append(face((far[3], near[3], near[1], far[1]), paint.lighter(83)))
        first, last = sections[0], sections[-1]
        faces.append(face((first[3], first[2], first[0], first[1]), paint.lighter(95)))
        faces.append(face((last[2], last[3], last[1], last[0]), paint.lighter(93)))
        for s in (start + 1.0, (start + end) / 2, end - 1.0):
            box(s - .58, s + .58, width * .65, width * .84, -depth, -.63, "#747e7c", side=side)

    def shipment(station, center, length, width, height, *, side):
        if route.key != "long":
            box(station - length * .5, station + length * .5, center - width * .5, center + width * .5,
                .10, .21, "#927657", side=side)
        for polygon, color in cargo_mesh(route.key):
            vertices = tuple(edge_vertex(station + x * length, center + y * width, .21 + z * height, side)
                             for x, y, z in polygon)
            faces.append(face(vertices, QColor(color)))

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
                              -0.13, _station_sign(label, cargo_name(route.key), worksite)))

        if worksite:
            # A field office and open receiving yard share the same engineered terrace.
            platform(center - 18.0, center + 16.0, 9.6, 6.0, side=1)
            box(center - 13.5, center + 1.5, 3.0, 8.7, .08, 4.8, "#a3b7aa")
            box(center - 13.8, center + 1.8, 2.7, 9.0, 4.8, 5.04, "#345659")
            for start, end in ((-12.1, -9.0), (-7.4, -4.6), (-2.5, .2)):
                box(center + start, center + end, 2.94, 3.01, 2.2, 3.72, "#526b71")
            box(center - 4.1, center - 2.7, 2.91, 3.01, .08, 2.99, "#4b7471")
            for offset in (3.9, 6.7, 9.5):
                barrier = center + offset
                box(barrier, barrier + 1.22, .70, 1.03, .08, .79, "#d6a35e")
                box(barrier + .17, barrier + .63, .66, .71, .24, .64, "#eee1bc")
            shipment(center + 9.7, 4.7, 6.0, 3.1, 2.2, side=1)
            shipment(center + 11.3, 7.6, 5.7, 2.5, 2.0, side=1)
        elif route.key == "medium":
            # A high, open-sided transfer shed leaves the tube stacks visible from the road.
            platform(center - 16.0, center + 15.5, 10.3, 6.0, side=1)
            start, end = center - 13.5, center + 5.0
            for s in (start, start + 4.6, start + 9.2, start + 13.8, end):
                for outward in (1.15, 8.85):
                    box(s - .14, s + .14, outward - .16, outward + .16, .08, 6.10, "#48716e")
                    box(s - .23, s + .23, outward - .25, outward + .25, .08, .86, "#c3a15b")
                box(s - .13, s + .13, 1.12, 8.90, 5.78, 6.09, "#45615e")
            roof(start - .45, end + .45, .76, 9.31, 6.07, 7.35, "#477477", side=1)
            box(start, end, 8.83, 9.10, .08, 2.4, "#7f897d")
            shipment(center - 8.1, 3.50, 6.8, 3.5, 2.1, side=1)
            shipment(center - 1.0, 5.80, 6.8, 3.5, 2.1, side=1)
            shipment(center + 10.4, 5.28, 7.2, 3.8, 2.1, side=1)
        elif route.key == "long":
            # The main depot has three tall loading doors and a separate open aggregate yard.
            platform(center - 22.0, center + 22.0, 12.8, 8.0, side=1)
            start, end = center - 14.0, center + 12.6
            siding = "#aa926d"
            box(start, end, 3.12, 11.65, .08, 6.7, siding, road_wall=False)
            roof(start - .42, end + .42, 2.68, 12.1, 6.70, 8.68, "#4d5250", side=1)
            next_wall = start
            for offset in (-9.6, -.75, 8.0):
                door = center + offset
                box(next_wall, door - 2.2, 3.12, 3.22, .08, 6.70, siding)
                box(door - 2.2, door + 2.2, 3.12, 3.22, 4.96, 6.70, siding)
                box(door - 2.2, door + 2.2, 3.11, 3.21, .09, 4.96, "#514c45")
                for slat in (.88, 1.52, 2.16, 2.80, 3.44, 4.08):
                    box(door - 2.04, door + 2.04, 3.06, 3.10, slat, slat + .07, "#968976")
                box(door - 2.58, door + 2.58, 1.32, 3.08, 4.91, 5.24, "#6d6859")
                next_wall = door + 2.2
            box(next_wall, end, 3.12, 3.22, .08, 6.70, siding)
            for offset, outward in ((-17.6, 5.18), (17.4, 3.36), (18.0, 8.48)):
                shipment(center + offset, outward, 6.0, 3.7, 2.55, side=1)
            for offset in (-21.4, -13.5, 14.2, 21.3):
                box(center + offset, center + offset + .27, 1.24, 11.6, .08, 1.02, "#a6a792")
        else:
            # The upper supply store has a pitched roof and a covered pallet loading porch.
            platform(center - 15.2, center + 15.4, 7.7, 5.0, side=1)
            start, end = center - 9.3, center + 3.3
            wall = "#c2af87"
            box(start, end, 2.32, 6.98, .08, 4.2, wall, road_wall=False)
            roof(start - .39, end + .39, 1.90, 7.31, 4.21, 5.74, "#3c6555", side=1)
            box(start, start + 1.5, 2.32, 2.43, .08, 4.2, wall)
            box(start + 1.5, start + 5.9, 2.32, 2.43, 3.4, 4.2, wall)
            box(start + 5.9, end - 4.65, 2.32, 2.43, .08, 4.2, wall)
            box(end - 4.65, end - 1.2, 2.32, 2.43, .08, 1.9, wall)
            box(end - 4.65, end - 1.2, 2.32, 2.43, 3.32, 4.2, wall)
            box(end - 1.2, end, 2.32, 2.43, .08, 4.2, wall)
            box(start + 1.5, start + 5.9, 2.29, 2.43, .08, 3.4, "#62574a")
            box(end - 4.65, end - 1.2, 2.30, 2.43, 1.9, 3.32, "#819da1")
            box(start + .8, start + 6.5, .96, 2.42, 3.25, 3.53, "#5b795f")
            for offset in (6.4, 10.1, 13.1):
                shipment(center + offset, 3.15, 2.05, 2.28, 1.62, side=1)
    return faces
