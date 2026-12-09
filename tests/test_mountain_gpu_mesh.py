import struct
import unittest
from types import SimpleNamespace

from PySide6.QtGui import QColor, QImage

from rover.desktop.mountain_gpu_mesh import pack_faces


def _vertices(data, stride):
    return tuple(struct.iter_unpack("=" + "f" * stride, data))


def _xy_area(a, b, c):
    return ((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])) / 2.0


def _polygon_contains_xy(polygon, x, y):
    inside = False
    for a, b in zip(polygon, polygon[1:] + polygon[:1]):
        if (a[1] > y) != (b[1] > y) and x < a[0] + (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]):
            inside = not inside
    return inside


class TestMountainGpuMesh(unittest.TestCase):
    def face(self, vertices, color="#ff0000", image=None):
        return SimpleNamespace(vertices=vertices, color=QColor(color), image=image)

    def test_retains_3d_coordinates_and_face_color(self):
        face = self.face(((11.0, 2.0, 3.0), (11.0, 8.0, 3.0), (11.0, 8.0, 7.0)))
        mesh = pack_faces((face,))
        vertices = _vertices(mesh.opaque, 7)
        self.assertEqual(tuple(vertex[:3] for vertex in vertices), face.vertices)
        self.assertEqual(tuple(vertex[3:] for vertex in vertices), ((1.0, 0.0, 0.0, 1.0),) * 3)
        self.assertEqual(mesh.textures, ())

    def test_concave_arrow_triangles_remain_inside_and_preserve_winding(self):
        arrow = ((0, -1, 9), (3, -1, 9), (3, -2, 9), (6, 0, 9),
                 (3, 2, 9), (3, 1, 9), (0, 1, 9))
        for polygon, winding in ((arrow, 1), (arrow[::-1], -1)):
            with self.subTest(winding=winding):
                vertices = _vertices(pack_faces((self.face(polygon),)).opaque, 7)
                areas = []
                for triangle in zip(vertices[::3], vertices[1::3], vertices[2::3]):
                    areas.append(_xy_area(*triangle))
                    x, y = (sum(axis) / 3.0 for axis in zip(*[vertex[:2] for vertex in triangle]))
                    self.assertTrue(_polygon_contains_xy(polygon, x, y))
                self.assertEqual(len(vertices), 15)
                self.assertTrue(all(area * winding > 0 for area in areas))
                self.assertAlmostEqual(sum(areas), winding * 12.0)

    def test_skips_zero_area_faces_and_triangulates_with_duplicate_or_collinear_points(self):
        mesh = pack_faces((
            self.face(((0, 0, 0), (1, 1, 1), (2, 2, 2))),
            self.face(((0, 0, 2), (1, 0, 2), (3, 0, 2), (3, 2, 2), (0, 2, 2), (0, 0, 2))),
        ))
        vertices = _vertices(mesh.opaque, 7)
        triangles = tuple(zip(vertices[::3], vertices[1::3], vertices[2::3]))
        self.assertEqual(len(triangles), 2)
        self.assertEqual(sum(_xy_area(*triangle) for triangle in triangles), 6.0)
        self.assertTrue(all(vertex[2] == 2.0 for vertex in vertices))

    def test_sign_keeps_image_and_top_left_uv_mapping(self):
        image = QImage(12, 8, QImage.Format.Format_RGBA8888)
        face = self.face(((0, 0, 3), (0, 2, 3), (0, 2, 1), (0, 0, 1)), image=image)
        mesh = pack_faces((face,))
        self.assertEqual(mesh.opaque, b"")
        (data, texture), = mesh.textures
        self.assertIs(texture, image)
        self.assertEqual(_vertices(data, 5), (
            (0, 0, 3, 0, 0), (0, 2, 3, 1, 0), (0, 2, 1, 1, 1),
            (0, 0, 3, 0, 0), (0, 2, 1, 1, 1), (0, 0, 1, 0, 1),
        ))
