"""针对本地真实 PMX 与 VMD 语料库的冒烟测试。"""

from pathlib import Path

import pytest

from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.parsers.vmd_parser import VmdParser

DATA_DIR = Path(__file__).parent / "data"


def corpus_cases(directory: str, suffix: str):
    """返回稳定的参数；语料库不存在时返回一个显式跳过项。"""
    files = sorted((DATA_DIR / directory).rglob(f"*.{suffix}"))
    if not files:
        return [
            pytest.param(
                None,
                id=f"no-{suffix}-corpus",
                marks=pytest.mark.skip(
                    reason=f"local {suffix.upper()} corpus not found"
                ),
            )
        ]
    return [pytest.param(path, id=path.stem) for path in files]


@pytest.mark.corpus
@pytest.mark.slow
@pytest.mark.parametrize("pmx_path", corpus_cases("test_models", "pmx"))
def test_pmx20_corpus_parses_completely(pmx_path):
    """每个可用的 PMX 2.0 模型都必须从 Joint 一直解析到 EOF。"""
    parser = PmxParser()
    result = parser.parse_file_partial(pmx_path)
    model = parser.parse_file(pmx_path)

    assert model.header is not None
    assert model.vertices
    assert model.faces
    assert model.materials
    assert model.bones
    assert model.morphs
    assert model.frames
    assert model.rigidbodies
    assert model.joints
    assert result.report.final_offset == result.report.file_size
    assert result.report.trailing_bytes == 0
    assert result.report.missing_sections == ()
    assert result.report.is_complete
    assert model.validate()


@pytest.mark.corpus
@pytest.mark.slow
@pytest.mark.parametrize("vmd_path", corpus_cases("test_vmds", "vmd"))
def test_vmd_corpus_parses_through_public_path(vmd_path):
    """每个可用的 VMD 动作都必须通过默认路径解析成功。"""
    motion = VmdParser().parse_file(vmd_path)
    frame_count = sum(
        len(frames)
        for frames in (
            motion.bone_frames,
            motion.morph_frames,
            motion.camera_frames,
            motion.light_frames,
            motion.shadow_frames,
            motion.ik_frames,
        )
    )

    assert motion.header is not None
    assert frame_count > 0
