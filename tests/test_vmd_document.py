"""验证 VMD 0002 文档的字节范围与兼容策略。"""

from dataclasses import FrozenInstanceError
from hashlib import sha256
from pathlib import Path
from struct import pack

import pytest

from pypmxvmd import (
    VmdFormatError,
    VmdReadOptions,
    VmdSection,
    load_vmd_document,
    parse_vmd_document,
)
from tests.fixtures.vmd_builder import VmdBuilder


def test_document_sections_and_morph_snapshots(tmp_path: Path) -> None:
    """依据独立构造的段验证计数、区间与字段。"""
    morph = VmdBuilder.morph(b"\xee\xe0\0\xfd", 19, 0.25)
    data = VmdBuilder.build(morph, morph)
    source = tmp_path / "motion.vmd"
    source.write_bytes(data)
    document = load_vmd_document(source)
    assert document.source_bytes == data
    assert document.source_sha256 == sha256(data).hexdigest()
    assert document.source_path == source.resolve()
    assert document.sections == parse_vmd_document(data).sections
    assert document.version == 2
    assert document.raw_model_name == VmdBuilder.model_name
    assert document.model_name == "model"
    assert document.tail_span == (len(data), len(data))
    assert document.diagnostics == ()

    offset = 50
    for kind, section_bytes, count in zip(
        VmdSection,
        (
            VmdBuilder.bone,
            pack("<I", 2) + morph * 2,
            VmdBuilder.camera,
            VmdBuilder.light,
            VmdBuilder.shadow,
            VmdBuilder.ik,
        ),
        (1, 2, 1, 1, 1, 2),
        strict=True,
    ):
        info = document.section(kind)
        assert info.present
        assert info.count == count
        assert info.length == len(section_bytes)
        assert info.span == (offset, offset + len(section_bytes))
        assert data[offset : offset + info.length] == section_bytes
        offset += info.length

    frames = document.read_morph_frames()
    assert tuple(frame.to_list() for frame in frames) == (["髙", 19, 0.25],) * 2
    assert frames[0] is not frames[1]
    frames[0].morph_name = "other"
    assert document.read_morph_frames()[0].morph_name == "髙"
    with pytest.raises(FrozenInstanceError):
        setattr(document, "model_name", "other")


def test_document_caches_bone_frames_and_stays_immutable() -> None:
    """不可变来源快照复用同一份骨骼帧元组, 且不改变相等性和不可变性。"""
    data = VmdBuilder.build()
    document = parse_vmd_document(data)
    first = document.read_bone_frames()
    second = document.read_bone_frames()
    assert first == second
    assert first is second
    assert parse_vmd_document(data).read_bone_frames() == first
    with pytest.raises(FrozenInstanceError):
        setattr(document, "_bone_frame_cache", None)  # noqa: B010 - 冻结对象应拒绝写入
    assert document.source_bytes == data


def test_document_tail_policy() -> None:
    """区分缺失段、零计数、截断计数和未知尾缀。"""
    prefix = VmdBuilder.build()[: 50 + len(VmdBuilder.bone) + 4]
    with pytest.raises(VmdFormatError, match=r"camera\.count @ \d+：截断"):
        parse_vmd_document(prefix)
    compatibility = VmdReadOptions(allow_missing_tail_sections=True)
    document = parse_vmd_document(prefix + bytes(4), options=compatibility)
    assert document.section(VmdSection.CAMERA).present
    assert document.section(VmdSection.CAMERA).count == 0
    assert document.section(VmdSection.LIGHT).span is None
    assert [item.section for item in document.diagnostics] == [
        VmdSection.LIGHT,
        VmdSection.SHADOW,
        VmdSection.IK,
    ]
    with pytest.raises(VmdFormatError, match=r"camera\.count @ \d+：截断"):
        parse_vmd_document(prefix + bytes(3), options=compatibility)
    with pytest.raises(VmdFormatError, match=r"morph\.count @ \d+：截断"):
        parse_vmd_document(prefix[:-4], options=compatibility)

    full = VmdBuilder.build()
    with pytest.raises(VmdFormatError, match=r"tail @ \d+"):
        parse_vmd_document(full + b"extension")
    opaque = parse_vmd_document(
        full + b"extension", options=VmdReadOptions(allow_opaque_tail=True)
    )
    assert opaque.tail_span == (len(full), len(full) + 9)
    assert opaque.diagnostics[0].code == "opaque_tail"


@pytest.mark.parametrize(
    ("data", "label"),
    [
        (VmdBuilder.build()[:29], r"header\.signature @ 0"),
        (VmdBuilder.build().replace(b"0002", b"file", 1), "VMD 0002"),
        (VmdBuilder.build()[:49], r"header\.model_name @ 30"),
        (VmdBuilder.build()[:100], r"bone\.records @ 54"),
        (VmdBuilder.build()[:-1], r"ik\[1\]\.header @ \d+"),
        (VmdBuilder.build()[:-12], r"ik\[0\]\.items @ \d+"),
    ],
)
def test_document_rejects_truncated_records(data: bytes, label: str) -> None:
    """拒绝缺少已声明记录的数据，即使打开兼容选项。"""
    with pytest.raises(VmdFormatError, match=label):
        parse_vmd_document(
            data,
            options=VmdReadOptions(
                allow_missing_tail_sections=True, allow_opaque_tail=True
            ),
        )


def test_document_limits_and_lazy_invalid_names(tmp_path: Path) -> None:
    """验证在创建帧对象之前检查长度与计数。"""
    data = VmdBuilder.build(VmdBuilder.morph(b"\x82", 1, 0.5))
    invalid = data[:30] + b"\x82\0" + data[32:]
    source = tmp_path / "invalid-name.vmd"
    source.write_bytes(invalid)
    small = VmdReadOptions(max_file_bytes=len(data) - 1)
    with pytest.raises(VmdFormatError, match="max_file_bytes"):
        load_vmd_document(source, options=small)
    with pytest.raises(VmdFormatError, match="max_file_bytes"):
        parse_vmd_document(invalid, options=small)
    with pytest.raises(VmdFormatError, match=r"ik\.count @ \d+"):
        parse_vmd_document(invalid, options=VmdReadOptions(max_section_frames=1))
    with pytest.raises(VmdFormatError, match=r"ik\[0\]\.count @ \d+"):
        parse_vmd_document(invalid, options=VmdReadOptions(max_ik_items=1))

    document = parse_vmd_document(invalid)
    assert document.model_name is None
    assert document.raw_model_name == invalid[30:50]
    assert document.diagnostics[0].code == "invalid_model_name"
    with pytest.raises(VmdFormatError, match=r"morph\.name @ 169"):
        document.read_morph_frames()
