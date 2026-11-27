"""验证完整内置表情目录、PMX 目录与姿态组合。"""

from collections import Counter
from pathlib import Path

import pytest

from pypmxvmd import (
    ExpressionError,
    ExpressionPreset,
    MorphPose,
    VmdDocument,
    VmdSection,
    compose_morph_poses,
    expression_profile_from_pmx,
    get_expression_profile,
    list_expression_profiles,
    load_pmx_document,
    morph_pose_keys,
    parse_vmd_document,
    remap_vmd_tracks,
    resolve_expression_pose,
    save_pmx,
    validate_expression_profile,
)
from pypmxvmd.common.models.pmx import (
    PmxFrame,
    PmxFrameItem,
    PmxModel,
    PmxMorph,
    PmxMorphItemGroup,
)
from pypmxvmd.common.models.vmd import VmdMotion
from pypmxvmd.common.pmx.types import MorphPanel, MorphType
from tests.fixtures.vmd_builder import VmdBuilder


def test_tda_profile_can_encode_every_control() -> None:
    """验证可独立取用的目录包含所有面板、材质项和正式原名。"""
    (profile_id,) = list_expression_profiles()
    profile = get_expression_profile(profile_id)
    assert profile_id == "tda_miku_v4x@1.00"
    assert Counter(item.panel for item in profile.entries) == {
        MorphPanel.EYEBROW: 9,
        MorphPanel.EYE: 22,
        MorphPanel.MOUTH: 25,
        MorphPanel.OTHER: 13,
    }
    assert Counter(item.morph_type for item in profile.entries) == {
        MorphType.VERTEX: 63,
        MorphType.MATERIAL: 6,
    }
    assert sorted(
        item.display_locations[0].item_index for item in profile.entries
    ) == list(range(69))
    assert (
        profile.list_morphs(panel=MorphPanel.EYE, tag="blink")[0].name_jp == "まばたき"
    )
    assert profile.pose("ウィンク２") != profile.pose("ｳｨﾝｸ２右")
    assert profile.diagnostics == ()
    frames = tuple(
        key
        for entry in profile.entries
        for key in morph_pose_keys(profile.pose(entry.name_jp), 9)
    )
    doc = parse_vmd_document(VmdBuilder.build())
    data = doc.edit().replace_morph_frames(frames).plan().to_bytes()
    assert [
        frame.morph_name for frame in parse_vmd_document(data).read_morph_frames()
    ] == [entry.name_jp for entry in profile.entries]


def test_composing_and_naming_poses_preserves_zero_weights() -> None:
    """校验叠加策略与命名配方是相互独立的值操作。"""
    profile = get_expression_profile("tda_miku_v4x@1.00")
    base = profile.pose("笑い", strength=0.85)
    overlay = MorphPose({"笑い": 0.25, "にっこり": 0.0})
    with pytest.raises(ExpressionError, match="重复"):
        compose_morph_poses((base, overlay))
    with pytest.raises(ExpressionError, match="范围"):
        compose_morph_poses((base, overlay), on_conflict="add")
    combined = compose_morph_poses((base, overlay), on_conflict="add", overflow="clamp")
    assert combined.weights == {"笑い": 1.0, "にっこり": 0.0}
    assert (
        compose_morph_poses((base, overlay), on_conflict="max").weights["笑い"] == 0.85
    )
    assert (
        compose_morph_poses((base, overlay), on_conflict="replace").weights["笑い"]
        == 0.25
    )
    preset = ExpressionPreset("转身微笑", combined)
    named = profile.with_preset(preset)
    assert named.pose("转身微笑", strength=0.6).weights == {
        "笑い": 0.6,
        "にっこり": 0.0,
    }
    assert named.without_preset("转身微笑") == profile
    with pytest.raises(ExpressionError, match="已存在"):
        named.with_preset(preset)
    with pytest.raises(ExpressionError, match="名称或别名冲突"):
        profile.with_preset(ExpressionPreset("笑い", combined))
    assert [frame.weight for frame in morph_pose_keys(combined, 70, strength=0)] == [
        0.0,
        0.0,
    ]


def test_pmx_directory_is_equivalent_across_source_forms(tmp_path: Path) -> None:
    """保留重复、隐藏条目和不可编码名称，读取不修改目标。"""
    model = PmxModel()
    model.header.name_jp = "モデル"
    model.morphs = [
        PmxMorph("笑い", "smile", MorphPanel.EYE),
        PmxMorph("笑い", "smile", MorphPanel.HIDDEN),
        PmxMorph("あ" * 8, "long"),
        PmxMorph("🙂", "emoji"),
        PmxMorph("混合", morph_type=MorphType.GROUP, items=[PmxMorphItemGroup(0, 0.5)]),
    ]
    model.frames = [PmxFrame("表情", "Exp", items=[PmxFrameItem(True, 0)])]
    path = tmp_path / "model.pmx"
    save_pmx(model, path)
    data = path.read_bytes()
    memory = expression_profile_from_pmx(model)
    from_file = expression_profile_from_pmx(path)
    from_doc = expression_profile_from_pmx(load_pmx_document(path))
    assert memory.entries == from_file.entries == from_doc.entries
    assert memory.fingerprint == from_doc.fingerprint == from_file.fingerprint
    assert path.read_bytes() == data
    assert memory.entries[1].display_locations == ()
    assert memory.entries[4].references[0].morph_index == 0
    assert [item.vmd_encodable for item in memory.entries] == [
        True,
        True,
        False,
        False,
        True,
    ]
    assert [item.code for item in memory.diagnostics] == [
        "encoding",
        "encoding",
        "duplicate",
        "duplicate",
    ]
    assert memory.pose(1).weights == {"笑い": 1.0}
    with pytest.raises(ExpressionError, match="无法唯一选择"):
        memory.pose("smile")
    assert not validate_expression_profile(
        get_expression_profile("tda_miku_v4x@1.00"), model
    ).valid


def test_pmx_directory_rejects_reference_cycles() -> None:
    """拒绝自引用和相互引用的 PMX 表情目录。"""
    model = PmxModel()
    model.morphs = [
        PmxMorph("a", morph_type=MorphType.GROUP, items=[PmxMorphItemGroup(1, 0.5)]),
        PmxMorph("b", morph_type=MorphType.GROUP, items=[PmxMorphItemGroup(0, 0.5)]),
    ]
    with pytest.raises(ExpressionError, match="循环"):
        expression_profile_from_pmx(model)
    assert expression_profile_from_pmx(PmxModel()).entries == ()


def test_pmx_group_control_creation_replacement_and_remap(tmp_path: Path) -> None:
    """创建可见组控制，严格回读依赖重映射并迁移动作。"""
    model = PmxModel()
    model.morphs = [PmxMorph("first"), PmxMorph("second")]
    model.frames = [
        PmxFrame("表情", items=[PmxFrameItem(True, 0), PmxFrameItem(True, 1)])
    ]
    source = tmp_path / "source.pmx"
    save_pmx(model, source)
    original = source.read_bytes()
    with_group = tmp_path / "group.pmx"
    editor = load_pmx_document(source).edit_morphs()
    editor.append_morph(
        PmxMorph(
            "group",
            panel=MorphPanel.OTHER,
            morph_type=MorphType.GROUP,
            items=[PmxMorphItemGroup(0, 0.25)],
        )
    )
    editor.replace_items(2, [PmxMorphItemGroup(0, 0.25), PmxMorphItemGroup(1, 0.75)])
    editor.model.frames[0].items.append(PmxFrameItem(True, 2))
    editor.write_file(with_group)
    profile = expression_profile_from_pmx(with_group)
    entry = profile.exact("group")[0]
    assert [(item.morph_index, item.weight) for item in entry.references] == [
        (0, 0.25),
        (1, 0.75),
    ]
    assert entry.display_locations[0].item_index == 2
    bound = resolve_expression_pose(profile.pose("group", strength=0.8), target=profile)
    motion = VmdMotion()
    motion.morph_frames = list(morph_pose_keys(bound.require_pose(), 10))

    updated_model = tmp_path / "edited.pmx"
    changed = load_pmx_document(with_group).edit_morphs()
    changed.delete_morph(0).set_names(1, name_jp="renamed").write_file(updated_model)
    target = expression_profile_from_pmx(updated_model)
    new_group = target.exact("renamed")[0]
    assert new_group.references[0].morph_index == 0
    assert new_group.references[0].weight == 0.75
    assert new_group.display_locations[0].item_index == 1
    renamed = remap_vmd_tracks(motion, {"group": "renamed"}, section=VmdSection.MORPH)
    plan = VmdDocument.empty().edit().replace_morph_frames(renamed.morph_frames).plan()
    assert (
        parse_vmd_document(plan.to_bytes()).read_morph_frames()[0].morph_name
        == "renamed"
    )
    assert source.read_bytes() == original
