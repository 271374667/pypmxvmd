"""读取和编码保留格式单位与原始插值块的 VMD 记录。"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from struct import Struct
from typing import ClassVar, cast

from ..io.vmd_codec import VmdCodec, VmdEncodingError

Vec3 = tuple[float, float, float]
Quaternion = tuple[float, float, float, float]

_MAX_FLOAT32 = float.fromhex("0x1.fffffep127")
_MIN_FLOAT32_NONZERO = 2.0**-150
_LINEAR_POINTS = bytes((20,) * 8 + (107,) * 8)
LINEAR_BONE_INTERPOLATION = (
    _LINEAR_POINTS[:2]
    + b"\0\0"
    + _LINEAR_POINTS[4:]
    + _LINEAR_POINTS[1:]
    + b"\0"
    + _LINEAR_POINTS[2:]
    + b"\0\0"
    + _LINEAR_POINTS[3:]
    + b"\0\0\0"
)


@dataclass(frozen=True, slots=True)
class VmdBoneKey:
    """记录局部位移、原始 xyzw 旋转与完整 64 字节插值。"""

    bone_name: str
    frame_number: int
    position: Vec3 = (0.0, 0.0, 0.0)
    rotation_xyzw: Quaternion = (0.0, 0.0, 0.0, 1.0)
    interpolation: bytes = LINEAR_BONE_INTERPOLATION

    @property
    def physics_markers(self) -> bytes:
        """返回插值块内的两个物理开关来源字节。"""
        return self.interpolation[2:4]


@dataclass(frozen=True, slots=True)
class VmdBoneTransform:
    """指定精确骨骼帧中要写入的位移或旋转字段。"""

    bone_name: str
    frame_number: int
    position: Vec3 | None = None
    rotation_xyzw: Quaternion | None = None


@dataclass(frozen=True, slots=True)
class VmdCameraKey:
    """描述格式原单位的相机值、24 字节插值和透视标志。"""

    frame_number: int
    distance: float
    position: Vec3
    rotation_radians: Vec3
    interpolation: bytes
    fov: int
    perspective_flag: int


@dataclass(frozen=True, slots=True)
class VmdLightKey:
    """保存光源颜色和原始三维方向。"""

    frame_number: int
    color: Vec3
    direction: Vec3


@dataclass(frozen=True, slots=True)
class VmdShadowKey:
    """保存原始阴影模式和距离。"""

    frame_number: int
    mode: int
    distance: float


@dataclass(frozen=True, slots=True)
class VmdIkToggle:
    """描述一个 IK 开关的原名及来源标志。"""

    bone_name: str
    enabled: int


@dataclass(frozen=True, slots=True)
class VmdIkKey:
    """保存显示标志及按原始顺序排列的 IK 条目。"""

    frame_number: int
    display: int
    toggles: tuple[VmdIkToggle, ...] = ()


class VmdFrameCodec:
    """提供文档编辑的原始记录投影和受检编码。"""

    bone: ClassVar[Struct] = Struct("<15sI3f4f64s")
    camera: ClassVar[Struct] = Struct("<I7f24sIB")
    light: ClassVar[Struct] = Struct("<I6f")
    shadow: ClassVar[Struct] = Struct("<IBf")
    ik_item: ClassVar[Struct] = Struct("<20sB")
    vector: ClassVar[Struct] = Struct("<3f")
    quaternion: ClassVar[Struct] = Struct("<4f")
    bone_position_offset: ClassVar[int] = (
        VmdCodec.track_name_width + VmdCodec.uint32.size
    )
    bone_rotation_offset: ClassVar[int] = bone_position_offset + vector.size

    @classmethod
    def read_bone(cls, data: bytes, offset: int) -> VmdBoneKey:
        """读取完整骨骼记录。"""
        name, frame, x, y, z, qx, qy, qz, qw, interpolation = cast(
            tuple[bytes, int, float, float, float, float, float, float, float, bytes],
            cls.bone.unpack_from(data, offset),
        )
        return VmdBoneKey(
            VmdCodec.decode_name(name, context=f"bone.name @ {offset}"),
            frame,
            (x, y, z),
            (qx, qy, qz, qw),
            interpolation,
        )

    @classmethod
    def read_camera(cls, data: bytes, offset: int) -> VmdCameraKey:
        """读取弧度旋转、原始控制点和透视标志。"""
        frame, dist, x, y, z, rx, ry, rz, interpolation, fov, flag = cast(
            tuple[
                int, float, float, float, float, float, float, float, bytes, int, int
            ],
            cls.camera.unpack_from(data, offset),
        )
        return VmdCameraKey(
            frame, dist, (x, y, z), (rx, ry, rz), interpolation, fov, flag
        )

    @classmethod
    def read_light(cls, data: bytes, offset: int) -> VmdLightKey:
        """读取颜色与方向的六个数值。"""
        frame, r, g, b, x, y, z = cast(
            tuple[int, float, float, float, float, float, float],
            cls.light.unpack_from(data, offset),
        )
        return VmdLightKey(frame, (r, g, b), (x, y, z))

    @classmethod
    def read_shadow(cls, data: bytes, offset: int) -> VmdShadowKey:
        """读取原始阴影模式，保留尚未解释的来源数值。"""
        frame, mode, distance = cast(
            tuple[int, int, float], cls.shadow.unpack_from(data, offset)
        )
        return VmdShadowKey(frame, mode, distance)

    @classmethod
    def read_ik(cls, data: bytes, offset: int) -> tuple[VmdIkKey, int]:
        """读取单条变长 IK 记录并返回下一偏移。"""
        frame, display, count = cast(
            tuple[int, int, int], VmdCodec.ik_header.unpack_from(data, offset)
        )
        current = offset + VmdCodec.ik_header.size
        toggles: list[VmdIkToggle] = []
        for _ in range(count):
            field, enabled = cast(
                tuple[bytes, int], cls.ik_item.unpack_from(data, current)
            )
            name = VmdCodec.decode_name(field, context=f"ik.name @ {current}")
            toggles.append(VmdIkToggle(name, enabled))
            current += cls.ik_item.size
        return VmdIkKey(frame, display, tuple(toggles)), current

    @classmethod
    def encode_bone(cls, key: VmdBoneKey) -> bytes:
        """编码骨骼的完整浮点字段与插值块。"""
        VmdCodec.validate_frame(key.frame_number, context="bone")
        name = VmdCodec.encode_name(key.bone_name, 15, context="bone.name")
        cls.validate_floats(key.position, 3, "bone.position")
        cls.validate_rotation(key.rotation_xyzw)
        cls._validate_interpolation(key.interpolation, 64, "bone")
        return cls.bone.pack(
            name, key.frame_number, *key.position, *key.rotation_xyzw, key.interpolation
        )

    @classmethod
    def encode_camera(cls, key: VmdCameraKey) -> bytes:
        """校验并按格式单位编码一条相机记录。"""
        VmdCodec.validate_frame(key.frame_number, context="camera")
        cls.validate_floats((key.distance,), 1, "camera.distance")
        cls.validate_floats(key.position, 3, "camera.position")
        cls.validate_floats(key.rotation_radians, 3, "camera.rotation")
        cls._validate_interpolation(key.interpolation, 24, "camera")
        if type(key.fov) is not int or not 1 <= key.fov <= 180:
            raise VmdEncodingError("camera.fov：视角须为 1..180 的整数")
        cls._validate_flag(key.perspective_flag, "camera.perspective")
        return cls.camera.pack(
            key.frame_number,
            key.distance,
            *key.position,
            *key.rotation_radians,
            key.interpolation,
            key.fov,
            key.perspective_flag,
        )

    @classmethod
    def encode_light(cls, key: VmdLightKey) -> bytes:
        """编码定长光源记录。"""
        VmdCodec.validate_frame(key.frame_number, context="light")
        cls.validate_floats(key.color, 3, "light.color")
        cls.validate_floats(key.direction, 3, "light.direction")
        return cls.light.pack(key.frame_number, *key.color, *key.direction)

    @classmethod
    def encode_shadow(cls, key: VmdShadowKey) -> bytes:
        """编码合法阴影模式与有限距离。"""
        VmdCodec.validate_frame(key.frame_number, context="shadow")
        if (
            isinstance(key.mode, bool)
            or not isinstance(key.mode, int)
            or key.mode not in (0, 1, 2)
        ):
            raise VmdEncodingError(f"shadow.mode：非法模式 {key.mode!r}")
        cls.validate_floats((key.distance,), 1, "shadow.distance")
        return cls.shadow.pack(key.frame_number, key.mode, key.distance)

    @classmethod
    def encode_ik(cls, key: VmdIkKey) -> bytes:
        """保持调用方提供的 IK 条目顺序。"""
        VmdCodec.validate_frame(key.frame_number, context="ik")
        cls._validate_flag(key.display, "ik.display")
        records: list[bytes] = []
        names: set[str] = set()
        for item in key.toggles:
            name = VmdCodec.encode_name(item.bone_name, 20, context="ik.name")
            cls._validate_flag(item.enabled, "ik.enabled")
            if item.bone_name in names:
                raise VmdEncodingError(
                    f"ik @ frame {key.frame_number}：开关 {item.bone_name!r} 重复"
                )
            names.add(item.bone_name)
            records.append(cls.ik_item.pack(name, item.enabled))
        return b"".join(
            (
                VmdCodec.ik_header.pack(key.frame_number, key.display, len(records)),
                *records,
            )
        )

    @staticmethod
    def validate_floats(values: Sequence[float], length: int, context: str) -> None:
        """要求指定长度且每项落在有限 float32 范围内。"""
        if len(values) != length:
            raise VmdEncodingError(f"{context}：需要 {length} 个有限 float32 值")
        for value in values:
            if type(value) not in (float, int) or not (
                -_MAX_FLOAT32 <= value <= _MAX_FLOAT32
            ):
                raise VmdEncodingError(f"{context}：需要 {length} 个有限 float32 值")

    @classmethod
    def validate_rotation(cls, rotation: Quaternion) -> None:
        """拒绝无法表示方向的零或非有限四元数，保留其余原始分量。"""
        if len(rotation) != 4:
            raise VmdEncodingError(
                "bone.rotation_xyzw：需要 4 个有限 float32 值"
            )
        for value in rotation:
            if type(value) not in (float, int) or not (
                -_MAX_FLOAT32 <= value <= _MAX_FLOAT32
            ):
                raise VmdEncodingError(
                    "bone.rotation_xyzw：需要 4 个有限 float32 值"
                )
        threshold = _MIN_FLOAT32_NONZERO
        if not any(value > threshold or value < -threshold for value in rotation):
            raise VmdEncodingError("bone.rotation_xyzw：四元数不能为零")

    @staticmethod
    def _validate_interpolation(value: bytes, size: int, section: str) -> None:
        if not isinstance(value, bytes) or len(value) != size:
            raise VmdEncodingError(f"{section}.interpolation：需要 {size} 字节")

    @staticmethod
    def _validate_flag(value: int, field: str) -> None:
        if not isinstance(value, int) or value not in (0, 1):
            raise VmdEncodingError(f"{field}：标志必须为 0 或 1")
