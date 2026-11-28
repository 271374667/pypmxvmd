"""带边界检查的 PMX 二进制数据小端游标。"""

from __future__ import annotations

import struct
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterator, NoReturn, Union, cast

from pypmxvmd.common.pmx.document import BinarySpan, FieldPath, FieldValueType
from pypmxvmd.common.pmx.errors import PmxFormatError
from pypmxvmd.common.pmx.limits import DEFAULT_PMX_LIMITS, PmxLimits

BytesLike = Union[bytes, bytearray, memoryview]

_SIGNED_INDEX_STRUCTS = {
    2: struct.Struct("<h"),
    4: struct.Struct("<i"),
}
_UNSIGNED_INDEX_STRUCTS = {
    2: struct.Struct("<H"),
    4: struct.Struct("<I"),
}
_UNSIGNED_INDEX_TRIPLET_STRUCTS = {
    1: struct.Struct("<3B"),
    2: struct.Struct("<3H"),
    4: struct.Struct("<3I"),
}
_INDEX_FORMATS = {
    (1, True): "<b",
    (2, True): "<h",
    (4, True): "<i",
    (1, False): "<B",
    (2, False): "<H",
    (4, False): "<I",
}


@dataclass(frozen=True, slots=True)
class PmxByteSpan:
    """在具名 PMX 区段处于活动状态时消耗的字节范围。"""

    name: str
    start_offset: int
    end_offset: int

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("PMX span name cannot be empty")
        if self.start_offset < 0:
            raise ValueError("PMX span start offset cannot be negative")
        if self.end_offset < self.start_offset:
            raise ValueError("PMX span end offset cannot precede its start")


@lru_cache(maxsize=128)
def _little_endian_struct(format_string: str) -> struct.Struct:
    """编译结构体格式，同时禁止本机或外部字节序。"""
    if not format_string:
        raise ValueError("struct format cannot be empty")

    prefix = format_string[0]
    if prefix in "@=<>!":
        if prefix != "<":
            raise ValueError("PMX struct formats must use little-endian '<'")
        normalized = format_string
    else:
        normalized = f"<{format_string}"
    return struct.Struct(normalized)


class PmxCursor:
    """带显式位置与失败上下文的只读 PMX 数据源。"""

    def __init__(
        self,
        data: BytesLike,
        section: str = "header",
        limits: PmxLimits = DEFAULT_PMX_LIMITS,
        *,
        track_fields: bool = False,
    ) -> None:
        if not section:
            raise ValueError("PMX cursor section cannot be empty")

        try:
            view = memoryview(data).cast("B")
        except (TypeError, ValueError) as exc:
            raise TypeError(
                "PMX cursor data must be a contiguous bytes-like object"
            ) from exc

        self._data = view
        self._position = 0
        self._section = section
        self._limits = limits
        self._spans: list[PmxByteSpan] = []
        self._track_fields = track_fields
        self._field_spans: list[BinarySpan] = []
        self._record_spans: list[PmxByteSpan] = []

        if len(view) > limits.max_source_bytes:
            self._fail(
                f"PMX source exceeds max_source_bytes={limits.max_source_bytes}",
                offset=0,
            )

    @property
    def position(self) -> int:
        """当前绝对字节偏移量。"""
        return self._position

    @property
    def remaining(self) -> int:
        """尚未读取的源字节数。"""
        return len(self._data) - self._position

    @property
    def size(self) -> int:
        """数据源总字节数。"""
        return len(self._data)

    @property
    def section(self) -> str:
        """附加到后续失败信息上的区段名称。"""
        return self._section

    @property
    def limits(self) -> PmxLimits:
        """此游标强制执行的资源限制。"""
        return self._limits

    @property
    def spans(self) -> tuple[PmxByteSpan, ...]:
        """按遇到顺序排列的已完成区段跨度。"""
        return tuple(self._spans)

    @property
    def field_spans(self) -> tuple[BinarySpan, ...]:
        """按遇到顺序排列的已完成定宽字段跨度。"""
        return tuple(self._field_spans)

    @property
    def record_spans(self) -> tuple[PmxByteSpan, ...]:
        """按遇到顺序排列的已完成变宽记录跨度。"""
        return tuple(self._record_spans)

    def mark_record(self, name: str, start_offset: int) -> None:
        """当跨度跟踪启用时，登记一条已成功消耗的记录。"""
        if not self._track_fields:
            return
        if isinstance(start_offset, bool) or not isinstance(start_offset, int):
            raise TypeError("PMX record span start must be an integer")
        if not 0 <= start_offset < self._position:
            raise ValueError("PMX record span must cover consumed source bytes")
        self._record_spans.append(PmxByteSpan(name, start_offset, self._position))

    def set_section(self, section: str) -> None:
        """将非空的 PMX 区段名称附加到后续读取。"""
        if not section:
            raise ValueError("PMX cursor section cannot be empty")
        self._section = section

    def set_position(self, position: int) -> None:
        """在校验数据源边界后移动到绝对字节偏移量。"""
        if not isinstance(position, int) or isinstance(position, bool):
            self._fail("PMX position must be an integer")
        if not 0 <= position <= self.size:
            self._fail(f"PMX position {position} is outside 0..{self.size}")
        self._position = position

    def read_exact(self, size: int) -> bytes:
        """精确读取 ``size`` 个字节，失败时不部分推进位置。"""
        if not isinstance(size, int) or isinstance(size, bool):
            self._fail("PMX read size must be an integer")
        if size < 0:
            self._fail(f"PMX read size cannot be negative: {size}")
        if size > self.remaining:
            self._fail(
                f"Truncated PMX data: need {size} bytes, only {self.remaining} remain"
            )

        start = self._position
        self._position += size
        return self._data[start : start + size].tobytes()

    def skip(self, size: int) -> None:
        """按经校验的字节数推进。"""
        if not isinstance(size, int) or isinstance(size, bool):
            self._fail("PMX read size must be an integer")
        if size < 0:
            self._fail(f"PMX read size cannot be negative: {size}")
        if size > self.remaining:
            self._fail(
                f"Truncated PMX data: need {size} bytes, only {self.remaining} remain"
            )
        self._position += size

    def unpack(self, format_string: str) -> tuple[Any, ...]:
        """解包一条显式小端定长记录。"""
        try:
            record = _little_endian_struct(format_string)
        except (struct.error, ValueError) as exc:
            self._fail(f"Invalid PMX struct format {format_string!r}: {exc}")
        start = self._position
        if record.size > self.remaining:
            self._fail(
                "Truncated PMX data: "
                f"need {record.size} bytes, only {self.remaining} remain"
            )
        try:
            values = record.unpack_from(self._data, start)
        except struct.error as exc:  # pragma: no cover - 边界检查已在上方完成
            self._fail(f"Could not unpack PMX record {format_string!r}: {exc}")
        self._position = start + record.size
        return values

    def unpack_field(
        self,
        field_path: str,
        format_string: str,
        value_type: FieldValueType,
    ) -> tuple[Any, ...]:
        """解包一个定宽字段，并按需登记其源跨度。"""
        start = self._position
        values = self.unpack(format_string)
        if self._track_fields:
            self._field_spans.append(
                BinarySpan(
                    FieldPath(field_path),
                    start,
                    self._position,
                    format_string,
                    value_type,
                )
            )
        return values

    def read_index(self, size: int, *, signed: bool = True) -> int:
        """读取带显式符号性的 1/2/4 字节 PMX 索引。

        非顶点 PMX 索引为有符号数，因此 ``-1`` 可表示无目标。
        顶点索引为无符号数，应使用 ``signed=False``。
        """
        if size not in (1, 2, 4) or signed not in (True, False):
            self._fail(f"Invalid PMX index size {size}; expected 1, 2, or 4")
        start = self._position
        if size > self.remaining:
            self._fail(
                f"Truncated PMX data: need {size} bytes, only {self.remaining} remain"
            )

        if size == 1:
            value = int(self._data[start])
            if signed and value >= 0x80:
                value -= 0x100
        else:
            records = _SIGNED_INDEX_STRUCTS if signed else _UNSIGNED_INDEX_STRUCTS
            value = cast(int, records[size].unpack_from(self._data, start)[0])
        self._position = start + size
        return value

    def read_index_triplets(self, size: int, count: int) -> list[list[int]]:
        """通过一次边界检查读取无符号 PMX 顶点索引三元组。

        Args:
            size: 由头部选定的顶点索引宽度（字节）。
            count: 要读取的完整三角形记录数。

        Returns:
            按源顺序，每个三角形对应一个三索引列表。

        Raises:
            PmxFormatError: 宽度、计数或剩余源字节数无效。
        """
        record = _UNSIGNED_INDEX_TRIPLET_STRUCTS.get(size)
        if record is None:
            self._fail(f"Invalid PMX index size {size}; expected 1, 2, or 4")
        if not isinstance(count, int) or isinstance(count, bool):
            self._fail("PMX index triplet count must be an integer")
        if count < 0:
            self._fail(f"PMX index triplet count cannot be negative: {count}")

        start = self._position
        total_size = record.size * count
        if total_size > self.remaining:
            complete_indices = self.remaining // size
            self._position = start + complete_indices * size
            self._fail(
                f"Truncated PMX data: need {size} bytes, only {self.remaining} remain"
            )
        end = start + total_size
        values = [
            [cast(int, item[0]), cast(int, item[1]), cast(int, item[2])]
            for item in record.iter_unpack(self._data[start:end])
        ]
        self._position = end
        return values

    def read_index_field(
        self, field_path: str, size: int, *, signed: bool = True
    ) -> int:
        """读取并按需登记一个定宽 PMX 索引字段。"""
        format_string = _INDEX_FORMATS.get((size, signed))
        if format_string is None:
            self._fail(f"Invalid PMX index size {size}; expected 1, 2, or 4")
        start = self._position
        value = self.read_index(size, signed=signed)
        if self._track_fields:
            self._field_spans.append(
                BinarySpan(
                    FieldPath(field_path),
                    start,
                    self._position,
                    format_string,
                    "index",
                )
            )
        return value

    def mark_fixed_records(
        self,
        name_prefix: str,
        start_offset: int,
        record_size: int,
        count: int,
    ) -> None:
        """在批量读取成功后登记等宽记录。"""
        if not self._track_fields:
            return
        if not name_prefix:
            raise ValueError("PMX record span prefix cannot be empty")
        if record_size <= 0 or count < 0:
            raise ValueError("PMX fixed record size/count is invalid")
        end_offset = start_offset + record_size * count
        if start_offset < 0 or end_offset != self._position:
            raise ValueError("PMX fixed record spans must cover the latest batch read")
        self._record_spans.extend(
            PmxByteSpan(
                f"{name_prefix}[{index}]",
                start_offset + index * record_size,
                start_offset + (index + 1) * record_size,
            )
            for index in range(count)
        )

    def read_count_field(self, field_path: str, label: str) -> int:
        """将非结构性的非负 int32 参数作为字段读取。"""
        offset = self._position
        count = cast(int, self.unpack_field(field_path, "<i", "int")[0])
        if count < 0:
            self._fail(f"Negative PMX {label}: {count}", offset=offset)
        if count > self._limits.max_count:
            self._fail(
                f"PMX {label} {count} exceeds limit {self._limits.max_count}",
                offset=offset,
            )
        return count

    def read_count(self, label: str = "record", *, limit: int | None = None) -> int:
        """读取并校验有符号的 PMX 集合计数。"""
        offset = self._position
        count = cast(int, self.unpack("<i")[0])
        effective_limit = self._limits.max_count if limit is None else limit
        if effective_limit <= 0:
            raise ValueError("PMX count limit must be greater than zero")
        if count < 0:
            self._fail(f"Negative PMX {label}: {count}", offset=offset)
        if count > effective_limit:
            self._fail(
                f"PMX {label} {count} exceeds limit {effective_limit}", offset=offset
            )
        return count

    def read_string(self, encoding: str) -> str:
        """以严格解码方式读取 PMX 长度前缀字符串。"""
        length_offset = self._position
        length = cast(int, self.unpack("<i")[0])
        if length < 0:
            self._fail(
                f"Negative PMX string byte length: {length}", offset=length_offset
            )
        if length > self._limits.max_string_bytes:
            self._fail(
                "PMX string byte length "
                f"{length} exceeds limit {self._limits.max_string_bytes}",
                offset=length_offset,
            )

        payload_offset = self._position
        payload = self.read_exact(length)
        try:
            return payload.decode(encoding)
        except (LookupError, UnicodeDecodeError) as exc:
            self._fail(f"Invalid PMX {encoding} string: {exc}", offset=payload_offset)

    @contextmanager
    def span(self, name: str) -> Iterator["PmxCursor"]:
        """记录在具名区段中消耗的字节，包括读取失败的情形。"""
        previous_section = self._section
        start = self._position
        self.set_section(name)
        try:
            yield self
        finally:
            self._spans.append(PmxByteSpan(name, start, self._position))
            self._section = previous_section

    def _fail(self, message: str, *, offset: int | None = None) -> NoReturn:
        raise PmxFormatError(
            message,
            section=self._section,
            offset=self._position if offset is None else offset,
        )
