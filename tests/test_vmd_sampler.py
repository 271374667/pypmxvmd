"""验证分段采样的数值、帧号和离散状态。"""

from math import cos, pi, sin, sqrt

import pytest

from pypmxvmd import (
    VmdBoneKey,
    VmdCameraKey,
    VmdDocument,
    VmdEditConflictError,
    VmdIkKey,
    VmdIkToggle,
    VmdLightKey,
    VmdSampler,
    VmdSection,
    VmdSelection,
    VmdShadowKey,
    parse_vmd_document,
)
from pypmxvmd.common.models.vmd import VmdMorphFrame
from tests.fixtures.vmd_builder import VmdBuilder


def test_resample_curves_and_discrete_flags() -> None:
    """用可解析的 Bézier 中点核对骨骼、相机和其余段。"""
    start = VmdBoneKey("eye", 0)
    curve = bytearray(start.interpolation)
    curve[0], curve[4], curve[8], curve[12] = 0, 0, 127, 0
    end = VmdBoneKey("eye", 10, (10, 10, 10), (0, 1, 0, 0), bytes(curve))
    linear = bytes((20, 107, 20, 107))
    camera = [
        VmdCameraKey(0, 0, (0, 0, 0), (0, 0, 0), linear * 6, 20, 0),
        VmdCameraKey(
            10, 10, (10, 10, 10), (0, 1, 2), bytes((0, 127, 0, 0)) + linear * 5, 40, 1
        ),
    ]
    ik = (
        VmdIkKey(0, 0, (VmdIkToggle("a", 1),)),
        VmdIkKey(4, 1, (VmdIkToggle("b", 1),)),
        VmdIkKey(10, 0, (VmdIkToggle("a", 0),)),
    )
    initial = (
        VmdDocument.empty("model")
        .edit()
        .replace_bone_frames((start, end))
        .replace_camera_frames(camera)
        .replace_light_frames(
            (
                VmdLightKey(0, (0, 0, 0), (1, 0, 0)),
                VmdLightKey(10, (1, 1, 1), (3, 0, 0)),
            )
        )
        .replace_shadow_frames((VmdShadowKey(0, 0, 0.25), VmdShadowKey(10, 1, 0.75)))
        .replace_ik_frames(ik)
        .replace_morph_frames(
            (VmdMorphFrame("blink", 0, 0), VmdMorphFrame("blink", 10, 1))
        )
        .plan()
        .to_bytes()
    )
    document = parse_vmd_document(initial)
    sampler = VmdSampler(document)
    sample = sampler.sample(5, output_frame=2)
    assert sample.bones[0].position == pytest.approx((1.25, 5, 5))
    assert sample.bones[0].rotation_xyzw == pytest.approx((0, sqrt(0.5), 0, sqrt(0.5)))
    assert sample.morphs[0].to_list() == ["blink", 2, 0.5]
    assert sample.camera is not None
    assert sample.camera.position == pytest.approx((1.25, 5, 5))
    assert sample.camera.rotation_radians == (0, 0.5, 1)
    assert (sample.camera.fov, sample.camera.perspective_flag) == (30, 0)
    assert sample.light == VmdLightKey(2, (0.5, 0.5, 0.5), (2, 0, 0))
    assert sample.shadow == VmdShadowKey(2, 0, 0.25)
    assert sample.ik == VmdIkKey(2, 1, (VmdIkToggle("a", 1), VmdIkToggle("b", 1)))
    output = sampler.resample({3: 10, 0: 2.5})
    assert output.model_name == "model"
    assert [frame.weight for frame in output.read_morph_frames()] == [0.25, 1]
    assert output.read_ik_frames()[1].toggles[0].enabled == 0
    assert document.source_bytes == initial


@pytest.mark.parametrize("physics_markers", [None, b"\x63\x0f"])
def test_consistent_curve_copies_with_optional_physics_markers(
    physics_markers: bytes | None,
) -> None:
    """核对独立播放器复测用的曲线输入与两种端点策略。"""
    linear = bytes((20,) * 8 + (107,) * 8)
    points = bytes((0, 0, 0, 127, 0, 127, 0, 127, 127, 127, 127, 127, 0, 127, 127, 0))
    # 第一组的 Z 和旋转首控制点可能被物理标志占用。
    first = (
        points if physics_markers is None else points[:2] + physics_markers + points[4:]
    )
    tail = points[1:] + b"\0" + points[2:] + b"\0\0" + points[3:] + b"\0\0\0"
    start_block = (
        linear + linear[1:] + b"\0" + linear[2:] + b"\0\0" + linear[3:] + b"\0\0\0"
    )
    source = (
        VmdDocument.empty("Five Bones")
        .edit()
        .replace_bone_frames(
            (
                VmdBoneKey("Root", 0, interpolation=start_block),
                VmdBoneKey("Root", 10, (8, 6, 4), (0, 0, 1, 0), first + tail),
            )
        )
        .plan()
        .to_bytes()
    )
    document = parse_vmd_document(source)
    assert document.read_bone_frames()[1].interpolation == first + tail
    left, right = (
        VmdSampler(document, bone_curve=endpoint).sample(5, output_frame=5).bones[0]
        for endpoint in ("left", "right")
    )
    assert left.position == pytest.approx((4, 3, 2))
    assert left.rotation_xyzw == pytest.approx((0, 0, sqrt(0.5), sqrt(0.5)))
    assert right.position == pytest.approx((1, 5.25, 2))
    u = 1 - 0.5 ** (1 / 3)
    theta = pi / 2 * (3 * (1 - u) ** 2 * u + u**3)
    assert right.rotation_xyzw == pytest.approx((0, 0, sin(theta), cos(theta)))
    assert document.source_bytes == source


def test_sampler_duplicate_tracks_and_selection() -> None:
    """拒绝重复键并允许独立选择无冲突段进行采样。"""
    record = VmdBuilder.morph(b"a", 4, 0.5)
    doc = parse_vmd_document(VmdBuilder.build(record, record))
    with pytest.raises(VmdEditConflictError, match="重复帧"):
        VmdSampler(doc)
    light = VmdSampler(doc, selection=VmdSelection((VmdSection.LIGHT,)))
    assert light.sample(5, output_frame=0).light == VmdLightKey(
        0, (1, 0.5, 0.25), (1, -2, 3)
    )
