"""索引定宽命名记录并从来源字节重建段。"""

from collections.abc import Iterable, Mapping

from ..io.vmd_codec import VmdCodec
from ..io.vmd_layout import VmdSection
from .vmd_edit_plan import VmdEditConflictError


class VmdRecordIndex:
    """按可解码名称与帧号索引来源记录的偏移。"""

    def __init__(self, data: bytes, offsets: range, section: VmdSection) -> None:
        self._section: VmdSection = section
        self._tracks: dict[str, dict[int, int | list[int]]] = {}
        self._ambiguous: dict[str, tuple[int, int]] = {}
        self._raw_names: dict[str, tuple[bytes, int]] = {}
        name_cache: dict[bytes, str] = {}
        unpack_count = VmdCodec.uint32.unpack_from
        width = VmdCodec.track_name_width
        for offset in offsets:
            field = data[offset : offset + width]
            raw = field.partition(b"\0")[0]
            name = name_cache.get(raw)
            if name is None:
                name = VmdCodec.decode_name(
                    field, context=f"{self._section}.name @ {offset}"
                )
                name_cache[raw] = name
            previous = self._raw_names.get(name)
            if previous is None:
                self._raw_names[name] = (raw, offset)
            elif previous[0] != raw:
                self._ambiguous.setdefault(name, (previous[1], offset))
            frame = unpack_count(data, offset + width)[0]
            track = self._tracks.get(name)
            if track is None:
                self._tracks[name] = {frame: offset}
                continue
            existing = track.get(frame)
            if existing is None:
                track[frame] = offset
            elif isinstance(existing, int):
                track[frame] = [existing, offset]
            else:
                existing.append(offset)

    def track(self, name: str) -> dict[int, list[int]]:
        """返回指定原名的记录索引。"""
        if name in self._ambiguous:
            first, second = self._ambiguous[name]
            raise VmdEditConflictError(
                f"{self._section} {name!r} @ {first}, {second}：不同来源名称字节解码为同名"
            )
        result: dict[int, list[int]] = {}
        for frame, offset in self._tracks.get(name, {}).items():
            if isinstance(offset, int):
                result[frame] = [offset]
            else:
                result[frame] = offset
        return result

    def key(self, name: str, frame: int) -> int | None:
        """查找唯一的精确键，报告重复来源记录。"""
        if name in self._ambiguous:
            first, second = self._ambiguous[name]
            raise VmdEditConflictError(
                f"{self._section} {name!r} @ {first}, {second}：不同来源名称字节解码为同名"
            )
        matches = self._tracks.get(name, {}).get(frame)
        if matches is None:
            return None
        if isinstance(matches, int):
            return matches
        raise VmdEditConflictError(
            f"{self._section} {name!r} @ frame {frame}：来源有重复键，偏移 {matches}"
        )

    def name_field(self, name: str) -> bytes | None:
        """返回已排除歧义的现有名称编码，使用零填充。"""
        raw = self._raw_names.get(name)
        if raw is None:
            return None
        return raw[0].ljust(VmdCodec.track_name_width, b"\0")

    @staticmethod
    def patch(
        source: bytes,
        span: tuple[int, int],
        width: int,
        count: int,
        changes: Mapping[int, bytes | None],
        additions: Iterable[bytes],
    ) -> bytes:
        """复制未修改的记录区间，逐个应用变更并追加新记录。"""
        start, end = span
        original = memoryview(source)
        parts: list[bytes | memoryview] = [VmdCodec.uint32.pack(count)]
        cursor = start + VmdCodec.uint32.size
        for offset, record in sorted(changes.items()):
            if cursor < offset:
                parts.append(original[cursor:offset])
            if record is not None:
                parts.append(record)
            cursor = offset + width
        parts.append(original[cursor:end])
        parts.extend(additions)
        return b"".join(parts)
