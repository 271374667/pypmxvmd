"""在来源坐标中编辑精确 Bone 关键帧的指定字段。"""

from collections.abc import Iterable
from typing import Literal

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from .vmd_document import VmdDocument, VmdSection
from .vmd_edit_plan import VmdEditConflictError
from .vmd_frame_codec import VmdBoneKey, VmdBoneTransform, VmdFrameCodec
from .vmd_record_index import VmdRecordIndex

KeyMode = Literal["insert", "update", "upsert"]
_Key = tuple[str, int]


class VmdBoneEditor:
    """记录每个 Bone 键已授权修改的字段。"""

    def __init__(self, document: VmdDocument) -> None:
        self._source: VmdDocument = document
        self._index: VmdRecordIndex | None = None
        self._pending: dict[_Key, bytes] = {}
        self._fields: dict[_Key, frozenset[str]] = {}

    @property
    def has_edits(self) -> bool:
        """返回是否存在指定键的请求。"""
        return bool(self._pending)

    def set(self, keys: Iterable[VmdBoneKey | VmdBoneTransform], mode: KeyMode) -> None:
        """原子地准备一组完整键或局部变换。"""
        if mode not in ("insert", "update", "upsert"):
            raise VmdEncodingError(f"bone：未知写入模式 {mode!r}")
        changes: dict[_Key, bytes] = {}
        active_fields: dict[_Key, frozenset[str]] = {}
        for entry in keys:
            name, frame = entry.bone_name, entry.frame_number
            key = (name, frame)
            VmdCodec.validate_frame(frame, context="bone")
            VmdCodec.encode_name(name, 15, context="bone.name")
            if len(changes) >= self._source.options.max_section_frames:
                raise VmdEncodingError("bone.count：输入超过段帧数上限")
            if key in changes:
                raise VmdEditConflictError(f"bone {name!r} @ frame {frame}：输入键重复")
            index = self._get_index()
            offset = index.key(name, frame)
            if offset is None and mode == "update":
                raise VmdEditConflictError(f"bone {name!r} @ frame {frame}：来源缺少键")
            if mode == "insert" and (offset is not None or key in self._pending):
                raise VmdEditConflictError(f"bone {name!r} @ frame {frame}：键已存在")

            base = self._pending.get(key)
            if base is None and offset is not None:
                base = self._source.source_bytes[
                    offset : offset + VmdFrameCodec.bone.size
                ]
            original_name = index.name_field(name) if base is None else base[:15]
            if isinstance(entry, VmdBoneKey):
                fields = frozenset({"position", "rotation", "interpolation"})
                record = VmdFrameCodec.encode_bone(entry)
            else:
                fields, record = self._transform(entry, base)
            existing = self._fields.get(key, frozenset())
            if fields.intersection(existing):
                raise VmdEditConflictError(
                    f"bone {name!r} @ frame {frame}：变换字段重叠"
                )
            active_fields[key] = fields | existing
            changes[key] = (
                record if original_name is None else original_name + record[15:]
            )
        self._pending.update(changes)
        self._fields.update(active_fields)

    def section_bytes(self) -> bytes | None:
        """从源记录和已准备的编辑生成一段不可变数据。"""
        if not self.has_edits:
            return None
        info = self._source.section(VmdSection.BONE)
        span = info.span
        assert span is not None
        changes: dict[int, bytes | None] = {}
        additions: list[bytes] = []
        index = self._get_index()
        for (name, frame), record in self._pending.items():
            offset = index.key(name, frame)
            if offset is None:
                additions.append(record)
            else:
                changes[offset] = record
        count = info.count + len(additions)
        if count > min(self._source.options.max_section_frames, VmdCodec.max_frame):
            raise VmdEncodingError("bone.count：编辑后超过段帧数上限")
        return VmdRecordIndex.patch(
            self._source.source_bytes,
            span,
            VmdFrameCodec.bone.size,
            count,
            changes,
            additions,
        )

    def _get_index(self) -> VmdRecordIndex:
        if self._index is None:
            self._index = VmdRecordIndex(
                self._source.source_bytes, self._source._bone_offsets(), VmdSection.BONE
            )
        return self._index

    @staticmethod
    def _transform(
        entry: VmdBoneTransform, base: bytes | None
    ) -> tuple[frozenset[str], bytes]:
        if entry.position is None and entry.rotation_xyzw is None:
            raise VmdEncodingError("bone：至少指定一项位移或旋转")
        if base is None:
            base = VmdFrameCodec.encode_bone(
                VmdBoneKey(entry.bone_name, entry.frame_number)
            )
        record = bytearray(base)
        fields: set[str] = set()
        if entry.position is not None:
            VmdFrameCodec.validate_floats(entry.position, 3, "bone.position")
            VmdFrameCodec.vector.pack_into(
                record, VmdFrameCodec.bone_position_offset, *entry.position
            )
            fields.add("position")
        if entry.rotation_xyzw is not None:
            VmdFrameCodec.validate_rotation(entry.rotation_xyzw)
            VmdFrameCodec.quaternion.pack_into(
                record, VmdFrameCodec.bone_rotation_offset, *entry.rotation_xyzw
            )
            fields.add("rotation")
        return frozenset(fields), bytes(record)
