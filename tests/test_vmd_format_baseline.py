"""固定独立样本上的现有 VMD 语义行为。"""

from math import degrees
from pathlib import Path
from struct import pack
from typing import Literal, cast

import pytest

from pypmxvmd import (
    VmdEncodingError,
    VmdSection,
    load_vmd,
    load_vmd_document,
    load_vmd_text,
    save_vmd,
    save_vmd_text,
)
from pypmxvmd.common.models.vmd import ShadowMode, VmdMotion
from pypmxvmd.common.parsers.vmd_parser import VmdParser
from tests.fixtures.vmd_builder import VmdBuilder

Reader = Literal["python", "fast", "public"]


@pytest.fixture(params=("python", "fast", "public"))
def reader(request: pytest.FixtureRequest) -> Reader:
    """覆盖两条 Python 路径和库的公开入口。"""
    return cast(Reader, request.param)


def read_motion(path: Path, reader: Reader) -> VmdMotion:
    """按指定路径读取同一份合成输入。"""
    parser = VmdParser()
    return {
        "python": parser._parse_file_python,
        "fast": parser.parse_file_fast,
        "public": load_vmd,
    }[reader](path)


def test_legacy_ik_layout(tmp_path: Path, reader: Reader) -> None:
    """验证一字节显示标志及变长 IK 条目不影响后续帧。"""
    source = tmp_path / "ik.vmd"
    source.write_bytes(VmdBuilder.build())
    motion = read_motion(source, reader)
    assert [frame.to_list() for frame in motion.ik_frames] == [
        [20, False, [["ik a", True], ["ik b", False]]],
        [21, True, []],
    ]


@pytest.mark.parametrize("mode", tuple(ShadowMode))
def test_legacy_shadow_enum(tmp_path: Path, reader: Reader, mode: ShadowMode) -> None:
    """验证合法阴影模式可以通过二进制与文本往返。"""
    source = tmp_path / "shadow.vmd"
    shadow = pack("<IIBf", 1, 8, int(mode), 0.25)
    fixture = VmdBuilder.build().replace(VmdBuilder.shadow, shadow, 1)
    source.write_bytes(fixture)
    motion = read_motion(source, reader)
    frame = motion.shadow_frames[0]
    assert frame.shadow_mode is mode
    assert frame.distance == 0.25
    binary = tmp_path / "roundtrip.vmd"
    text = tmp_path / "roundtrip.txt"
    save_vmd(motion, binary)
    save_vmd_text(motion, text)
    assert read_motion(binary, reader).shadow_frames[0].to_list() == frame.to_list()
    assert load_vmd_text(text).shadow_frames[0].shadow_mode is mode
    assert source.read_bytes() == fixture


def test_legacy_cp932_extension(tmp_path: Path, reader: Reader) -> None:
    """验证模型、骨骼、Morph 和 IK 名称使用同一编码。"""
    source = tmp_path / "cp932.vmd"
    name = b"\xee\xe0"
    data = VmdBuilder.build(VmdBuilder.morph(name, 2, 0.5))
    data = data[:30] + name.ljust(20, b"\0") + data[50:]
    data = data[:54] + name.ljust(15, b"\0") + data[69:]
    data = data.replace(b"ik a", b"\xee\xe0\0\0", 1)
    source.write_bytes(data)
    motion = read_motion(source, reader)
    assert motion.header.model_name == "髙"
    assert motion.morph_frames[0].morph_name == "髙"
    assert motion.bone_frames[0].bone_name == "髙"
    assert motion.ik_frames[0].ik_bones[0].bone_name == "髙"
    output = tmp_path / "roundtrip.vmd"
    save_vmd(motion, output)
    assert output.read_bytes().count(name) == 4


def test_legacy_vmd_one_layout(tmp_path: Path, reader: Reader) -> None:
    """保留旧版十字节模型名称和完整段边界 EOF。"""
    source = tmp_path / "old.vmd"
    data = VmdBuilder.build()
    source.write_bytes(data[:21] + b"file" + data[25:30] + b"test".ljust(10, b"\0"))
    motion = read_motion(source, reader)
    assert motion.header.to_list() == [1, "test"]
    assert motion.bone_frames == []


def test_trailing_partial_model_character_is_diagnosed(
    tmp_path: Path, reader: Reader
) -> None:
    """报告旧语义样本的尾字符截断，同时文档保留原字段。"""
    data = VmdBuilder.build()
    source = tmp_path / "old-name.vmd"
    field = b"A" * 19 + b"\x81"
    source.write_bytes(data[:30] + field + data[50:])
    with pytest.warns(UserWarning, match=r"header\.model_name @ 49"):
        assert read_motion(source, reader).header.model_name == "A" * 19
    doc = load_vmd_document(source)
    assert doc.model_name is None and doc.raw_model_name == field


def test_trailing_partial_bone_character_is_diagnosed(
    tmp_path: Path, reader: Reader
) -> None:
    """兼容实测定宽旧骨骼名，保留文档的原字节和精确选择边界。"""
    data = VmdBuilder.build()
    source = tmp_path / "old-bone-name.vmd"
    field = b"a" * 14 + b"\x81"
    source.write_bytes(data[:54] + field + data[69:])
    with pytest.warns(UserWarning, match=r"bone\.name @ 68"):
        assert read_motion(source, reader).bone_frames[0].bone_name == "a" * 14
    doc = load_vmd_document(source)
    assert doc.source_bytes[54:69] == field
    with pytest.raises(ValueError, match=r"bone\.name @ 54"):
        doc.read_bone_frames()


@pytest.mark.parametrize("flag", (0, 1))
def test_camera_binary_fields_and_perspective(
    tmp_path: Path, reader: Reader, flag: int
) -> None:
    """用独立相机记录核对弧度、控制点和透视位。"""
    output = tmp_path / "output.vmd"
    source = tmp_path / "source.vmd"
    camera = VmdBuilder.camera[:-1] + bytes((flag,))
    source.write_bytes(VmdBuilder.build().replace(VmdBuilder.camera, camera, 1))
    motion = read_motion(source, reader)
    (frame,) = motion.camera_frames
    assert frame.rotation == pytest.approx([degrees(1.0)] * 3)
    assert frame.interpolation == list(range(24))
    assert frame.perspective is (flag == 0)
    save_vmd(motion, output)
    assert load_vmd_document(output).read_section_bytes(VmdSection.CAMERA) == camera


@pytest.mark.parametrize(
    ("data", "message"),
    (
        (VmdBuilder.build(VmdBuilder.morph(b"\x82", 1, 0.5)), r"morph\.name @"),
        (VmdBuilder.build()[:51], r"bone\.count @ 50"),
        (VmdBuilder.build()[:-1], r"ik\[1\]\.header"),
        (
            VmdBuilder.build().replace(
                VmdBuilder.shadow, pack("<IIBf", 1, 8, 7, 0.25), 1
            ),
            r"阴影|shadow\.mode",
        ),
    ),
)
def test_semantic_implementations_reject_invalid_data(
    tmp_path: Path, reader: Reader, data: bytes, message: str
) -> None:
    """校验解析语义与优化路径的共同拒绝条件。"""
    input_path = tmp_path / "invalid.vmd"
    input_path.write_bytes(data)
    with pytest.raises(ValueError, match=message):
        read_motion(input_path, reader)


def test_legacy_writer_rejects_invalid_names_before_writing(tmp_path: Path) -> None:
    """验证写入非法名称时仍保留已存在的目标。"""
    target = tmp_path / "output.vmd"
    target.write_bytes(b"existing")
    motion = VmdMotion()
    motion.header.model_name = "あ" * 11
    with pytest.raises(VmdEncodingError, match="20 字节"):
        save_vmd(motion, target)
    assert target.read_bytes() == b"existing"


def test_legacy_bone_rewrite_normalizes_interpolation(tmp_path: Path) -> None:
    """验证语义另存会重写骨骼插值字节。"""
    source = tmp_path / "source.vmd"
    output = tmp_path / "converted.vmd"
    data = VmdBuilder.build()
    source.write_bytes(data)
    motion = load_vmd(source)
    motion.shadow_frames = []
    save_vmd(motion, output)
    assert source.read_bytes() == data
    start = 50 + 4 + 15 + 4 + 28
    assert data[start : start + 64] == VmdBuilder.interpolation
    assert output.read_bytes()[start : start + 64] != VmdBuilder.interpolation
