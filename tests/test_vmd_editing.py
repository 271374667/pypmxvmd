"""验证 VMD 来源保真、事务冲突及安全发布。"""

from hashlib import sha256
from pathlib import Path

import pytest

from pypmxvmd import (
    MorphKeySelection,
    VmdEditConflictError,
    VmdEncodingError,
    VmdFormatError,
    VmdOutputConflictError,
    VmdReadOptions,
    VmdSection,
    VmdSourceChangedError,
    apply_vmd_edit,
    load_vmd_document,
    parse_vmd_document,
    replace_vmd_morphs,
    save_vmd,
)
from pypmxvmd.common.models.vmd import VmdMorphFrame, VmdMotion
from tests.fixtures.vmd_builder import VmdBuilder


def test_combined_edit_preserves_all_unselected_bytes() -> None:
    """校对名称、变长 Morph 段与非目标段的完整输出字节。"""
    old = VmdBuilder.morph(b"A\0\xfd", 3, 0.75)
    unrelated = VmdBuilder.morph(b"keep\0\xa5", 3, 1.5)
    duplicate = VmdBuilder.morph(b"remove", 6, 0.5)
    end = VmdBuilder.morph(b"remove", 7, 0.5)
    tail = b"\xffunknown-tail"
    data = VmdBuilder.build(old, duplicate, unrelated, duplicate, end) + tail
    doc = parse_vmd_document(data, options=VmdReadOptions(allow_opaque_tail=True))
    input_frame = VmdMorphFrame("髙", 2**32 - 1, 0.5)
    edit = (
        doc.edit()
        .rename_model("髙")
        .set_morph_keys((VmdMorphFrame("A", 3, 0),), mode="update")
        .delete_morph_keys(MorphKeySelection.from_tracks(("remove",), 6, 7))
        .replace_morph_tracks({"髙": (frame for frame in (input_frame,))})
    )
    plan = edit.plan()
    input_frame.weight = 0.25
    edit.delete_morph_keys(MorphKeySelection.from_keys((("remove", 7),)))

    expected = VmdBuilder.build(
        VmdBuilder.morph(b"A\0\xfd", 3, 0),
        unrelated,
        end,
        VmdBuilder.morph(b"\xee\xe0", 2**32 - 1, 0.5),
    )
    expected = expected[:30] + b"\xee\xe0" + bytes(18) + expected[50:] + tail
    assert plan.to_bytes() == plan.to_bytes() == expected
    assert edit.plan().to_bytes() != expected
    assert plan.source_sha256 == sha256(data).hexdigest()
    assert plan.summary.model_name_changed
    assert plan.summary.morph_section_changed
    assert plan.summary.morph_tracks == ("A", "remove", "髙")
    assert (plan.summary.morph_added, plan.summary.morph_updated) == (1, 1)
    assert plan.summary.morph_deleted == 2
    assert plan.summary.output_size == len(expected)
    assert doc.source_bytes == data


def test_whole_morph_replacement_accepts_opaque_source_names_and_missing_tail() -> None:
    """允许无需名称选择的操作完整透传或替换不可解码的旧记录。"""
    data = VmdBuilder.build(VmdBuilder.morph(b"\x82", 4, 0.5))
    trim = sum(
        map(
            len, (VmdBuilder.camera, VmdBuilder.light, VmdBuilder.shadow, VmdBuilder.ik)
        )
    )
    data = data[:-trim]
    options = VmdReadOptions(allow_missing_tail_sections=True)
    doc = parse_vmd_document(data, options=options)
    assert doc.edit().plan().to_bytes() == data
    assert (
        doc.edit().rename_model("").plan().to_bytes()
        == data[:30] + bytes(20) + data[50:]
    )
    with pytest.raises(VmdFormatError, match=r"morph\.name @"):
        doc.edit().replace_morph_tracks({"absent": ()})

    replacement = doc.edit().replace_morph_frames(()).plan()
    assert replacement.to_bytes() == data[:-27] + bytes(4)
    assert replacement.summary.replaced_all_morphs
    assert replacement.summary.morph_deleted == 1
    output_doc = parse_vmd_document(replacement.to_bytes(), options=options)
    assert output_doc.section(VmdSection.MORPH).present
    assert output_doc.read_morph_frames() == ()
    assert not output_doc.section(VmdSection.CAMERA).present


def test_morph_edit_conflicts_and_atomic_batches() -> None:
    """每批先完成校验，失败时保留事务已有的有效操作。"""
    record = VmdBuilder.morph(b"a", 1, 0.25)
    other = VmdBuilder.morph(b"b", 2, 0.5)
    data = VmdBuilder.build(record, record, other)
    doc = parse_vmd_document(data)
    edit = doc.edit()
    with pytest.raises(VmdEditConflictError, match="来源有重复键"):
        edit.set_morph_keys((VmdMorphFrame("a", 1, 0),), mode="upsert")
    with pytest.raises(VmdEditConflictError, match="来源有重复键"):
        edit.delete_morph_keys(MorphKeySelection.from_keys((("a", 1),)))
    with pytest.raises(VmdEditConflictError, match="键已存在"):
        edit.set_morph_keys(
            (VmdMorphFrame("new", 1, 0.25), VmdMorphFrame("b", 2, 0.25)), mode="insert"
        )
    with pytest.raises(VmdEditConflictError, match="输入键重复"):
        edit.replace_morph_frames((VmdMorphFrame("new", 1), VmdMorphFrame("new", 1)))
    with pytest.raises(VmdEncodingError, match="输入记录的名称"):
        edit.replace_morph_tracks({"a": (), "b": (VmdMorphFrame("other"),)})
    with pytest.raises(VmdEditConflictError, match="来源缺少键"):
        edit.delete_morph_keys(MorphKeySelection.from_keys((("b", 2), ("new", 5))))
    assert edit.plan().to_bytes() == data

    edit.delete_morph_keys(MorphKeySelection.from_tracks(("a",), 1, 2))
    edit.set_morph_keys((VmdMorphFrame("new", 1, 0),), mode="insert")
    with pytest.raises(VmdEditConflictError, match="编辑重叠"):
        edit.replace_morph_tracks({"a": ()})
    with pytest.raises(VmdEditConflictError, match="编辑重叠"):
        edit.delete_morph_keys(
            MorphKeySelection.from_tracks(("new",), 0, 2), missing="ignore"
        )
    with pytest.raises(VmdEditConflictError, match="编辑重叠"):
        edit.replace_morph_frames(())
    assert edit.plan().to_bytes() == VmdBuilder.build(
        other, VmdBuilder.morph(b"new", 1, 0)
    )


def test_morph_exact_delete_and_whole_track_replacement_order() -> None:
    """验证精确删除、整轨删除和输入映射顺序。"""
    a1 = VmdBuilder.morph(b"a\0\xfd", 1, 0.5)
    a2 = VmdBuilder.morph(b"a", 2, 0)
    b1 = VmdBuilder.morph(b"b", 1, 0.5)
    data = VmdBuilder.build(a1, b1, a2)
    doc = parse_vmd_document(data)
    edit = doc.edit().delete_morph_keys(MorphKeySelection.from_keys((("a", 2),)))
    edit.replace_morph_tracks(
        {"b": (), "c": (VmdMorphFrame("c", 3, 0.5),), "d": (VmdMorphFrame("d"),)}
    )
    assert edit.plan().to_bytes() == VmdBuilder.build(
        a1, VmdBuilder.morph(b"c", 3, 0.5), VmdBuilder.morph(b"d", 0, 0)
    )
    no_changes = (
        doc.edit()
        .replace_morph_tracks({})
        .delete_morph_keys(MorphKeySelection())
        .delete_morph_keys(MorphKeySelection.from_tracks(("unused",), 0, 0))
        .delete_morph_keys(MorphKeySelection.from_keys((("a", 3),)), missing="ignore")
    )
    assert no_changes.plan().to_bytes() == data


def test_name_decoding_collision_only_blocks_the_ambiguous_track() -> None:
    """不同原始编码的同名轨道选择需明示为歧义。"""
    first = VmdBuilder.morph(b"\xee\xe0", 1, 0)
    second = VmdBuilder.morph(b"\xfb\xfc", 2, 0.5)
    doc = parse_vmd_document(VmdBuilder.build(first, second))
    with pytest.raises(VmdEditConflictError, match="不同来源名称字节"):
        doc.edit().set_morph_keys((VmdMorphFrame("髙", 1, 0.25),), mode="upsert")
    with pytest.raises(VmdEditConflictError, match="不同来源名称字节"):
        doc.edit().replace_morph_tracks({"髙": ()})
    plan = (
        doc.edit().set_morph_keys((VmdMorphFrame("別", 1, 0.25),), mode="upsert").plan()
    )
    assert plan.to_bytes() == VmdBuilder.build(
        first, second, VmdBuilder.morph("別".encode("cp932"), 1, 0.25)
    )


def test_insert_uses_the_existing_track_name_encoding() -> None:
    """沿用来源名称的编码别名，使新旧记录可作为唯一轨道再次选择。"""
    original = VmdBuilder.morph(b"\xfb\xfc\0\xfe", 1, 0.5)
    doc = parse_vmd_document(VmdBuilder.build(original))
    edit = doc.edit().set_morph_keys((VmdMorphFrame("髙", 5, 0.25),), mode="insert")
    output = edit.plan().to_bytes()
    assert output == VmdBuilder.build(original, VmdBuilder.morph(b"\xfb\xfc", 5, 0.25))
    reopened = parse_vmd_document(output)
    assert (
        reopened.edit().replace_morph_tracks({"髙": ()}).plan().to_bytes()
        == VmdBuilder.build()
    )


@pytest.mark.parametrize(
    ("frame", "label"),
    [
        (VmdMorphFrame("あ" * 8), "15 字节"),
        (VmdMorphFrame("🙂"), "cp932"),
        (VmdMorphFrame("a\0b"), "NUL"),
        (VmdMorphFrame("〜"), "编码后会改变"),
        (VmdMorphFrame("a", -1), "uint32"),
        (VmdMorphFrame("a", 2**32), "uint32"),
        (VmdMorphFrame("a", 1, float("nan")), "权重"),
        (VmdMorphFrame("a", 1, float("inf")), "权重"),
        (VmdMorphFrame("a", 1, 1.25), "权重"),
    ],
)
def test_edit_input_validation(frame: VmdMorphFrame, label: str) -> None:
    """拒绝无法安全编码的输入名称、帧号和权重。"""
    with pytest.raises(VmdEncodingError, match=label):
        parse_vmd_document(VmdBuilder.build()).edit().replace_morph_frames((frame,))


def test_plan_enforces_source_limits_on_output() -> None:
    """编辑后增大的结果仍受来源文档选定的大小约束。"""
    data = VmdBuilder.build()
    doc = parse_vmd_document(data, options=VmdReadOptions(max_file_bytes=len(data)))
    edit = doc.edit().set_morph_keys((VmdMorphFrame("new"),), mode="insert")
    with pytest.raises(VmdEncodingError, match="max_file_bytes"):
        edit.plan()


def test_publish_to_new_path_and_legacy_pure_morph_creation(tmp_path: Path) -> None:
    """从现有生成入口创建动作，并走局部编辑便捷入口另存。"""
    source = tmp_path / "source.vmd"
    target = tmp_path / "target.vmd"
    motion = VmdMotion()
    motion.header.model_name = "Model"
    motion.morph_frames = [VmdMorphFrame("a", 2, 0.25)]
    save_vmd(motion, source)
    parsed = load_vmd_document(source)
    assert parsed.read_morph_frames()[0].to_list() == ["a", 2, 0.25]
    result = replace_vmd_morphs(
        source, (VmdMorphFrame("髙", 2, 0),), target, model_name=""
    )
    output = load_vmd_document(target)
    assert source.read_bytes() == parsed.source_bytes
    assert output.model_name == ""
    assert output.read_morph_frames()[0].to_list() == ["髙", 2, 0]
    assert result.output_path == target.resolve()
    assert result.source_sha256 == parsed.source_sha256
    assert result.output_sha256 == output.source_sha256
    assert sorted(tmp_path.iterdir()) == [source, target]


def test_publish_rejects_stale_sources_and_existing_targets(tmp_path: Path) -> None:
    """在路径已占用或绑定的输入已改变时保留所有文件。"""
    source = tmp_path / "source.vmd"
    target = tmp_path / "target.vmd"
    alias = tmp_path / "alias.vmd"
    data = VmdBuilder.build()
    source.write_bytes(data)
    plan = load_vmd_document(source).edit().rename_model("next").plan()
    alias.hardlink_to(source)
    for existing in (source, alias):
        with pytest.raises(VmdOutputConflictError, match="输出路径已存在"):
            apply_vmd_edit(plan, existing)
        assert existing.read_bytes() == data

    replacement = data[:30] + b"M" + data[31:]
    source.write_bytes(replacement)
    with pytest.raises(VmdSourceChangedError, match="内容已改变"):
        apply_vmd_edit(plan, target)
    assert source.read_bytes() == replacement
    assert plan.to_bytes()[30:34] == b"next"
    assert sorted(tmp_path.iterdir()) == [alias, source]


def test_publish_rejects_dangling_symlink(tmp_path: Path) -> None:
    """拒绝占用目标名称的悬空链接。"""
    target = tmp_path / "dangling.vmd"
    try:
        target.symlink_to(tmp_path / "absent.vmd")
    except OSError as exc:
        raise pytest.skip.Exception(f"本机无法创建符号链接：{exc}") from exc
    plan = parse_vmd_document(VmdBuilder.build()).edit().plan()
    with pytest.raises(VmdOutputConflictError, match="输出路径已存在"):
        apply_vmd_edit(plan, target)
    assert target.is_symlink()


def test_publish_loses_race_without_replacing_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """在目标检查后模拟竞争写入，并验证临时文件清理。"""
    target = tmp_path / "target.vmd"
    link = Path.hardlink_to

    def competing_publish(path: Path, source: Path) -> None:
        """在提交同目录临时文件之前抢先创建目标。"""
        path.write_bytes(b"competitor")
        link(path, source)

    monkeypatch.setattr(Path, "hardlink_to", competing_publish)
    plan = parse_vmd_document(VmdBuilder.build()).edit().plan()
    with pytest.raises(VmdOutputConflictError, match="输出路径已存在"):
        apply_vmd_edit(plan, target)
    assert target.read_bytes() == b"competitor"
    assert list(tmp_path.iterdir()) == [target]


def test_publish_cleans_temporary_file_after_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """模拟临时写出失败，确保目录中只有来源文件。"""
    source = tmp_path / "source.vmd"
    target = tmp_path / "target.vmd"
    data = VmdBuilder.build()
    source.write_bytes(data)
    plan = load_vmd_document(source).edit().rename_model("next").plan()

    def fail_sync(_fd: int) -> None:
        """模拟文件系统同步失败。"""
        raise OSError("sync failed")

    monkeypatch.setattr("pypmxvmd.common.vmd.vmd_edit_plan.fsync", fail_sync)
    with pytest.raises(OSError, match="sync failed"):
        apply_vmd_edit(plan, target)
    assert source.read_bytes() == data
    assert list(tmp_path.iterdir()) == [source]
