"""Reusable low-poly load shapes in a unit footprint, from station to truck bed."""

from functools import cache
from math import cos, sin, tau
from random import Random


type _Point = tuple[float, float, float]
type _Polygon = tuple[tuple[_Point, ...], str]

_CARGO_NAMES = {"short": "袋装水泥", "medium": "成捆钢管", "long": "碎石"}


def cargo_name(route_key: str) -> str:
    return _CARGO_NAMES.get(route_key, _CARGO_NAMES["long"])


def _bags() -> list[_Polygon]:
    polygons: list[_Polygon] = []
    # Chamfered pillows with separate paper seams and a dyed label band.
    outline = ((-.76, -1), (.76, -1), (1, -.76), (1, .76),
               (.76, 1), (-.76, 1), (-1, .76), (-1, -.76))
    positions = ((-.30, -.22, .03), (-.30, .22, .03), (0, -.22, .03), (0, .22, .03),
                 (.30, -.22, .03), (.30, .22, .03), (-.15, -.20, .39), (.15, .20, .39))
    for index, (x, y, z) in enumerate(positions):
        half_x, half_y = .141, .202
        lower = [(x + u * half_x, y + v * half_y, z + .055) for u, v in outline]
        upper = [(x + u * half_x * .91, y + v * half_y * .88, z + .34) for u, v in outline]
        paper = ("#dac79e", "#bfa97c", "#e1cfab")[index % 3]
        polygons.append((tuple(upper), paper))
        for a, b in zip(range(len(outline)), (*range(1, len(outline)), 0)):
            polygons.append(((lower[a], lower[b], upper[b], upper[a]), "#a99778" if a % 2 else paper))
        polygons.append((((x - .035, y - .154, z + .343), (x + .022, y - .154, z + .343),
                          (x + .022, y + .154, z + .343), (x - .035, y + .154, z + .343)), "#538783"))
    return polygons


def _pipes() -> list[_Polygon]:
    polygons: list[_Polygon] = []
    edge_count = 8
    for index, (y, z) in enumerate(((-.30, .17), (0, .17), (.30, .17), (-.15, .46), (.15, .46))):
        half_length = .48 - .025 * (index % 3)

        def ring(x: float, radius_y: float, radius_z: float) -> tuple[_Point, ...]:
            return tuple((x, y + radius_y * cos(tau * i / edge_count), z + radius_z * sin(tau * i / edge_count))
                         for i in range(edge_count))

        front, rear = ring(-half_length, .147, .166), ring(half_length, .147, .166)
        for i in range(edge_count):
            j = (i + 1) % edge_count
            shade = ("#7e9397", "#5f7479", "#40565e", "#53686e")[i % 4]
            polygons.append(((front[i], front[j], rear[j], rear[i]), shade))
        for side, outer in ((-1, front), (1, rear)):
            inner = ring(side * half_length, .115, .13)
            polygons.append((ring(side * (half_length - .019), .116, .132), "#26353d"))
            for i in range(edge_count):
                j = (i + 1) % edge_count
                polygons.append(((outer[i], outer[j], inner[j], inner[i]), "#a0b3b6"))
    return polygons


def _gravel() -> list[_Polygon]:
    generator = Random(380)
    polygons: list[_Polygon] = []
    shades = ("#898677", "#9d9788", "#b7ae9b", "#c1b8a5", "#756e62")
    for center_x, crown_y, peak in ((-.29, -.02, .64), (0, .07, .76), (.28, -.05, .58)):
        edge = [(center_x + u * .198, v * .44, .047) for u, v in
                ((-1, -.43), (-.45, -1), (.57, -.96), (1, -.48), (.96, .65), (.35, 1), (-.61, .89))]
        crown = (center_x + generator.uniform(-.045, .045), crown_y, peak)
        for i, a in enumerate(edge):
            b = edge[(i + 1) % len(edge)]
            midpoint = tuple((u + v) / 2 for u, v in zip(a, b))
            for split in (.26, .57, .79):
                reach = generator.uniform(.30, .70)
                x, y, z = (crown[k] + split * (a[k] + reach * (b[k] - a[k]) - crown[k]) for k in range(3))
                size = generator.uniform(.022, .056)
                polygons.append((((x + size, y, z + .025), (x - size / 2, y + size, z + .018),
                                  (x - size / 2, y - size, z + .013)), generator.choice(shades)))
            polygons.append(((a, midpoint, crown), generator.choice(shades)))
            polygons.append(((midpoint, b, crown), generator.choice(shades)))
    return polygons


@cache
def cargo_mesh(route_key: str) -> tuple[_Polygon, ...]:
    """Return drawable faces. X/Y span about -0.5 to 0.5 and Z starts at the pallet or bed."""
    build = {"short": _bags, "medium": _pipes, "long": _gravel}
    return tuple(build.get(route_key, _gravel)())
