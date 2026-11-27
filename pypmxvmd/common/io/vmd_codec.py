"""定义 VMD 的定宽字段和严格名称编解码。"""

import warnings
from struct import Struct
from typing import ClassVar, cast


class VmdFormatError(ValueError):
    """报告无法解析的 VMD 结构或字段。"""


class VmdEncodingError(ValueError):
    """报告无法按约定写入的 VMD 输入。"""


class VmdCodec:
    """提供 VMD 0002 扫描与编辑共用的格式原语。"""

    signature: ClassVar[bytes] = b"Vocaloid Motion Data 0002"
    legacy_signature: ClassVar[bytes] = b"Vocaloid Motion Data file"
    signature_width: ClassVar[int] = 30
    model_name_width: ClassVar[int] = 20
    legacy_model_name_width: ClassVar[int] = 10
    track_name_width: ClassVar[int] = 15
    max_frame: ClassVar[int] = 2**32 - 1
    uint32: ClassVar[Struct] = Struct("<I")
    morph: ClassVar[Struct] = Struct("<15sIf")
    morph_weight_offset: ClassVar[int] = track_name_width + uint32.size
    ik_header: ClassVar[Struct] = Struct("<IBI")
    ik_item_width: ClassVar[int] = 21

    @staticmethod
    def decode_name(field: bytes, *, context: str) -> str:
        """解码首个 NUL 之前的 VMD 名称。

        Args:
            field: 原始定宽名称字段。
            context: 用于诊断的段、字段和偏移。

        Returns:
            cp932 解码得到的原名。

        Raises:
            VmdFormatError: 名称无法解码。
        """
        try:
            return field.partition(b"\0")[0].decode("cp932")
        except UnicodeDecodeError as exc:
            raise VmdFormatError(f"{context}：名称无法按 cp932 解码") from exc

    @staticmethod
    def decode_legacy_name(field: bytes, *, context: str, offset: int) -> str:
        """保留旧语义入口对定宽字段末尾截断的访问，并报告原位置。"""
        raw = field.partition(b"\0")[0]
        try:
            return raw.decode("cp932")
        except UnicodeDecodeError as exc:
            location = f"{context} @ {offset + exc.start}"
            if (
                len(raw) != len(field)
                or exc.start != len(raw) - 1
                or exc.reason != "incomplete multibyte sequence"
            ):
                raise VmdFormatError(f"{location}：名称无法按 cp932 解码") from exc
            warnings.warn(
                f"{location}：旧文件的定宽名称含截断字符，语义读取仅返回可解码前缀",
                UserWarning,
                stacklevel=2,
            )
            return raw[: exc.start].decode("cp932")

    @staticmethod
    def encode_name(name: str, width: int, *, context: str) -> bytes:
        """编码能按原名读回的定宽 VMD 名称。

        Args:
            name: 待写入名称，可为空。
            width: 字段字节宽度。
            context: 用于诊断的段和字段。

        Returns:
            按字段宽度补零的 cp932 字节。

        Raises:
            VmdEncodingError: 名称类型、NUL、编码或长度无效。
        """
        if not isinstance(name, str) or "\0" in name:
            raise VmdEncodingError(f"{context}：名称必须为不含 NUL 的字符串")
        try:
            encoded = name.encode("cp932")
        except UnicodeEncodeError as exc:
            raise VmdEncodingError(
                f"{context}：名称 {name!r} 无法用 cp932 编码"
            ) from exc
        if len(encoded) > width:
            raise VmdEncodingError(f"{context}：名称 {name!r} 超过 {width} 字节")
        if encoded.decode("cp932") != name:
            raise VmdEncodingError(f"{context}：名称 {name!r} 经 cp932 编码后会改变")
        return encoded.ljust(width, b"\0")

    @classmethod
    def read_morph(cls, data: bytes, offset: int) -> tuple[bytes, int, float]:
        """按已验证的偏移读取原始名称、帧号和权重。"""
        return cast(tuple[bytes, int, float], cls.morph.unpack_from(data, offset))

    @classmethod
    def read_count(cls, data: bytes | bytearray, offset: int) -> int:
        """按已验证的偏移读取无符号计数。"""
        return cast(int, cls.uint32.unpack_from(data, offset)[0])

    @staticmethod
    def camera_perspective(flag: int, offset: int) -> bool:
        """解释 VMD 相机旗标，零表示透视投影。"""
        if flag not in (0, 1):
            raise VmdFormatError(f"camera.perspective @ {offset}：非法标志 {flag}")
        return flag == 0

    @classmethod
    def validate_frame(cls, frame: int, *, context: str) -> None:
        """拒绝超出 uint32 的帧号。"""
        if type(frame) is not int or not 0 <= frame <= cls.max_frame:
            raise VmdEncodingError(f"{context}：帧号 {frame!r} 超出 uint32 范围")

    @classmethod
    def encode_morph(cls, name: str, frame: int, weight: float) -> bytes:
        """校验并编码一个新建的 Morph 记录。"""
        context = f"morph {name!r} @ frame {frame!r}"
        name_bytes = cls.encode_name(name, cls.track_name_width, context=context)
        cls.validate_frame(frame, context=context)
        if type(weight) not in (int, float) or not 0.0 <= weight <= 1.0:
            raise VmdEncodingError(f"{context}：权重 {weight!r} 必须在 0..1 范围内")
        return cls.morph.pack(name_bytes, frame, weight)
