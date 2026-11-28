"""不可变的 PMX 解析完整性报告。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from pypmxvmd.common.models.pmx import PmxModel
    from pypmxvmd.common.pmx.cursor import PmxByteSpan
    from pypmxvmd.common.pmx.document import BinarySpan


PMX_20_REQUIRED_SECTIONS = (
    "header",
    "vertices",
    "faces",
    "textures",
    "materials",
    "bones",
    "morphs",
    "display_frames",
    "rigid_bodies",
    "joints",
)
PMX_21_REQUIRED_SECTIONS = PMX_20_REQUIRED_SECTIONS + ("soft_bodies",)


@dataclass(frozen=True, slots=True)
class PmxSectionReport:
    """一个成功加载的 PMX 区段的偏移量与记录数。"""

    name: str
    start_offset: int
    end_offset: int
    record_count: int

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("PMX section name cannot be empty")
        if self.start_offset < 0:
            raise ValueError("PMX section start offset cannot be negative")
        if self.end_offset < self.start_offset:
            raise ValueError("PMX section end offset cannot precede its start")
        if self.record_count < 0:
            raise ValueError("PMX section record count cannot be negative")


@dataclass(frozen=True, slots=True)
class PmxParseReport:
    """关于某个 PMX 实现解析到何种程度的可观察证据。"""

    implementation: str
    version: float
    file_size: int
    final_offset: int
    sections: tuple[PmxSectionReport, ...]
    failed_section: Optional[str] = None
    failed_offset: Optional[int] = None

    def __post_init__(self) -> None:
        if not self.implementation:
            raise ValueError("PMX parser implementation cannot be empty")
        if self.file_size < 0:
            raise ValueError("PMX file size cannot be negative")
        if not 0 <= self.final_offset <= self.file_size:
            raise ValueError("PMX final offset must be within the source byte range")
        if (
            self.failed_offset is not None
            and not 0 <= self.failed_offset <= self.file_size
        ):
            raise ValueError("PMX failed offset must be within the source byte range")

    @property
    def loaded_sections(self) -> frozenset[str]:
        """返回所有成功消耗的区段名称。"""
        return frozenset(section.name for section in self.sections)

    @property
    def required_sections(self) -> tuple[str, ...]:
        """返回所报告 PMX 版本的必需区段。"""
        if self.version >= 2.1:
            return PMX_21_REQUIRED_SECTIONS
        return PMX_20_REQUIRED_SECTIONS

    @property
    def missing_sections(self) -> tuple[str, ...]:
        """返回未加载的必需区段。"""
        loaded = self.loaded_sections
        return tuple(name for name in self.required_sections if name not in loaded)

    @property
    def trailing_bytes(self) -> int:
        """返回未被解析器消耗的源字节数。"""
        return self.file_size - self.final_offset

    @property
    def is_complete(self) -> bool:
        """是否所有必需区段都被精确消耗至 EOF。"""
        return (
            self.failed_section is None
            and not self.missing_sections
            and self.final_offset == self.file_size
        )


@dataclass(frozen=True, slots=True)
class PmxParseResult:
    """显式部分的 PMX 模型及其配套的完整性报告。"""

    model: "PmxModel"
    report: PmxParseReport
    field_spans: tuple["BinarySpan", ...] = ()
    record_spans: tuple["PmxByteSpan", ...] = ()
