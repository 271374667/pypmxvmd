"""针对旧版 PMX 工具定宽补丁的失效即关闭（fail-closed）桥接层。

该桥接层刻意只接受可序列化的补丁记录。它不导入旧版工具的模型或运行时包，
也绝不会通过猜测含义将未注册的字节偏移转换为无损补丁。
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping, Protocol, Sequence, TypeAlias

from pypmxvmd.common.pmx.document import BinaryPatch, BinarySpan, PmxDocument
from pypmxvmd.common.pmx.errors import PmxPatchError

DEFAULT_LEGACY_FIELD_PATTERNS = ("bones[*].parent_index",)
"""适配器支持的第一个旧版操作。"""

LegacyPatchWriteMode: TypeAlias = Literal["legacy", "dual", "document"]


class LegacyPatchProvider(Protocol):
    """可选旧版工具集成所使用的结构化输入契约。"""

    def to_dict(self) -> Mapping[str, Any]:
        """返回序列化后的旧版补丁记录。"""
        ...


@dataclass(frozen=True, slots=True)
class LegacyPatchRecord:
    """一条定宽旧版补丁的 JSON 安全表示。

    为兼容仅记录偏移量的旧版补丁清单，``field_path`` 是可选的。
    省略时，适配器要求恰好存在一个具有相同偏移量和字节长度的已注册字段跨度。
    """

    offset: int
    before: bytes
    after: bytes
    description: str = ""
    field_path: str | None = None

    def __post_init__(self) -> None:
        if isinstance(self.offset, bool) or not isinstance(self.offset, int):
            raise TypeError("legacy patch offset must be an integer")
        if self.offset < 0:
            raise ValueError("legacy patch offset cannot be negative")
        if not isinstance(self.before, bytes) or not isinstance(self.after, bytes):
            raise TypeError("legacy patch before/after values must be bytes")
        if not self.before:
            raise ValueError("legacy patch before bytes cannot be empty")
        if len(self.before) != len(self.after):
            raise ValueError("legacy fixed-width patch must preserve byte length")
        if not isinstance(self.description, str):
            raise TypeError("legacy patch description must be a string")
        if self.field_path is not None and not isinstance(self.field_path, str):
            raise TypeError("legacy patch field_path must be a string or None")

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "LegacyPatchRecord":
        """从清单或旧式 ``PatchRecord.to_dict`` 结构中加载记录。"""
        if not isinstance(value, Mapping):
            raise TypeError("legacy patch record must be a mapping")
        try:
            offset = value["offset"]
            before = _bytes_value(value, "before", "before_hex")
            after = _bytes_value(value, "after", "after_hex")
        except KeyError as exc:
            raise ValueError(f"legacy patch record is missing {exc.args[0]!r}") from exc
        field_path = value.get("field_path", value.get("path"))
        return cls(
            offset=offset,
            before=before,
            after=after,
            description=value.get("description", ""),
            field_path=field_path,
        )

    def to_dict(self) -> dict[str, Any]:
        """返回稳定的 JSON 兼容表示。"""
        result: dict[str, Any] = {
            "offset": self.offset,
            "before_hex": self.before.hex(),
            "after_hex": self.after.hex(),
            "description": self.description,
        }
        if self.field_path is not None:
            result["field_path"] = self.field_path
        return result

    from_dict = from_mapping


LegacyPatchInput: TypeAlias = (
    LegacyPatchRecord | Mapping[str, Any] | LegacyPatchProvider
)


@dataclass(frozen=True, slots=True)
class LegacyPatchAudit:
    """旧版/新版双写比较成功后产生的证据。"""

    patches: tuple[BinaryPatch, ...]
    field_paths: tuple[str, ...]
    legacy_bytes: bytes
    lossless_bytes: bytes
    source_sha256: str
    output_sha256: str
    pmx_version: float

    @property
    def outputs_match(self) -> bool:
        """两个写入器是否产生了完全相同的字节。"""
        return self.legacy_bytes == self.lossless_bytes

    def to_dict(self) -> dict[str, Any]:
        """返回精简的审计数据，不嵌入完整的 PMX 字节。"""
        return {
            "patches": [
                {
                    "offset": patch.offset,
                    "before_hex": patch.before.hex(),
                    "after_hex": patch.after.hex(),
                    "description": patch.description,
                }
                for patch in self.patches
            ],
            "field_paths": list(self.field_paths),
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "pmx_version": self.pmx_version,
            "outputs_match": self.outputs_match,
        }


@dataclass(frozen=True, slots=True)
class LegacyPatchEngineAudit:
    """原始旧版补丁与已注册文档补丁一致的证据。"""

    patches: tuple[BinaryPatch, ...]
    field_paths: tuple[str, ...]
    legacy_bytes: bytes
    document_bytes: bytes
    source_sha256: str
    output_sha256: str
    pmx_version: float

    @property
    def outputs_match(self) -> bool:
        return self.legacy_bytes == self.document_bytes

    def to_dict(self) -> dict[str, Any]:
        return {
            "patches": [_patch_to_dict(patch) for patch in self.patches],
            "field_paths": list(self.field_paths),
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "pmx_version": self.pmx_version,
            "outputs_match": self.outputs_match,
        }


@dataclass(frozen=True, slots=True)
class LegacyPatchWriteResult:
    """一次原子分阶段迁移写入的审计元数据。"""

    output_path: Path
    mode: LegacyPatchWriteMode
    patches: tuple[BinaryPatch, ...]
    field_paths: tuple[str, ...]
    source_sha256: str
    output_sha256: str
    pmx_version: float
    dual_write_verified: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "output_path": str(self.output_path),
            "mode": self.mode,
            "patches": [_patch_to_dict(patch) for patch in self.patches],
            "field_paths": list(self.field_paths),
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "pmx_version": self.pmx_version,
            "dual_write_verified": self.dual_write_verified,
        }


class PmxLegacyPatchAdapter:
    """将定宽旧版记录映射到已注册的 :class:`PmxDocument` 字段。"""

    def __init__(
        self,
        document: PmxDocument,
        *,
        allowed_field_patterns: Iterable[str] = DEFAULT_LEGACY_FIELD_PATTERNS,
        allowed_versions: Iterable[float] = (2.0,),
    ) -> None:
        if not isinstance(document, PmxDocument):
            raise TypeError("legacy patch adapter requires a PmxDocument")
        patterns = tuple(allowed_field_patterns)
        if not patterns or any(
            not isinstance(item, str) or not item for item in patterns
        ):
            raise ValueError("allowed_field_patterns must contain non-empty strings")
        versions = tuple(allowed_versions)
        if not versions or any(
            isinstance(item, bool)
            or not isinstance(item, (int, float))
            or not isfinite(item)
            for item in versions
        ):
            raise ValueError("allowed_versions must contain finite numbers")
        self.document = document
        self.allowed_field_patterns = patterns
        self.allowed_versions = tuple(float(item) for item in versions)

    def adapt(self, records: Iterable[LegacyPatchInput]) -> tuple[BinaryPatch, ...]:
        """校验记录并将其映射到精确的已注册定宽跨度。"""
        self._check_version()
        normalized = _normalize_records(records)
        spans_by_range = {
            (span.start_offset, span.end_offset): span
            for span in self.document.field_spans
        }
        patches: list[BinaryPatch] = []
        for record in normalized:
            span = self._resolve_span(record, spans_by_range)
            self._validate_record(record, span)
            patches.append(
                BinaryPatch(
                    offset=span.start_offset,
                    before=record.before,
                    after=record.after,
                    description=record.description or f"legacy set {span.field_path}",
                )
            )
        _ensure_non_overlapping(patches)
        return tuple(patches)

    def apply(self, records: Iterable[LegacyPatchInput]) -> bytes:
        """通过文档的严格重解析路径应用适配后的补丁。"""
        return bytes(self.document.apply_patches(self.adapt(records)))

    def dual_write(self, records: Iterable[LegacyPatchInput]) -> LegacyPatchAudit:
        """比较原始旧版补丁与 ``PmxDocument.encode_lossless()`` 的输出。

        文档模型必须已包含预期的字段值。若旧版记录改动了字节而模型未做相应修改，
        ``encode_lossless`` 与旧版输出将不一致，操作随即失效即关闭（fail-closed）。
        """
        normalized = _normalize_records(records)
        patches = self.adapt(normalized)
        legacy_bytes = _apply_raw_records(self.document.source_bytes, normalized)
        applied_bytes = self.document.apply_patches(patches)
        if applied_bytes != legacy_bytes:
            raise PmxPatchError(
                "Legacy patch output differs from the document patch engine"
            )
        lossless_bytes = self.document.encode_lossless()
        if lossless_bytes != legacy_bytes:
            raise PmxPatchError(
                "Legacy patch output differs from PmxDocument.encode_lossless()"
            )
        return LegacyPatchAudit(
            patches=patches,
            field_paths=tuple(_field_path_for_patch(patches, self.document)),
            legacy_bytes=legacy_bytes,
            lossless_bytes=lossless_bytes,
            source_sha256=hashlib.sha256(self.document.source_bytes).hexdigest(),
            output_sha256=hashlib.sha256(lossless_bytes).hexdigest(),
            pmx_version=float(self.document.model.header.version),
        )

    def verify_engines(
        self, records: Iterable[LegacyPatchInput]
    ) -> LegacyPatchEngineAudit:
        """比较原始旧版字节与已注册文档补丁引擎的输出。

        与 :meth:`dual_write` 不同，此迁移检查不要求调用方将旧版编辑同步到
        ``document.model``。它验证每条记录都映射到允许列表中的定宽语义跨度，
        然后对文档引擎的输出进行严格重解析。
        """
        normalized = _normalize_records(records)
        patches = self.adapt(normalized)
        legacy_bytes = _apply_raw_records(self.document.source_bytes, normalized)
        document_bytes = self.document.apply_patches(patches)
        if document_bytes != legacy_bytes:
            raise PmxPatchError(
                "Legacy patch output differs from the document patch engine"
            )
        return LegacyPatchEngineAudit(
            patches=patches,
            field_paths=tuple(_field_path_for_patch(patches, self.document)),
            legacy_bytes=legacy_bytes,
            document_bytes=document_bytes,
            source_sha256=hashlib.sha256(self.document.source_bytes).hexdigest(),
            output_sha256=hashlib.sha256(document_bytes).hexdigest(),
            pmx_version=float(self.document.model.header.version),
        )

    def _check_version(self) -> None:
        version = self.document.model.header.version
        if not isinstance(version, (int, float)) or isinstance(version, bool):
            raise PmxPatchError("PMX version is not numeric")
        if not any(version == allowed for allowed in self.allowed_versions):
            allowed = ", ".join(str(item) for item in self.allowed_versions)
            raise PmxPatchError(
                f"Legacy patch adapter supports PMX versions {allowed}; got {version}"
            )

    def _resolve_span(
        self,
        record: LegacyPatchRecord,
        spans_by_range: dict[tuple[int, int], BinarySpan],
    ) -> BinarySpan:
        end = record.offset + len(record.before)
        if end > len(self.document.source_bytes):
            raise PmxPatchError(
                "Legacy patch is outside the source byte range", offset=record.offset
            )
        if record.field_path is not None:
            try:
                span = self.document.span_for(record.field_path)
            except (PmxPatchError, ValueError) as exc:
                raise PmxPatchError(
                    "Legacy patch field is not a registered fixed-width field",
                    field_path=record.field_path,
                    offset=record.offset,
                ) from exc
            if (span.start_offset, span.end_offset) != (record.offset, end):
                raise PmxPatchError(
                    "Legacy patch offset/length does not match its field span",
                    field_path=str(span.field_path),
                    offset=record.offset,
                )
            return span
        matched_span = spans_by_range.get((record.offset, end))
        if matched_span is None:
            raise PmxPatchError(
                "Legacy patch range is not a registered fixed-width field",
                offset=record.offset,
            )
        return matched_span

    def _validate_record(self, record: LegacyPatchRecord, span: BinarySpan) -> None:
        field_path = str(span.field_path)
        if not any(
            _field_path_matches(field_path, pattern)
            for pattern in self.allowed_field_patterns
        ):
            raise PmxPatchError(
                "Legacy patch field is outside the allowlist",
                field_path=field_path,
                offset=record.offset,
            )
        source_before = self.document.source_bytes[span.start_offset : span.end_offset]
        if source_before != record.before:
            raise PmxPatchError(
                "Legacy patch before bytes do not match the source",
                field_path=field_path,
                offset=record.offset,
            )
        try:
            span.decode(record.after)
        except PmxPatchError as exc:
            raise PmxPatchError(
                "Legacy patch after bytes do not match the field encoding",
                field_path=field_path,
                offset=record.offset,
            ) from exc


def adapt_legacy_patches(
    document: PmxDocument,
    records: Iterable[LegacyPatchInput],
    *,
    allowed_field_patterns: Iterable[str] = DEFAULT_LEGACY_FIELD_PATTERNS,
    allowed_versions: Iterable[float] = (2.0,),
) -> tuple[BinaryPatch, ...]:
    """:class:`PmxLegacyPatchAdapter.adapt` 的函数式包装。"""
    return PmxLegacyPatchAdapter(
        document,
        allowed_field_patterns=allowed_field_patterns,
        allowed_versions=allowed_versions,
    ).adapt(records)


def dual_write_legacy_patches(
    document: PmxDocument,
    records: Iterable[LegacyPatchInput],
    *,
    allowed_field_patterns: Iterable[str] = DEFAULT_LEGACY_FIELD_PATTERNS,
    allowed_versions: Iterable[float] = (2.0,),
) -> LegacyPatchAudit:
    """:class:`PmxLegacyPatchAdapter.dual_write` 的函数式包装。"""
    return PmxLegacyPatchAdapter(
        document,
        allowed_field_patterns=allowed_field_patterns,
        allowed_versions=allowed_versions,
    ).dual_write(records)


def verify_legacy_patch_engines(
    document: PmxDocument,
    records: Iterable[LegacyPatchInput],
    *,
    allowed_field_patterns: Iterable[str] = DEFAULT_LEGACY_FIELD_PATTERNS,
    allowed_versions: Iterable[float] = (2.0,),
) -> LegacyPatchEngineAudit:
    """在不修改模型的情况下，对照文档引擎验证旧版记录。"""
    return PmxLegacyPatchAdapter(
        document,
        allowed_field_patterns=allowed_field_patterns,
        allowed_versions=allowed_versions,
    ).verify_engines(records)


def write_legacy_patches(
    document: PmxDocument,
    records: Iterable[LegacyPatchInput],
    file_path: str | Path,
    *,
    mode: LegacyPatchWriteMode = "dual",
    overwrite: bool = False,
    allowed_field_patterns: Iterable[str] = DEFAULT_LEGACY_FIELD_PATTERNS,
    allowed_versions: Iterable[float] = (2.0,),
) -> LegacyPatchWriteResult:
    """原子写入旧版引擎迁移的一个明确阶段。

    ``legacy`` 在完成所有适配器检查后使用旧的等长字节替换算法。
    ``dual`` 在写入前将该输出与已注册的文档引擎输出进行比较。
    ``document`` 为单次写入切换模式，绝不调用原始旧版算法。
    任何模式都不得覆盖源资源；若输出已存在，还必须设置 ``overwrite=True``。
    """
    if mode not in ("legacy", "dual", "document"):
        raise ValueError("legacy patch mode must be legacy, dual, or document")
    if type(overwrite) is not bool:
        raise TypeError("overwrite must be a bool")
    target = Path(file_path).expanduser().resolve()
    if document.source_path is not None and target == document.source_path:
        raise PmxPatchError("A legacy patch write cannot overwrite its source asset")
    if target.exists() and not overwrite:
        raise PmxPatchError(f"Legacy patch output already exists: {target}")

    adapter = PmxLegacyPatchAdapter(
        document,
        allowed_field_patterns=allowed_field_patterns,
        allowed_versions=allowed_versions,
    )
    normalized = _normalize_records(records)
    patches = adapter.adapt(normalized)
    field_paths = tuple(_field_path_for_patch(patches, document))
    dual_write_verified = False

    if mode == "legacy":
        output_bytes = _apply_raw_records(document.source_bytes, normalized)
        document.strict_reparse(output_bytes)
    elif mode == "dual":
        audit = adapter.verify_engines(normalized)
        output_bytes = audit.document_bytes
        dual_write_verified = True
    else:
        output_bytes = document.apply_patches(patches)

    from pypmxvmd.common.pmx.writer import PmxWriter

    PmxWriter._atomic_write(target, output_bytes)
    return LegacyPatchWriteResult(
        output_path=target,
        mode=mode,
        patches=patches,
        field_paths=field_paths,
        source_sha256=hashlib.sha256(document.source_bytes).hexdigest(),
        output_sha256=hashlib.sha256(output_bytes).hexdigest(),
        pmx_version=float(document.model.header.version),
        dual_write_verified=dual_write_verified,
    )


def make_legacy_bone_parent_patch(
    document: PmxDocument,
    bone_index: int,
    parent_index: int,
    *,
    description: str = "",
) -> LegacyPatchRecord:
    """为受支持的 arm-IK 路径构建可序列化的父索引记录。"""
    if isinstance(bone_index, bool) or not isinstance(bone_index, int):
        raise TypeError("bone_index must be an integer")
    if bone_index < 0:
        raise ValueError("bone_index cannot be negative")
    if isinstance(parent_index, bool) or not isinstance(parent_index, int):
        raise TypeError("parent_index must be an integer")
    field_path = f"bones[{bone_index}].parent_index"
    span = document.span_for(field_path)
    return LegacyPatchRecord(
        offset=span.start_offset,
        before=document.source_bytes[span.start_offset : span.end_offset],
        after=span.encode(parent_index),
        description=description or f"legacy set {field_path}",
        field_path=field_path,
    )


def _normalize_records(
    records: Iterable[LegacyPatchInput],
) -> tuple[LegacyPatchRecord, ...]:
    try:
        iterator = iter(records)
    except TypeError as exc:
        raise TypeError("legacy patch records must be iterable") from exc
    normalized = []
    for record in iterator:
        if isinstance(record, LegacyPatchRecord):
            normalized.append(record)
            continue
        if isinstance(record, Mapping):
            normalized.append(LegacyPatchRecord.from_mapping(record))
            continue
        to_dict = getattr(record, "to_dict", None)
        if not callable(to_dict):
            raise TypeError(
                "legacy patch record must be a mapping or provide to_dict()"
            )
        payload = to_dict()
        if not isinstance(payload, Mapping):
            raise TypeError("legacy patch to_dict() must return a mapping")
        normalized.append(LegacyPatchRecord.from_mapping(payload))
    return tuple(normalized)


def _ensure_non_overlapping(patches: Sequence[BinaryPatch]) -> None:
    previous_end = -1
    for patch in sorted(patches, key=lambda item: item.offset):
        if patch.offset < previous_end:
            raise PmxPatchError("Legacy patches overlap", offset=patch.offset)
        previous_end = patch.end_offset


def _apply_raw_records(source: bytes, records: Sequence[LegacyPatchRecord]) -> bytes:
    """在不加载旧版运行时的情况下应用其定宽算法。"""
    ordered = sorted(records, key=lambda item: item.offset)
    previous_end = -1
    cursor = 0
    output = bytearray()
    for record in ordered:
        end = record.offset + len(record.before)
        if record.offset < previous_end:
            raise PmxPatchError("Legacy patches overlap", offset=record.offset)
        if end > len(source):
            raise PmxPatchError(
                "Legacy patch is outside the source byte range", offset=record.offset
            )
        if source[record.offset : end] != record.before:
            raise PmxPatchError(
                "Legacy patch before bytes do not match the source",
                offset=record.offset,
            )
        output.extend(source[cursor : record.offset])
        output.extend(record.after)
        cursor = end
        previous_end = end
    output.extend(source[cursor:])
    return bytes(output)


def _field_path_for_patch(
    patches: Sequence[BinaryPatch], document: PmxDocument
) -> list[str]:
    by_range = {
        (span.start_offset, span.end_offset): str(span.field_path)
        for span in document.field_spans
    }
    return [by_range[(patch.offset, patch.end_offset)] for patch in patches]


def _field_path_matches(field_path: str, pattern: str) -> bool:
    """匹配精确路径以及 ``[*]`` 集合索引占位符。"""
    escaped = re.escape(pattern)
    escaped = escaped.replace(r"\[\*\]", r"\[\d+\]")
    escaped = escaped.replace(r"\*", r".*")
    return re.fullmatch(escaped, field_path) is not None


def _patch_to_dict(patch: BinaryPatch) -> dict[str, Any]:
    return {
        "offset": patch.offset,
        "before_hex": patch.before.hex(),
        "after_hex": patch.after.hex(),
        "description": patch.description,
    }


def _bytes_value(value: Mapping[str, Any], name: str, hex_name: str) -> bytes:
    if name in value:
        payload = value[name]
        if not isinstance(payload, bytes):
            raise TypeError(f"legacy patch {name} must be bytes")
        return payload
    payload = value[hex_name]
    if not isinstance(payload, str):
        raise TypeError(f"legacy patch {hex_name} must be a hexadecimal string")
    try:
        return bytes.fromhex(payload)
    except ValueError as exc:
        raise ValueError(f"legacy patch {hex_name} is not valid hexadecimal") from exc


__all__ = [
    "DEFAULT_LEGACY_FIELD_PATTERNS",
    "LegacyPatchAudit",
    "LegacyPatchEngineAudit",
    "LegacyPatchInput",
    "LegacyPatchProvider",
    "LegacyPatchRecord",
    "LegacyPatchWriteMode",
    "LegacyPatchWriteResult",
    "PmxLegacyPatchAdapter",
    "adapt_legacy_patches",
    "dual_write_legacy_patches",
    "make_legacy_bone_parent_patch",
    "verify_legacy_patch_engines",
    "write_legacy_patches",
]
