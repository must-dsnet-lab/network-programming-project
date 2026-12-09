"""Pack the mountain view's world-space polygons for OpenGL vertex buffers."""

from __future__ import annotations

from array import array
from collections.abc import Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from PySide6.QtGui import QColor, QImage

type _Point3 = tuple[float, float, float]
type _Point2 = tuple[float, float]
type _Triangle = tuple[int, int, int]

_AREA_EPSILON = 1e-10
_TRIANGLE = ((0, 1, 2),)
_QUAD = ((0, 1, 2), (0, 2, 3))
_SIGN_UV = ((0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0))


class _MeshFace(Protocol):
    @property
    def vertices(self) -> tuple[_Point3, ...]: ...

    @property
    def color(self) -> QColor: ...

    @property
    def image(self) -> QImage | None: ...


@dataclass(frozen=True, slots=True)
class PackedMesh:
    """Triangle lists with XYZ/RGBA or XYZ/UV attributes in native float32 order."""

    opaque: bytes
    textures: tuple[tuple[bytes, QImage], ...]


def _triangle_normal(a: _Point3, b: _Point3, c: _Point3) -> _Point3:
    ux, uy, uz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
    vx, vy, vz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
    return uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx


def _signed_area(a: _Point2, b: _Point2, c: _Point2) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _ear_triangles(vertices: tuple[_Point3, ...]) -> list[_Triangle]:
    normal_x = normal_y = normal_z = 0.0
    for index in range(1, len(vertices) - 1):
        nx, ny, nz = _triangle_normal(vertices[0], vertices[index], vertices[index + 1])
        normal_x += nx
        normal_y += ny
        normal_z += nz
    normal = normal_x, normal_y, normal_z
    axis = max(range(3), key=lambda index: abs(normal[index]))
    if abs(normal[axis]) <= _AREA_EPSILON:
        return []
    # Work in the dominant plane to find diagonals, while keeping the source XYZ in the mesh.
    u, v = (axis + 1) % 3, (axis + 2) % 3
    points = tuple((vertex[u], vertex[v]) for vertex in vertices)
    winding = 1.0 if normal[axis] > 0.0 else -1.0
    ring = [index for index, point in enumerate(points) if point != points[index - 1]]
    if len(ring) > 3 and all(
        winding * _signed_area(points[a], points[b], points[c]) > _AREA_EPSILON
        for a, b, c in zip(ring[-1:] + ring[:-1], ring, ring[1:] + ring[:1])
    ):
        return [(ring[0], b, c) for b, c in zip(ring[1:], ring[2:])]
    triangles = []

    while len(ring) > 3:
        for offset, current in enumerate(ring):
            previous = ring[offset - 1]
            following = ring[(offset + 1) % len(ring)]
            a, b, c = points[previous], points[current], points[following]
            corner = winding * _signed_area(a, b, c)
            if abs(corner) <= _AREA_EPSILON:
                del ring[offset]
                break
            if corner < 0.0:
                continue
            if any(
                other not in (previous, current, following)
                and winding * _signed_area(a, b, points[other]) >= -_AREA_EPSILON
                and winding * _signed_area(b, c, points[other]) >= -_AREA_EPSILON
                and winding * _signed_area(c, a, points[other]) >= -_AREA_EPSILON
                for other in ring
            ):
                continue
            triangles.append((previous, current, following))
            del ring[offset]
            break
        else:
            return []

    if len(ring) == 3:
        a, b, c = ring
        if winding * _signed_area(points[a], points[b], points[c]) > _AREA_EPSILON:
            triangles.append((a, b, c))
    return triangles


def _triangles(vertices: tuple[_Point3, ...]) -> Iterable[_Triangle]:
    if len(vertices) < 3:
        return ()
    if len(vertices) <= 4:
        a, b, c = vertices[:3]
        nx, ny, nz = _triangle_normal(a, b, c)
        if len(vertices) == 3:
            return _TRIANGLE if max(abs(nx), abs(ny), abs(nz)) > _AREA_EPSILON else ()
        ox, oy, oz = _triangle_normal(a, c, vertices[3])
        if nx * ox + ny * oy + nz * oz > _AREA_EPSILON**2:
            return _QUAD
    return _ear_triangles(vertices)


def pack_faces(faces: Iterable[_MeshFace]) -> PackedMesh:
    """Triangulate simple faces without changing their world coordinates or drawing order."""
    opaque = array("f")
    textures = []
    for face in faces:
        vertices = face.vertices
        triangles = _triangles(vertices)
        image = face.image
        if image is not None and len(vertices) == 4 and not image.isNull():
            textured = array("f")
            for a, b, c in triangles:
                textured.extend((*vertices[a], *_SIGN_UV[a], *vertices[b], *_SIGN_UV[b], *vertices[c], *_SIGN_UV[c]))
            if textured:
                textures.append((textured.tobytes(), image))
        else:
            color = face.color.getRgbF()
            for a, b, c in triangles:
                opaque.extend((*vertices[a], *color, *vertices[b], *color, *vertices[c], *color))
    return PackedMesh(opaque.tobytes(), tuple(textures))
