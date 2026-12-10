"""OpenGL scene batches for the desktop mountain viewport."""

from __future__ import annotations

from collections.abc import Callable, Collection, Hashable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING

from PySide6.QtGui import QImage, QMatrix4x4, QOpenGLContext
from PySide6.QtOpenGL import (
    QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram, QOpenGLTexture, QOpenGLVertexArrayObject,
)

from rover.desktop.mountain_gpu_mesh import pack_faces

if TYPE_CHECKING:
    from rover.desktop.mountain_gpu_mesh import PackedMesh
    from rover.desktop.mountain_view import _Camera, _Face


_GL_TRIANGLES = 0x0004
_GL_FLOAT = 0x1406
_GL_RENDERER = 0x1F01
_GL_VENDOR = 0x1F00
_GL_VERSION = 0x1F02
_GL_DEPTH_TEST = 0x0B71
_GL_STENCIL_TEST = 0x0B90
_GL_SCISSOR_TEST = 0x0C11
_GL_CULL_FACE = 0x0B44
_GL_BLEND = 0x0BE2
_GL_LESS = 0x0201
_GL_CW = 0x0900
_GL_CCW = 0x0901
_GL_DEPTH_BUFFER_BIT = 0x0100
_GL_COLOR_BUFFER_BIT = 0x4000

_COLOR_VERTEX = """
#version 330 core
layout(location = 0) in vec3 position;
layout(location = 1) in vec4 color;
uniform mat4 view_projection;
out vec4 surface_color;
void main() {
    gl_Position = view_projection * vec4(position, 1.0);
    surface_color = color;
}
"""
_COLOR_FRAGMENT = """
#version 330 core
in vec4 surface_color;
out vec4 fragment_color;
void main() {
    fragment_color = surface_color;
}
"""
_TEXTURE_VERTEX = """
#version 330 core
layout(location = 0) in vec3 position;
layout(location = 1) in vec2 uv;
uniform mat4 view_projection;
out vec2 surface_uv;
void main() {
    gl_Position = view_projection * vec4(position, 1.0);
    surface_uv = uv;
}
"""
_TEXTURE_FRAGMENT = """
#version 330 core
in vec2 surface_uv;
uniform sampler2D sign_image;
out vec4 fragment_color;
void main() {
    float u = gl_FrontFacing ? surface_uv.x : 1.0 - surface_uv.x;
    fragment_color = texture(sign_image, vec2(u, surface_uv.y));
}
"""


def _shader_program(vertex: str, fragment: str) -> QOpenGLShaderProgram:
    program = QOpenGLShaderProgram()
    for kind, source in ((QOpenGLShader.ShaderTypeBit.Vertex, vertex),
                         (QOpenGLShader.ShaderTypeBit.Fragment, fragment)):
        if not program.addShaderFromSourceCode(kind, source):
            raise RuntimeError(f"OpenGL shader failed: {program.log()}")
    if not program.link():
        raise RuntimeError(f"OpenGL program link failed: {program.log()}")
    return program


def _view_projection(camera: _Camera, mirrored: bool) -> QMatrix4x4:
    def axis_row(axis: tuple[float, float, float]) -> tuple[float, float, float, float]:
        return (*axis, -sum(component * eye for component, eye in zip(axis, camera.eye)))

    view = QMatrix4x4(*axis_row(camera.right), *axis_row(camera.up),
                      *axis_row(camera.forward), 0.0, 0.0, 0.0, 1.0)
    direction = -1.0 if mirrored else 1.0
    near = camera.near_m
    far = getattr(camera, "far_m", 16_384.0)
    projection = QMatrix4x4(
        direction * 2.0 * camera.focal_length / camera.width, 0.0,
        direction * (2.0 * camera.center_x / camera.width - 1.0), 0.0,
        0.0, 2.0 * camera.focal_length / camera.height, 1.0 - 2.0 * camera.center_y / camera.height, 0.0,
        0.0, 0.0, (far + near) / (far - near), -2.0 * far * near / (far - near),
        0.0, 0.0, 1.0, 0.0,
    )
    return projection * view


class _VertexStream:
    def __init__(self, program: QOpenGLShaderProgram, attribute_size: int, dynamic: bool):
        self.stride = (3 + attribute_size) * 4
        self.buffer = QOpenGLBuffer(QOpenGLBuffer.Type.VertexBuffer)
        self.array = QOpenGLVertexArrayObject()
        self.count = 0
        if not self.buffer.create() or not self.array.create():
            raise RuntimeError("Could not create the OpenGL vertex buffers")
        self.buffer.setUsagePattern(QOpenGLBuffer.UsagePattern.StreamDraw if dynamic else
                                    QOpenGLBuffer.UsagePattern.StaticDraw)
        self.array.bind()
        self.buffer.bind()
        program.bind()
        program.enableAttributeArray(0)
        program.enableAttributeArray(1)
        program.setAttributeBuffer(0, _GL_FLOAT, 0, 3, self.stride)
        program.setAttributeBuffer(1, _GL_FLOAT, 12, attribute_size, self.stride)
        self.array.release()
        self.buffer.release()
        program.release()

    def upload(self, payload: bytes) -> None:
        self.count = len(payload) // self.stride
        if payload:
            self.buffer.bind()
            self.buffer.allocate(payload, len(payload))
            self.buffer.release()

    def release(self) -> None:
        self.array.destroy()
        self.buffer.destroy()


@dataclass(frozen=True)
class _Chunk:
    color: tuple[int, int]
    images: tuple[tuple[int, int, QOpenGLTexture], ...]


class _MeshBuffers:
    def __init__(
        self, color_program: QOpenGLShaderProgram, texture_program: QOpenGLShaderProgram, dynamic: bool,
    ):
        self._color_program = color_program
        self._texture_program = texture_program
        self._dynamic = dynamic
        self.color: _VertexStream | None = None
        self.textures: _VertexStream | None = None
        self.chunks: dict[Hashable, _Chunk] = {}

    def upload(self, groups: Mapping[Hashable, PackedMesh], texture_for: Callable[[QImage], QOpenGLTexture]) -> None:
        colors, vertices = bytearray(), bytearray()
        chunks = {}
        for key, mesh in groups.items():
            color_range = len(colors) // 28, len(mesh.opaque) // 28
            colors.extend(mesh.opaque)
            image_ranges = []
            for payload, image in mesh.textures:
                image_ranges.append((len(vertices) // 20, len(payload) // 20,
                                     texture_for(image)))
                vertices.extend(payload)
            chunks[key] = _Chunk(color_range, tuple(image_ranges))
        if colors and self.color is None:
            self.color = _VertexStream(self._color_program, 4, self._dynamic)
        if vertices and self.textures is None:
            self.textures = _VertexStream(self._texture_program, 2, self._dynamic)
        if self.color is not None:
            self.color.upload(bytes(colors))
        if self.textures is not None:
            self.textures.upload(bytes(vertices))
        self.chunks = chunks

    def release(self) -> None:
        for stream in (self.color, self.textures):
            if stream is not None:
                stream.release()
        self.color = self.textures = None
        self.chunks.clear()


class GpuRenderer:
    """Reuse static world meshes and draw vehicles against the same depth buffer."""

    def __init__(self):
        self._context = QOpenGLContext.currentContext()
        if self._context is None:
            raise RuntimeError("A current Qt OpenGL context is required")
        self._gl = self._context.extraFunctions()
        version = self._context.format()
        if self._context.isOpenGLES() or (version.majorVersion(), version.minorVersion()) < (3, 3):
            raise RuntimeError("OpenGL 3.3 desktop is required by the mountain renderer")
        self.info = {name: self._gl.glGetString(code) for name, code in (
            ("renderer", _GL_RENDERER), ("vendor", _GL_VENDOR), ("version", _GL_VERSION),
        )}
        self._color_program = _shader_program(_COLOR_VERTEX, _COLOR_FRAGMENT)
        self._texture_program = _shader_program(_TEXTURE_VERTEX, _TEXTURE_FRAGMENT)
        self._cached_textures: dict[int, QOpenGLTexture] = {}
        self._static = _MeshBuffers(self._color_program, self._texture_program, False)
        self._dynamic = _MeshBuffers(self._color_program, self._texture_program, True)
        self._overrides: dict[Hashable, _MeshBuffers] = {}

    def _texture(self, image: QImage) -> QOpenGLTexture:
        key = image.cacheKey()
        if key not in self._cached_textures:
            texture = QOpenGLTexture(image, QOpenGLTexture.MipMapGeneration.GenerateMipMaps)
            texture.setMinificationFilter(QOpenGLTexture.Filter.LinearMipMapLinear)
            texture.setMagnificationFilter(QOpenGLTexture.Filter.Linear)
            texture.setWrapMode(QOpenGLTexture.WrapMode.ClampToEdge)
            self._cached_textures[key] = texture
        return self._cached_textures[key]

    def set_static(self, groups: Mapping[Hashable, Sequence[_Face]]) -> None:
        for batch in self._overrides.values():
            batch.release()
        self._overrides.clear()
        self._static.upload({key: pack_faces(faces) for key, faces in groups.items()}, self._texture)

    def replace_static(self, key: Hashable, faces: Sequence[_Face]) -> None:
        if key not in self._overrides:
            self._overrides[key] = _MeshBuffers(self._color_program, self._texture_program, False)
        self._overrides[key].upload({key: pack_faces(faces)}, self._texture)

    def set_dynamic(self, faces: Sequence[_Face]) -> None:
        self._dynamic.upload({None: pack_faces(faces)}, self._texture)

    def draw(
        self, camera: _Camera, viewport: tuple[int, int, int, int], *,
        keys: Iterable[Hashable] | None = None, mirrored: bool = False,
        clear_color: tuple[float, float, float, float] | None = (0.0, 0.0, 0.0, 1.0),
    ) -> None:
        if viewport[2] <= 0 or viewport[3] <= 0:
            return
        gl = self._gl
        gl.glViewport(*viewport)
        gl.glScissor(*viewport)
        gl.glEnable(_GL_SCISSOR_TEST)
        gl.glEnable(_GL_DEPTH_TEST)
        gl.glDisable(_GL_BLEND)
        gl.glDisable(_GL_CULL_FACE)
        gl.glDisable(_GL_STENCIL_TEST)
        gl.glColorMask(True, True, True, True)
        gl.glDepthMask(True)
        gl.glDepthFunc(_GL_LESS)
        gl.glClearDepthf(1.0)
        mask = _GL_DEPTH_BUFFER_BIT
        if clear_color is not None:
            gl.glClearColor(*clear_color)
            mask |= _GL_COLOR_BUFFER_BIT
        gl.glClear(mask)
        # The sign vertices wind clockwise from their readable side in GL clip space.
        gl.glFrontFace(_GL_CCW if mirrored else _GL_CW)
        matrix = _view_projection(camera, mirrored)
        static_keys = self._static.chunks.keys() if keys is None else keys
        static_chunks, override_chunks = [], []
        for key in static_keys:
            override = self._overrides.get(key)
            if override is not None:
                override_chunks.append((override, (override.chunks[key],)))
            elif key in self._static.chunks:
                static_chunks.append(self._static.chunks[key])
        batches = ((self._static, static_chunks), *override_chunks,
                   (self._dynamic, self._dynamic.chunks.values()))
        try:
            self._draw_colors(matrix, batches)
            self._draw_textures(matrix, batches)
        finally:
            gl.glFrontFace(_GL_CCW)
            gl.glDisable(_GL_SCISSOR_TEST)
            gl.glDisable(_GL_DEPTH_TEST)

    def _draw_colors(self, matrix: QMatrix4x4, batches: Sequence[tuple[_MeshBuffers, Collection[_Chunk]]]) -> None:
        self._color_program.bind()
        self._color_program.setUniformValue("view_projection", matrix)
        for batch, chunks in batches:
            stream = batch.color
            if stream is None or stream.count == 0:
                continue
            ranges = sorted(chunk.color for chunk in chunks if chunk.color[1])
            if not ranges:
                continue
            stream.array.bind()
            start, size = ranges[0]
            for next_start, next_size in ranges[1:]:
                if start + size == next_start:
                    size += next_size
                else:
                    self._gl.glDrawArrays(_GL_TRIANGLES, start, size)
                    start, size = next_start, next_size
            self._gl.glDrawArrays(_GL_TRIANGLES, start, size)
            stream.array.release()
        self._color_program.release()

    def _draw_textures(self, matrix: QMatrix4x4, batches: Sequence[tuple[_MeshBuffers, Collection[_Chunk]]]) -> None:
        if not any(batch.textures and batch.textures.count for batch, _ in batches):
            return
        self._texture_program.bind()
        self._texture_program.setUniformValue("view_projection", matrix)
        self._texture_program.setUniformValue("sign_image", 0)
        for batch, chunks in batches:
            stream = batch.textures
            if stream is None or stream.count == 0:
                continue
            stream.array.bind()
            for chunk in chunks:
                for start, count, texture in chunk.images:
                    texture.bind(0)
                    self._gl.glDrawArrays(_GL_TRIANGLES, start, count)
                    texture.release(0)
            stream.array.release()
        self._texture_program.release()

    def restore_viewport(self, viewport: tuple[int, int, int, int]) -> None:
        """Restore the framebuffer viewport before returning to Qt painting."""
        self._gl.glViewport(*viewport)

    def release(self) -> None:
        for batch in (self._static, self._dynamic, *self._overrides.values()):
            batch.release()
        self._overrides.clear()
        for texture in self._cached_textures.values():
            texture.destroy()
        self._cached_textures.clear()
        self._color_program.removeAllShaders()
        self._texture_program.removeAllShaders()
