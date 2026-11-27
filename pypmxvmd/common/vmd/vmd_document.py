"""扫描并保留 VMD 0002 源文件的结构与原始字节。"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from hashlib import sha256
from os import fstat
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING, Literal, Self

from ..io.vmd_codec import VmdCodec, VmdFormatError
from ..models.vmd import VmdMorphFrame

if TYPE_CHECKING:
    from .vmd_edit_transaction import VmdEditTransaction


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


@dataclass(frozen=True, slots=True)
class VmdDiagnostic:
    """记录可透传数据的诊断位置与原因。"""

    code: Literal["invalid_model_name", "missing_section", "opaque_tail"]
    offset: int
    message: str
    section: VmdSection | None = None


class _VmdScanner:
    """在已知布局内推进偏移并验证记录长度。"""

    _fixed_widths = {
        VmdSection.BONE: 111,
        VmdSection.MORPH: VmdCodec.morph.size,
        VmdSection.CAMERA: 61,
        VmdSection.LIGHT: 28,
        VmdSection.SHADOW: 9,
    }

    def __init__(self, data: bytes, options: VmdReadOptions) -> None:
        self.data: bytes = data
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
class VmdDocument:
    """保留只读的 VMD 0002 来源快照。

    Attributes:
        source_bytes: 原始文件字节。
        source_sha256: 原始快照的 SHA-256 十六进制摘要。
        source_path: 路径加载时解析后的绝对路径。
        version: 已识别的布局版本，目前为 2。
        model_name: 读取到的模型名，无法解码时为 None。
        raw_model_name: 原始定宽名称字段，含填充。
        sections: 按文件布局排列的全部已知段。
        tail_span: 不透明尾缀的半开区间，无尾缀时为空区间。
        diagnostics: 缺失尾段、模型名解码失败和尾缀的诊断。
        options: 扫描时采用的兼容及上限设置。

    Note:
        扫描只验证段结构。按需读取 Morph 时才解释该段的名称与权重。
    """

    source_bytes: bytes = field(repr=False)
    options: VmdReadOptions = field(default_factory=VmdReadOptions, kw_only=True)
    source_path: Path | None = field(default=None, kw_only=True)
    version: Literal[2] = field(init=False, default=2)
    source_sha256: str = field(init=False)
    model_name: str | None = field(init=False)
    raw_model_name: bytes = field(init=False)
    sections: tuple[VmdSectionInfo, ...] = field(init=False)
    tail_span: tuple[int, int] = field(init=False)
    diagnostics: tuple[VmdDiagnostic, ...] = field(init=False)

    def __post_init__(self) -> None:
        """验证结构并写入不可变快照的派生字段。"""
        data = self.source_bytes
        if not isinstance(data, bytes):
            raise TypeError("VMD 来源快照必须是 bytes")
        if len(data) > self.options.max_file_bytes:
            raise VmdFormatError("header @ 0：文件大小超过 max_file_bytes")
        scanner = _VmdScanner(data, self.options)
        scanner.advance(VmdCodec.signature_width, "header.signature")
        if not data.startswith(VmdCodec.signature):
            raise VmdFormatError("header.signature @ 0：需要 VMD 0002 签名")
        name_start = scanner.advance(VmdCodec.model_name_width, "header.model_name")
        raw_name = data[name_start : scanner.offset]
        diagnostics: list[VmdDiagnostic] = []
        model_name: str | None = None
        try:
            model_name = VmdCodec.decode_name(
                raw_name, context=f"header.model_name @ {name_start}"
            )
        except VmdFormatError as exc:
            diagnostics.append(
                VmdDiagnostic("invalid_model_name", name_start, str(exc))
            )

        sections: list[VmdSectionInfo] = []
        for kind in VmdSection:
            if (
                scanner.offset == len(data)
                and self.options.allow_missing_tail_sections
                and kind not in (VmdSection.BONE, VmdSection.MORPH)
            ):
                sections.append(VmdSectionInfo(kind, 0, None))
                diagnostics.append(
                    VmdDiagnostic(
                        "missing_section", scanner.offset, f"缺失 {kind} 段", kind
                    )
                )
            else:
                sections.append(scanner.scan_section(kind))

        if scanner.offset != len(data):
            if not self.options.allow_opaque_tail:
                raise VmdFormatError(f"tail @ {scanner.offset}：存在未知尾缀")
            diagnostics.append(
                VmdDiagnostic(
                    "opaque_tail", scanner.offset, "保留完整 IK 段后的未知尾缀"
                )
            )
        object.__setattr__(self, "source_sha256", sha256(data).hexdigest())
        object.__setattr__(self, "model_name", model_name)
        object.__setattr__(self, "raw_model_name", raw_name)
        object.__setattr__(self, "sections", tuple(sections))
        object.__setattr__(self, "tail_span", (scanner.offset, len(data)))
        object.__setattr__(self, "diagnostics", tuple(diagnostics))

    @classmethod
    def from_bytes(cls, data: bytes, *, options: VmdReadOptions | None = None) -> Self:
        """扫描内存中的 VMD 0002 数据。"""
        return cls(data, options=options if options is not None else VmdReadOptions())

    @classmethod
    def from_file(
        cls, source: str | Path, *, options: VmdReadOptions | None = None
    ) -> Self:
        """从原路径只读加载并扫描 VMD 0002 数据。"""
        path = Path(source).resolve(strict=True)
        read_options = options if options is not None else VmdReadOptions()
        if not S_ISREG(path.stat().st_mode):
            raise VmdFormatError(f"VMD 来源不是普通文件：{path}")
        with path.open("rb") as stream:
            size = fstat(stream.fileno()).st_size
            if size > read_options.max_file_bytes:
                raise VmdFormatError("header @ 0：文件大小超过 max_file_bytes")
            data = stream.read(size + 1)
            if len(data) != size:
                raise VmdFormatError(f"VMD 来源在读取时改变了长度：{path}")
        return cls(data, options=read_options, source_path=path)

    def section(self, kind: VmdSection) -> VmdSectionInfo:
        """返回所请求段的边界和计数。"""
        section = VmdSection(kind)
        return next(info for info in self.sections if info.kind is section)

    def read_morph_frames(self) -> tuple[VmdMorphFrame, ...]:
        """按来源顺序读取独立 Morph 对象，保留重复键与源权重。

        Raises:
            VmdFormatError: 源记录中的名称无法解码。
        """
        frames: list[VmdMorphFrame] = []
        for offset in self._morph_offsets():
            name_field, frame_number, weight = VmdCodec.read_morph(
                self.source_bytes, offset
            )
            name = VmdCodec.decode_name(name_field, context=f"morph.name @ {offset}")
            frames.append(VmdMorphFrame(name, frame_number, weight))
        return tuple(frames)

    def edit(self) -> VmdEditTransaction:
        """从当前来源快照开启编辑事务。"""
        from .vmd_edit_transaction import VmdEditTransaction

        return VmdEditTransaction(self)

    def _morph_offsets(self) -> range:
        span = self.section(VmdSection.MORPH).span
        assert span is not None
        start, end = span
        return range(start + VmdCodec.uint32.size, end, VmdCodec.morph.size)
