"""扫描 VMD 文件布局并验证记录边界。"""

import warnings
from dataclasses import dataclass
from enum import StrEnum
from typing import ClassVar, Literal

from .vmd_codec import VmdCodec, VmdFormatError


class VmdSection(StrEnum):
    """标识文件中按固定顺序出现的段。"""

    BONE = "bone"
    MORPH = "morph"
    CAMERA = "camera"
    LIGHT = "light"
    SHADOW = "shadow"
    IK = "ik"


@dataclass(frozen=True, slots=True)
class VmdReadOptions:
    """配置文档扫描的兼容策略和资源上限。

    Attributes:
        allow_missing_tail_sections: 允许 Morph 段之后在段边界提前结束。
        allow_opaque_tail: 允许在完整 IK 段之后保留未知字节。
        max_file_bytes: 文件大小上限，单位为字节。
        max_section_frames: 每段记录数上限。
        max_ik_items: 文件中所有 IK 开关条目的总数上限。
    """

    allow_missing_tail_sections: bool = False
    allow_opaque_tail: bool = False
    max_file_bytes: int = 512 * 1024 * 1024
    max_section_frames: int = 5_000_000
    max_ik_items: int = 10_000_000

    def __post_init__(self) -> None:
        """校验各资源上限的整数范围。"""
        for name, limit in (
            ("max_file_bytes", self.max_file_bytes),
            ("max_section_frames", self.max_section_frames),
            ("max_ik_items", self.max_ik_items),
        ):
            if type(limit) is not int or limit <= 0:
                raise ValueError(f"{name} 必须为正整数")


@dataclass(frozen=True, slots=True)
class VmdSectionInfo:
    """描述一段记录及其源字节范围。

    Attributes:
        kind: 段类型。
        count: 记录数，缺失时为零。
        span: 含四字节计数的半开区间，缺失时为 None。
    """

    kind: VmdSection
    count: int
    span: tuple[int, int] | None

    @property
    def present(self) -> bool:
        """返回计数字段是否存在。"""
        return self.span is not None

    @property
    def length(self) -> int:
        """返回含计数的字节长度，缺失时为零。"""
        if self.span is None:
            return 0
        return self.span[1] - self.span[0]


class _VmdScanner:
    """在已知布局内推进偏移并验证记录长度。"""

    _fixed_widths = {
        VmdSection.BONE: 111,
        VmdSection.MORPH: VmdCodec.morph.size,
        VmdSection.CAMERA: 61,
        VmdSection.LIGHT: 28,
        VmdSection.SHADOW: 9,
    }

    def __init__(self, data: bytes | bytearray, options: VmdReadOptions) -> None:
        self.data: bytes | bytearray = data
        self.options: VmdReadOptions = options
        self.offset: int = 0

    def advance(self, size: int, context: str) -> int:
        """验证并跳过指定长度，返回起始偏移。"""
        start = self.offset
        if size > len(self.data) - start:
            raise VmdFormatError(
                f"{context} @ {start}：截断，需要 {size} 字节，"
                f"剩余 {len(self.data) - start} 字节"
            )
        self.offset += size
        return start

    def scan_section(self, section: VmdSection) -> VmdSectionInfo:
        """校验段计数与记录边界。"""
        start = self.advance(VmdCodec.uint32.size, f"{section}.count")
        count = VmdCodec.read_count(self.data, start)
        if count > self.options.max_section_frames:
            raise VmdFormatError(
                f"{section}.count @ {start}：{count} 超过段帧数上限 "
                f"{self.options.max_section_frames}"
            )
        if section is VmdSection.IK:
            self._scan_ik(count)
        else:
            self.advance(count * self._fixed_widths[section], f"{section}.records")
        return VmdSectionInfo(section, count, (start, self.offset))

    def _scan_ik(self, count: int) -> None:
        width = VmdCodec.ik_header.size
        if count > (len(self.data) - self.offset) // width:
            raise VmdFormatError(f"ik.records @ {self.offset}：IK 帧头截断")
        items_total = 0
        for index in range(count):
            start = self.advance(width, f"ik[{index}].header")
            items = VmdCodec.read_count(self.data, start + width - VmdCodec.uint32.size)
            items_total += items
            if items_total > self.options.max_ik_items:
                raise VmdFormatError(
                    f"ik[{index}].count @ {start + width - VmdCodec.uint32.size}："
                    f"累计 IK 项数 {items_total} 超过上限 {self.options.max_ik_items}"
                )
            self.advance(items * VmdCodec.ik_item_width, f"ik[{index}].items")


@dataclass(frozen=True, slots=True)
class VmdLayout:
    """记录共享结构扫描得到的全部范围。"""

    version: Literal[1, 2]
    model_name_span: tuple[int, int]
    sections: tuple[VmdSectionInfo, ...]
    tail_span: tuple[int, int]

    _legacy_options: ClassVar[VmdReadOptions] = VmdReadOptions(
        allow_missing_tail_sections=True, allow_opaque_tail=True
    )

    @classmethod
    def scan(
        cls, data: bytes | bytearray, options: VmdReadOptions, *, legacy: bool = False
    ) -> "VmdLayout":
        """定位 VMD 头部、六个已知段和可选尾缀。"""
        if len(data) > options.max_file_bytes:
            raise VmdFormatError("header @ 0：文件大小超过 max_file_bytes")
        scanner = _VmdScanner(data, options)
        scanner.advance(VmdCodec.signature_width, "header.signature")
        version: Literal[1, 2]
        if data.startswith(VmdCodec.signature):
            version, name_width = 2, VmdCodec.model_name_width
        elif legacy and data.startswith(VmdCodec.legacy_signature):
            version, name_width = 1, VmdCodec.legacy_model_name_width
        else:
            supported = "VMD 0002 或 file" if legacy else "VMD 0002"
            raise VmdFormatError(f"header.signature @ 0：需要 {supported} 签名")
        name_start = scanner.advance(name_width, "header.model_name")
        name_span = (name_start, scanner.offset)
        sections: list[VmdSectionInfo] = []
        for kind in VmdSection:
            if (
                scanner.offset == len(data)
                and options.allow_missing_tail_sections
                and (legacy or kind not in (VmdSection.BONE, VmdSection.MORPH))
            ):
                sections.append(VmdSectionInfo(kind, 0, None))
            else:
                sections.append(scanner.scan_section(kind))

        if scanner.offset != len(data) and not options.allow_opaque_tail:
            raise VmdFormatError(f"tail @ {scanner.offset}：存在未知尾缀")
        return cls(version, name_span, tuple(sections), (scanner.offset, len(data)))

    @classmethod
    def validate_legacy(cls, data: bytes | bytearray) -> None:
        """验证语义入口的边界，并报告无法承载的未知尾缀。"""
        start, end = cls.scan(data, cls._legacy_options, legacy=True).tail_span
        if start != end and not (
            end - start == len(b"Nuthouse01") and data.endswith(b"Nuthouse01")
        ):
            warnings.warn(
                f"VMD tail @ {start}：语义动作对象无法保留 {end - start} 字节尾缀",
                UserWarning,
                stacklevel=2,
            )
