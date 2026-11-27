"""预览和安全发布以来源快照为基准的 VMD 编辑。"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import file_digest
from os import fstat, fsync
from pathlib import Path
from tempfile import NamedTemporaryFile

from ..io.vmd_codec import VmdCodec
from .vmd_document import VmdDiagnostic, VmdDocument, VmdSection


class VmdSourceChangedError(ValueError):
    """报告计划绑定的来源路径已改变。"""


class VmdOutputConflictError(FileExistsError):
    """报告目标路径已经存在。"""


@dataclass(frozen=True, slots=True)
class VmdEditSummary:
    """说明计划修改的范围、记录数量及文件长度。

    Attributes:
        model_name_changed: 原始模型名称字段是否改变。
        morph_section_changed: Morph 段的字节是否改变。
        replaced_all_morphs: 计划是否使用整段替换。
        morph_tracks: 受操作涉及的轨道，整段替换时仅列出写入轨道。
        morph_added: 新增的原始记录数。
        morph_updated: 就地修改权重的原始记录数。
        morph_deleted: 删除的原始记录数。
        source_size: 来源文件的字节数。
        output_size: 预览文件的字节数。
    """

    model_name_changed: bool
    morph_section_changed: bool
    replaced_all_morphs: bool
    morph_tracks: tuple[str, ...]
    morph_added: int
    morph_updated: int
    morph_deleted: int
    source_size: int
    output_size: int


@dataclass(frozen=True, slots=True)
class VmdEditResult:
    """记录发布路径、摘要、哈希及输出文档的诊断。"""

    output_path: Path
    source_sha256: str
    output_sha256: str
    summary: VmdEditSummary
    diagnostics: tuple[VmdDiagnostic, ...]


@dataclass(frozen=True, slots=True)
class VmdEditPlan:
    """保存由编辑事务构建的不可变计划。

    Attributes:
        source: 事务绑定的来源快照。
        summary: 计划的变更范围和计数。
    """

    source: VmdDocument = field(repr=False)
    summary: VmdEditSummary
    _model_name: bytes | None = field(repr=False)
    _morph_section: bytes | None = field(repr=False)

    @property
    def source_sha256(self) -> str:
        """返回计划绑定的来源 SHA-256。"""
        return self.source.source_sha256

    @property
    def diagnostics(self) -> tuple[VmdDiagnostic, ...]:
        """返回计划来源的结构诊断。"""
        return self.source.diagnostics

    def to_bytes(self) -> bytes:
        """用来源快照渲染预览并重新扫描文件结构。"""
        return self._render().source_bytes

    def _render(self) -> VmdDocument:
        if self._model_name is None and self._morph_section is None:
            return self.source

        span = self.source.section(VmdSection.MORPH).span
        assert span is not None
        morph_start, morph_end = span
        name_start = VmdCodec.signature_width
        name_end = name_start + VmdCodec.model_name_width
        original = memoryview(self.source.source_bytes)
        data = b"".join(
            (
                original[:name_start],
                original[name_start:name_end]
                if self._model_name is None
                else self._model_name,
                original[name_end:morph_start],
                original[morph_start:morph_end]
                if self._morph_section is None
                else self._morph_section,
                original[morph_end:],
            )
        )
        return VmdDocument.from_bytes(data, options=self.source.options)

    @staticmethod
    def apply(plan: VmdEditPlan, output: str | Path) -> VmdEditResult:
        """验证并原子发布计划到尚不存在的目标路径。

        Args:
            plan: 已绑定来源快照的计划。
            output: 新文件路径，父目录须存在。

        Returns:
            已发布文件的路径、哈希、变更摘要和结构诊断。

        Raises:
            VmdOutputConflictError: 目标已存在，或在发布期间被其他写入者创建。
            VmdSourceChangedError: 路径加载的来源已变化或消失。
            OSError: 无法完成临时文件校验、发布或其他文件系统操作。

        Note:
            在同目录以硬链接发布，确保目标名一次出现且竞争时不会被取代。
        """
        path = Path(output)
        target = path.parent.resolve(strict=True) / path.name
        try:
            target.lstat()
        except FileNotFoundError:
            pass
        else:
            raise VmdOutputConflictError(f"VMD 输出路径已存在：{target}")

        candidate = plan._render()
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                dir=target.parent, prefix=".pypmxvmd-", suffix=".tmp", delete=False
            ) as temp:
                temp_path = Path(temp.name)
                temp.write(candidate.source_bytes)
                temp.flush()
                fsync(temp.fileno())
            with temp_path.open("rb") as stream:
                if file_digest(stream, "sha256").hexdigest() != candidate.source_sha256:
                    raise OSError(f"VMD 临时输出校验失败：{temp_path}")
            plan._verify_source()
            try:
                target.hardlink_to(temp_path)
            except FileExistsError as exc:
                raise VmdOutputConflictError(f"VMD 输出路径已存在：{target}") from exc
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        return VmdEditResult(
            target,
            plan.source_sha256,
            candidate.source_sha256,
            plan.summary,
            candidate.diagnostics,
        )

    def _verify_source(self) -> None:
        path = self.source.source_path
        if path is None:
            return
        try:
            with path.open("rb") as stream:
                if (
                    fstat(stream.fileno()).st_size == len(self.source.source_bytes)
                    and file_digest(stream, "sha256").hexdigest() == self.source_sha256
                ):
                    return
        except FileNotFoundError as exc:
            raise VmdSourceChangedError(f"VMD 来源已消失：{path}") from exc
        raise VmdSourceChangedError(f"VMD 来源内容已改变：{path}")
