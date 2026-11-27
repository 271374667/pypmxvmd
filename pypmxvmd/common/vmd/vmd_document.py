"""扫描并保留 VMD 0002 源文件的结构与原始字节。"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from os import fstat
from pathlib import Path
from stat import S_ISREG
from typing import TYPE_CHECKING, Literal, Self

from ..io.vmd_codec import VmdCodec, VmdFormatError
from ..io.vmd_layout import VmdLayout, VmdReadOptions, VmdSection, VmdSectionInfo
from ..models.vmd import VmdMorphFrame

if TYPE_CHECKING:
    from .vmd_edit_transaction import VmdEditTransaction


@dataclass(frozen=True, slots=True)
class VmdDiagnostic:
    """记录可透传数据的诊断位置与原因。"""

    code: Literal["invalid_model_name", "missing_section", "opaque_tail"]
    offset: int
    message: str
    section: VmdSection | None = None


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
        layout = VmdLayout.scan(data, self.options)
        name_start, name_end = layout.model_name_span
        raw_name = data[name_start:name_end]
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

        tail_start, tail_end = layout.tail_span
        for info in layout.sections:
            if not info.present:
                diagnostics.append(
                    VmdDiagnostic(
                        "missing_section", tail_start, f"缺失 {info.kind} 段", info.kind
                    )
                )
        if tail_start != tail_end:
            diagnostics.append(
                VmdDiagnostic("opaque_tail", tail_start, "保留完整 IK 段后的未知尾缀")
            )
        object.__setattr__(self, "source_sha256", sha256(data).hexdigest())
        object.__setattr__(self, "model_name", model_name)
        object.__setattr__(self, "raw_model_name", raw_name)
        object.__setattr__(self, "sections", layout.sections)
        object.__setattr__(self, "tail_span", layout.tail_span)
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
