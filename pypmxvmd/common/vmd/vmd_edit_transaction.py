"""收集源坐标上的模型名称与 Morph 编辑。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Self

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..models.vmd import VmdMorphFrame
from .vmd_document import VmdDocument, VmdSection
from .vmd_edit_plan import VmdEditPlan, VmdEditResult, VmdEditSummary


class VmdEditConflictError(ValueError):
    """报告重叠编辑、重复键或选择冲突。"""


@dataclass(frozen=True, slots=True)
class MorphKeySelection:
    """指定精确键集合或若干轨道的半开帧窗。

    Attributes:
        keys: 由精确原名与帧号组成的键。
        names: 使用同一个帧窗的轨道原名。
        frame_range: 半开区间，可用 2**32 作为末帧的开区间端点。
    """

    keys: tuple[tuple[str, int], ...] = ()
    names: tuple[str, ...] = ()
    frame_range: tuple[int, int] | None = None

    def __post_init__(self) -> None:
        """验证选择的组成及帧窗范围。"""
        if self.frame_range is None:
            if self.names:
                raise VmdEncodingError("morph 轨道选择需要半开帧窗")
            return
        if self.keys:
            raise VmdEncodingError("morph 选择不能同时指定精确键与帧窗")
        start, end = self.frame_range
        if not (
            type(start) is int
            and type(end) is int
            and 0 <= start <= end <= VmdCodec.max_frame + 1
        ):
            raise VmdEncodingError(f"morph 半开帧窗无效：{self.frame_range!r}")

    @classmethod
    def from_keys(cls, keys: Iterable[tuple[str, int]]) -> Self:
        """构造由原名与帧号组成的精确选择。"""
        return cls(keys=tuple(keys))

    @classmethod
    def from_tracks(
        cls, names: Iterable[str], start_frame: int, end_frame: int
    ) -> Self:
        """在指定轨道上选择半开帧窗中的所有记录。"""
        return cls(
            names=(names,) if isinstance(names, str) else tuple(names),
            frame_range=(start_frame, end_frame),
        )


class _MorphIndex:
    """按可解码名称与帧号索引来源记录的偏移。"""

    def __init__(self, document: VmdDocument) -> None:
        self._tracks: dict[str, dict[int, list[int]]] = {}
        self._ambiguous: dict[str, tuple[int, int]] = {}
        self._raw_names: dict[str, tuple[bytes, int]] = {}
        data = document.source_bytes
        for offset in document._morph_offsets():
            field = data[offset : offset + VmdCodec.track_name_width]
            name = VmdCodec.decode_name(field, context=f"morph.name @ {offset}")
            raw = field.partition(b"\0")[0]
            previous, first_offset = self._raw_names.setdefault(name, (raw, offset))
            if previous != raw:
                self._ambiguous.setdefault(name, (first_offset, offset))
            frame = VmdCodec.read_count(data, offset + VmdCodec.track_name_width)
            self._tracks.setdefault(name, {}).setdefault(frame, []).append(offset)

    def track(self, name: str) -> dict[int, list[int]]:
        """返回指定原名的记录索引。"""
        if name in self._ambiguous:
            first, second = self._ambiguous[name]
            raise VmdEditConflictError(
                f"morph {name!r} @ {first}, {second}：不同来源名称字节解码为同名"
            )
        return self._tracks.get(name, {})

    def key(self, name: str, frame: int) -> int | None:
        """查找唯一的精确键，报告重复来源记录。"""
        matches = self.track(name).get(frame, [])
        if len(matches) > 1:
            raise VmdEditConflictError(
                f"morph {name!r} @ frame {frame}：来源有重复键，偏移 {matches}"
            )
        return matches[0] if matches else None

    def name_field(self, name: str) -> bytes | None:
        """返回已排除歧义的现有名称编码，使用零填充。"""
        raw = self._raw_names.get(name)
        if raw is None:
            return None
        return raw[0].ljust(VmdCodec.track_name_width, b"\0")


class VmdEditTransaction:
    """以同一份 VMD 来源快照为坐标提交独立的编辑操作。"""

    def __init__(self, source: VmdDocument) -> None:
        self._source: VmdDocument = source
        self._model_name: bytes | None = None
        self._replacement: dict[tuple[str, int], bytes] | None = None
        self._changes: dict[int, bytes | None] = {}
        self._additions: list[bytes] = []
        self._whole_tracks: set[str] = set()
        self._keys: dict[str, set[int]] = {}
        self._index: _MorphIndex | None = None

    def rename_model(self, name: str) -> Self:
        """替换模型名称字段，可传空字符串清空。"""
        if self._model_name is not None:
            raise VmdEditConflictError("header.model_name @ 30：重复修改模型名称")
        self._model_name = VmdCodec.encode_name(
            name, VmdCodec.model_name_width, context="header.model_name @ 30"
        )
        return self

    def replace_morph_frames(self, frames: Iterable[VmdMorphFrame]) -> Self:
        """按输入顺序整体替换 Morph 段，空序列写入零计数。"""
        if self._replacement is not None or self._whole_tracks or self._keys:
            raise VmdEditConflictError("morph：整段替换与已有编辑重叠")
        self._replacement = self._encode_records(frames)
        return self

    def replace_morph_tracks(
        self, tracks: Mapping[str, Iterable[VmdMorphFrame]]
    ) -> Self:
        """移除选择的来源轨道，并按映射顺序追加替换记录。"""
        if not tracks:
            return self
        index = self._get_index()
        changes: dict[int, bytes | None] = {}
        additions: list[bytes] = []
        for name, frames in tracks.items():
            self._validate_name(name)
            self._require_clear(name)
            for offsets in index.track(name).values():
                changes.update(dict.fromkeys(offsets))
            records = self._encode_records(frames, track_name=name)
            additions.extend(records.values())
        self._changes.update(changes)
        self._additions.extend(additions)
        self._whole_tracks.update(tracks)
        return self

    def set_morph_keys(
        self,
        frames: Iterable[VmdMorphFrame],
        *,
        mode: Literal["insert", "update", "upsert"],
    ) -> Self:
        """新增或更新精确键，并保留已有记录的名称和帧号字节。"""
        if mode not in ("insert", "update", "upsert"):
            raise VmdEncodingError(f"morph：未知写入模式 {mode!r}")
        records = self._encode_records(frames)
        if not records:
            return self
        index = self._get_index()
        changes: dict[int, bytes | None] = {}
        additions: list[bytes] = []
        data = self._source.source_bytes
        weight_start = VmdCodec.morph_weight_offset
        for (name, frame), record in records.items():
            self._require_clear(name, frame)
            offset = index.key(name, frame)
            if offset is None:
                if mode == "update":
                    raise VmdEditConflictError(
                        f"morph {name!r} @ frame {frame}：来源缺少键"
                    )
                # 为同一轨道插入键时沿用其名称编码，避免新增不同的 cp932 字节别名。
                name_field = index.name_field(name)
                if name_field is not None:
                    record = name_field + record[VmdCodec.track_name_width :]
                additions.append(record)
            else:
                if mode == "insert":
                    raise VmdEditConflictError(
                        f"morph {name!r} @ frame {frame}：键已存在"
                    )
                if (
                    data[offset + weight_start : offset + VmdCodec.morph.size]
                    != record[weight_start:]
                ):
                    changes[offset] = (
                        data[offset : offset + weight_start] + record[weight_start:]
                    )
        self._changes.update(changes)
        self._additions.extend(additions)
        self._reserve_keys(records)
        return self

    def delete_morph_keys(
        self,
        selection: MorphKeySelection,
        *,
        missing: Literal["error", "ignore"] = "error",
    ) -> Self:
        """删除精确键或帧窗中的记录，默认拒绝未命中的选择。"""
        if missing not in ("error", "ignore"):
            raise VmdEncodingError(f"morph：未知缺失处理方式 {missing!r}")
        matches = self._match_deletions(selection, missing)
        for offsets in matches.values():
            self._changes.update(dict.fromkeys(offsets))
        self._reserve_keys(matches)
        return self

    def _match_deletions(
        self,
        selection: MorphKeySelection,
        missing: Literal["error", "ignore"],
    ) -> dict[tuple[str, int], list[int]]:
        matches: dict[tuple[str, int], list[int]] = {}
        if selection.keys:
            index = self._get_index()
            for name, frame in dict.fromkeys(selection.keys):
                self._validate_name(name)
                VmdCodec.validate_frame(frame, context=f"morph {name!r}")
                self._require_clear(name, frame)
                offset = index.key(name, frame)
                if offset is not None:
                    matches[name, frame] = [offset]
                elif missing == "error":
                    raise VmdEditConflictError(
                        f"morph {name!r} @ frame {frame}：来源缺少键"
                    )
        elif selection.frame_range is not None and selection.names:
            start, end = selection.frame_range
            if start == end:
                return matches
            index = self._get_index()
            for name in dict.fromkeys(selection.names):
                self._validate_name(name)
                if name in self._whole_tracks or self._replacement is not None:
                    self._require_clear(name)
                for frame in self._keys.get(name, ()):
                    if start <= frame < end:
                        self._require_clear(name, frame)
                track_matches = {
                    (name, frame): offsets
                    for frame, offsets in index.track(name).items()
                    if start <= frame < end
                }
                if not track_matches and missing == "error":
                    raise VmdEditConflictError(
                        f"morph {name!r} @ frames [{start}, {end})：来源缺少键"
                    )
                matches.update(track_matches)
        return matches

    def plan(self) -> VmdEditPlan:
        """验证大小约束并生成独立于后续操作的只读计划。"""
        source = self._source
        info = source.section(VmdSection.MORPH)
        span = info.span
        assert span is not None
        model_name = (
            self._model_name if self._model_name != source.raw_model_name else None
        )
        morph_start, morph_end = span
        replacement = self._replacement
        if replacement is not None:
            added, updated, deleted = len(replacement), 0, info.count
            tracks = tuple(dict.fromkeys(name for name, _ in replacement))
        else:
            added = len(self._additions)
            deleted = sum(record is None for record in self._changes.values())
            updated = len(self._changes) - deleted
            tracks = tuple(sorted(self._whole_tracks.union(self._keys)))

        new_count = info.count + added - deleted
        source_size = len(source.source_bytes)
        output_size = source_size + (added - deleted) * VmdCodec.morph.size
        if new_count > min(source.options.max_section_frames, VmdCodec.max_frame):
            raise VmdEncodingError("morph.count：编辑后超过段帧数上限")
        if output_size > source.options.max_file_bytes:
            raise VmdEncodingError("VMD 编辑结果超过 max_file_bytes")

        morph_section: bytes | None = None
        if replacement is not None or added or updated or deleted:
            prefix = VmdCodec.uint32.pack(new_count)
            if replacement is not None:
                morph_section = b"".join((prefix, *replacement.values()))
            else:
                morph_section = self._patch_records(prefix, morph_start, morph_end)
            if morph_section == memoryview(source.source_bytes)[morph_start:morph_end]:
                morph_section = None
                added = updated = deleted = 0

        summary = VmdEditSummary(
            model_name is not None,
            morph_section is not None,
            replacement is not None,
            tracks,
            added,
            updated,
            deleted,
            source_size,
            output_size,
        )
        return VmdEditPlan(source, summary, model_name, morph_section)

    @staticmethod
    def replace_vmd_morphs(
        source: str | Path,
        frames: Iterable[VmdMorphFrame],
        output: str | Path,
        *,
        model_name: str | None = None,
    ) -> VmdEditResult:
        """另存整段 Morph 已替换的 VMD，可选覆盖模型名称。"""
        edit = VmdDocument.from_file(source).edit().replace_morph_frames(frames)
        if model_name is not None:
            edit.rename_model(model_name)
        return VmdEditPlan.apply(edit.plan(), output)

    def _patch_records(self, prefix: bytes, start: int, end: int) -> bytes:
        original = memoryview(self._source.source_bytes)
        parts: list[bytes | memoryview] = [prefix]
        cursor = start + VmdCodec.uint32.size
        for offset, record in sorted(self._changes.items()):
            if cursor < offset:
                parts.append(original[cursor:offset])
            if record is not None:
                parts.append(record)
            cursor = offset + VmdCodec.morph.size
        parts.append(original[cursor:end])
        parts.extend(self._additions)
        return b"".join(parts)

    def _encode_records(
        self, frames: Iterable[VmdMorphFrame], *, track_name: str | None = None
    ) -> dict[tuple[str, int], bytes]:
        records: dict[tuple[str, int], bytes] = {}
        for frame in frames:
            if not isinstance(frame, VmdMorphFrame):
                raise VmdEncodingError("morph：帧必须为 VmdMorphFrame")
            name, number = frame.morph_name, frame.frame_number
            if track_name is not None and track_name != name:
                raise VmdEncodingError(
                    f"morph {track_name!r}：输入记录的名称为 {name!r}"
                )
            if len(records) >= self._source.options.max_section_frames:
                raise VmdEncodingError("morph.count：输入超过段帧数上限")
            record = VmdCodec.encode_morph(name, number, frame.weight)
            key = (name, number)
            if key in records:
                raise VmdEditConflictError(
                    f"morph {name!r} @ frame {number}：输入键重复"
                )
            records[key] = record
        return records

    def _get_index(self) -> _MorphIndex:
        if self._index is None:
            self._index = _MorphIndex(self._source)
        return self._index

    @staticmethod
    def _validate_name(name: str) -> None:
        VmdCodec.encode_name(name, VmdCodec.track_name_width, context="morph.name")

    def _require_clear(self, name: str, frame: int | None = None) -> None:
        frames = self._keys.get(name)
        if (
            self._replacement is not None
            or name in self._whole_tracks
            or (frames is not None and (frame is None or frame in frames))
        ):
            where = f" @ frame {frame}" if frame is not None else ""
            raise VmdEditConflictError(f"morph {name!r}{where}：与已有编辑重叠")

    def _reserve_keys(self, keys: Iterable[tuple[str, int]]) -> None:
        for name, frame in keys:
            self._keys.setdefault(name, set()).add(frame)
