"""固定独立样本上的现有 VMD 语义行为。"""

from pathlib import Path
from typing import Literal, cast

import pytest

from pypmxvmd import load_vmd, save_vmd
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


@pytest.mark.xfail(
    reason="语义读取尚未将阴影模式转换为 ShadowMode", raises=AssertionError
)
def test_legacy_shadow_enum(tmp_path: Path, reader: Reader) -> None:
    """记录现有读写器在合法阴影模式上的类型差异。"""
    source = tmp_path / "shadow.vmd"
    source.write_bytes(VmdBuilder.build())
    frame = read_motion(source, reader).shadow_frames[0]
    assert frame.shadow_mode is ShadowMode.MODE1


@pytest.mark.xfail(reason="语义读取尚未支持 cp932 扩展名称", raises=AssertionError)
def test_legacy_cp932_extension(tmp_path: Path, reader: Reader) -> None:
    """记录现有读取路径丢失扩展字的情况。"""
    source = tmp_path / "cp932.vmd"
    source.write_bytes(VmdBuilder.build(VmdBuilder.morph(b"\xee\xe0", 2, 0.5)))
    assert read_motion(source, reader).morph_frames[0].morph_name == "髙"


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
