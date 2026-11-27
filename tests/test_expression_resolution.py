"""验证显式绑定、降级策略、配置持久化与 VMD 写出。"""

from pathlib import Path

import pytest

from pypmxvmd import (
    ExpressionError,
    ExpressionFallbackPolicy,
    ExpressionMapping,
    ExpressionMappingEntry,
    ExpressionPreset,
    ExpressionProfile,
    ExpressionTarget,
    MorphPose,
    expression_profile_from_pmx,
    get_expression_profile,
    load_expression_profile,
    morph_pose_keys,
    parse_vmd_document,
    remap_expression_tracks,
    resolve_expression_pose,
    save_expression_profile,
)
from pypmxvmd.common.models.pmx import PmxModel, PmxMorph, PmxMorphItemGroup
from pypmxvmd.common.models.vmd import VmdMorphFrame
from pypmxvmd.common.pmx.types import MorphType
from tests.fixtures.vmd_builder import VmdBuilder


@pytest.fixture
def source_profile() -> ExpressionProfile:
    """构造原表情目录，其中材质控制可由调用方省略。"""
    model = PmxModel()
    model.morphs = [
        PmxMorph("eye"),
        PmxMorph("smile"),
        PmxMorph("blush", morph_type=MorphType.MATERIAL),
        PmxMorph("release"),
    ]
    return expression_profile_from_pmx(model, profile_id="source").with_alias(
        "release-role", "release"
    )


@pytest.fixture
def target_profile() -> ExpressionProfile:
    """构造缺少材质控制但提供多项嘴部控制的目标目录。"""
    model = PmxModel()
    model.morphs = [
        PmxMorph("eye"),
        PmxMorph("up"),
        PmxMorph("open"),
        PmxMorph("rest"),
        PmxMorph("group", morph_type=MorphType.GROUP, items=[PmxMorphItemGroup(0, 1)]),
    ]
    return expression_profile_from_pmx(model, profile_id="target").with_alias(
        "release-role", "rest"
    )


def test_explicit_approximation_and_optional_omission(
    source_profile: ExpressionProfile, target_profile: ExpressionProfile
) -> None:
    """报告直接匹配、已核验别名、一对多近似和明确省略。"""
    mapping = ExpressionMapping.bind(
        source_profile,
        target_profile,
        (
            ExpressionMappingEntry(
                "smile",
                (ExpressionTarget("up", 0.5), ExpressionTarget("open", 0.25)),
                "目标校准",
                approximate=True,
            ),
        ),
    )
    preset = ExpressionPreset(
        "转身微笑",
        MorphPose({"eye": 0.6, "smile": 0.8, "blush": 0.5, "release": 0.0}),
        frozenset({"blush"}),
    )
    strict = resolve_expression_pose(
        preset, target=target_profile, source=source_profile, mapping=mapping
    )
    assert not strict.publishable
    assert [item.rule for item in strict.entries] == [
        "exact",
        "unresolved",
        "unresolved",
        "alias",
    ]
    with pytest.raises(ExpressionError, match="无法发布"):
        strict.require_pose()
    result = resolve_expression_pose(
        preset,
        target=target_profile,
        source=source_profile,
        mapping=mapping,
        policy=ExpressionFallbackPolicy(
            allow_approximate=True, allow_optional_omission=True
        ),
    )
    assert [item.rule for item in result.entries] == [
        "exact",
        "approximate",
        "omitted",
        "alias",
    ]
    assert result.require_pose(target_profile).weights == {
        "eye": 0.6,
        "up": 0.4,
        "open": 0.2,
        "rest": 0,
    }
    assert result.entries[1].evidence == "目标校准"
    with pytest.raises(ExpressionError, match="已变化"):
        result.require_pose(target_profile.with_alias("other", "rest"))
    with pytest.raises(ExpressionError, match="快照不匹配"):
        resolve_expression_pose(
            preset,
            target=target_profile.with_alias("other", "rest"),
            source=source_profile,
            mapping=mapping,
        )

    original = VmdBuilder.morph(b"legacy\0\xfd", 12, 0.25)
    doc = parse_vmd_document(VmdBuilder.build(original))
    frames = morph_pose_keys(result.require_pose(), 60)
    output = doc.edit().set_morph_keys(frames, mode="upsert").plan().to_bytes()
    assert output == VmdBuilder.build(
        original,
        *(
            VmdBuilder.morph(frame.morph_name.encode(), 60, frame.weight)
            for frame in frames
        ),
    )


def test_binding_conflicts_and_group_references(
    source_profile: ExpressionProfile,
    target_profile: ExpressionProfile,
) -> None:
    """验证人工映射优先及多个来源、组引用的冲突行为。"""
    mapping = ExpressionMapping.bind(
        source_profile,
        target_profile,
        (
            ExpressionMappingEntry("eye", (ExpressionTarget("up"),), "人工确认"),
            ExpressionMappingEntry("smile", (ExpressionTarget("up"),), "人工确认"),
        ),
    )
    pose = MorphPose({"eye": 0.2, "smile": 0.5})
    strict = resolve_expression_pose(
        pose, target=target_profile, source=source_profile, mapping=mapping
    )
    assert strict.entries[0].rule == "explicit"
    assert strict.conflicts[0].code == "shared_target"
    assert not strict.publishable
    merged = resolve_expression_pose(
        pose,
        target=target_profile,
        source=source_profile,
        mapping=mapping,
        policy=ExpressionFallbackPolicy(on_conflict="add"),
    )
    assert merged.require_pose().weights == {"up": 0.7}
    assert resolve_expression_pose(
        MorphPose({"group": 0.5}), target=target_profile
    ).publishable
    overlap = resolve_expression_pose(
        MorphPose({"group": 0.5, "eye": 0.3}), target=target_profile
    )
    assert not overlap.publishable
    assert overlap.conflicts[0].code == "reference_overlap"
    assert not resolve_expression_pose(
        MorphPose({"missing": 1}), target=target_profile
    ).publishable


def test_remap_tracks_preserves_times_and_release_keys(
    source_profile: ExpressionProfile,
    target_profile: ExpressionProfile,
) -> None:
    """核对一对多迁移、显式零值和汇轨拒绝。"""
    entries = (
        ExpressionMappingEntry(
            "smile", (ExpressionTarget("up"), ExpressionTarget("open", 0.5)), "人工确认"
        ),
        ExpressionMappingEntry("eye", (ExpressionTarget("up"),), "人工确认"),
    )
    mapping = ExpressionMapping.bind(source_profile, target_profile, entries)
    initial = [VmdMorphFrame("smile", 8, 0.75), VmdMorphFrame("smile", 13, 0.0)]
    output = remap_expression_tracks(
        initial, target=target_profile, source=source_profile, mapping=mapping
    )
    assert [frame.to_list() for frame in output] == [
        ["up", 8, 0.75],
        ["open", 8, 0.375],
        ["up", 13, 0.0],
        ["open", 13, 0.0],
    ]
    assert initial[-1].to_list() == ["smile", 13, 0.0]
    with pytest.raises(ExpressionError, match="重采样"):
        remap_expression_tracks(
            (*initial, VmdMorphFrame("eye", 5, 1)),
            target=target_profile,
            source=source_profile,
            mapping=mapping,
        )


def test_profile_presets_persist_with_identity_and_validation(tmp_path: Path) -> None:
    """检查 JSON 往返、不可变配置和非法权重拒绝。"""
    base = get_expression_profile("tda_miku_v4x@1.00")
    preset = ExpressionPreset(
        "转身微笑", MorphPose({"笑い": 0.5, "照れ": 0.25}), frozenset({"照れ"})
    )
    profile = base.with_alias("Bashful", "照れ").with_preset(preset)
    path = tmp_path / "profile.json"
    save_expression_profile(profile, path)
    assert load_expression_profile(path) == profile
    data = path.read_bytes()
    with pytest.raises(FileExistsError):
        save_expression_profile(base, path)
    assert path.read_bytes() == data
    invalid = tmp_path / "invalid.json"
    invalid.write_bytes(data.replace(b"0.25", b"1.5"))
    with pytest.raises(ExpressionError, match="范围"):
        load_expression_profile(invalid)
