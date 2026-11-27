"""独立构造用于 VMD 格式契约测试的合成数据。"""

from struct import pack
from typing import ClassVar


class VmdBuilder:
    """构造包含全部已知段的 VMD 0002 样本。"""

    signature: ClassVar[bytes] = b"Vocaloid Motion Data 0002\0\xa1\x00\x05\x00"
    model_name: ClassVar[bytes] = b"model\0" + b"\xa5" * 14
    interpolation: ClassVar[bytes] = bytes(range(64))
    bone: ClassVar[bytes] = pack(
        "<I15sI7f64s",
        1,
        b"bone\0\xa5",
        9,
        1,
        2,
        3,
        0.125,
        0.25,
        0.5,
        0.75,
        interpolation,
    )
    camera: ClassVar[bytes] = pack(
        "<II7f24sIB", 1, 8, *([1.0] * 7), bytes(range(24)), 40, 0
    )
    light: ClassVar[bytes] = pack("<II6f", 1, 7, 1, 0.5, 0.25, 1, -2, 3)
    shadow: ClassVar[bytes] = pack("<IIBf", 1, 8, 1, 0.25)
    ik: ClassVar[bytes] = pack(
        "<IIBI20sB20sB", 2, 20, 0, 2, b"ik a", 1, b"ik b", 0
    ) + pack("<IBI", 21, 1, 0)

    @staticmethod
    def morph(name_field: bytes, frame: int, weight: float) -> bytes:
        """按独立的定宽布局构造 Morph 记录。"""
        return pack("<15sIf", name_field, frame, weight)

    @classmethod
    def build(cls, *morphs: bytes) -> bytes:
        """按文件段顺序拼接完整样本。"""
        return (
            cls.signature
            + cls.model_name
            + cls.bone
            + pack("<I", len(morphs))
            + b"".join(morphs)
            + cls.camera
            + cls.light
            + cls.shadow
            + cls.ik
        )
