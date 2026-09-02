"""Cross-project transaction contract for explicit 0047 IK plans."""

import hashlib
from dataclasses import dataclass
from math import pi
from pathlib import Path

import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxHeader,
    PmxModel,
)


@dataclass(frozen=True, slots=True)
class _IkFixtureIndices:
    upper_body: int = 1
    hand_ik: int = 6
    upper_leg: int = 7
    knee: int = 8
    ankle: int = 9
    foot_ik: int = 11
    knee_ik: int = 12
    toe_ik: int = 13


_INDICES = _IkFixtureIndices()
_KNEE_LIMIT_MIN = (-2.836160, 0.0, 0.0)
_KNEE_LIMIT_MAX = (0.0, 0.0, 0.0)
_UPPER_LEG_LIMIT_MIN = (-0.5, -0.25, -0.125)
_UPPER_LEG_LIMIT_MAX = (0.5, 0.25, 0.125)


def _limited_link(
    bone_index: int,
    minimum: tuple[float, float, float],
    maximum: tuple[float, float, float],
) -> PmxBoneIkLink:
    return pypmxvmd.ik_link(
        bone_index,
        limit_min=minimum,
        limit_max=maximum,
    )


def _ik_bone(
    name: str,
    target_index: int,
    links: list[PmxBoneIkLink],
    *,
    loop_count: int,
    angle_limit: float,
    parent_index: int = 0,
) -> PmxBone:
    return PmxBone(
        name_jp=name,
        parent_index=parent_index,
        bone_flags=BoneFlags(ik=True),
        ik_target_index=target_index,
        ik_loop_count=loop_count,
        ik_angle_limit=angle_limit,
        ik_links=links,
    )


def _ik_contract_model() -> PmxModel:
    model = PmxModel()
    model.header = PmxHeader(
        version=2.0,
        name_jp="0047 IK explicit transaction fixture",
        encoding=1,
    )
    model.bones = [
        PmxBone(name_jp="センター", parent_index=-1),
        PmxBone(name_jp="上半身", parent_index=0),
        PmxBone(name_jp="左肩+", parent_index=1),
        PmxBone(name_jp="左腕+", parent_index=2),
        PmxBone(name_jp="左ひじ+", parent_index=3),
        PmxBone(name_jp="左手首+", parent_index=4),
        _ik_bone(
            "左腕ＩＫ",
            5,
            [pypmxvmd.ik_link(4), pypmxvmd.ik_link(3), pypmxvmd.ik_link(2)],
            loop_count=40,
            angle_limit=2.0,
            parent_index=-1,
        ),
        PmxBone(name_jp="左足", parent_index=0),
        PmxBone(name_jp="左ひざ", parent_index=7),
        PmxBone(name_jp="左足首", parent_index=8),
        PmxBone(name_jp="左つま先", parent_index=9),
        _ik_bone(
            "左足ＩＫ-foot",
            9,
            [
                _limited_link(8, _KNEE_LIMIT_MIN, _KNEE_LIMIT_MAX),
                _limited_link(
                    7,
                    _UPPER_LEG_LIMIT_MIN,
                    _UPPER_LEG_LIMIT_MAX,
                ),
            ],
            loop_count=40,
            angle_limit=2.0,
        ),
        _ik_bone(
            "左足ＩＫ-knee",
            9,
            [
                _limited_link(8, _KNEE_LIMIT_MIN, _KNEE_LIMIT_MAX),
                pypmxvmd.ik_link(7),
            ],
            loop_count=40,
            angle_limit=2.0,
        ),
        _ik_bone(
            "左つま先ＩＫ",
            10,
            [
                _limited_link(
                    9,
                    (-0.5, -0.25, -0.125),
                    (0.5, 0.25, 0.125),
                )
            ],
            loop_count=1,
            angle_limit=pi / 6.0,
        ),
    ]
    assert model.validate()
    return model


def _write_source(tmp_path: Path) -> tuple[Path, bytes]:
    source = tmp_path / "0047-ik-source.pmx"
    pypmxvmd.save_pmx(_ik_contract_model(), source)
    source_bytes = source.read_bytes()
    return source, source_bytes


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _apply_explicit_ik_operations(
    transaction: pypmxvmd.PmxEditTransaction,
) -> None:
    transaction.update_bone(_INDICES.hand_ik, parent_index=_INDICES.upper_body)
    transaction.update_bone(
        _INDICES.toe_ik,
        ik_loop_count=5,
        ik_angle_limit=1.0,
        ik_links=[pypmxvmd.ik_link(_INDICES.ankle)],
    )
    transaction.update_bone(
        _INDICES.foot_ik,
        ik_links=[
            _limited_link(_INDICES.knee, _KNEE_LIMIT_MIN, _KNEE_LIMIT_MAX),
            pypmxvmd.ik_link(_INDICES.upper_leg),
        ],
    )
    transaction.update_bone(
        _INDICES.knee_ik,
        ik_links=[
            _limited_link(
                _INDICES.knee,
                _KNEE_LIMIT_MIN,
                (-pi / 36.0, 0.0, 0.0),
            ),
            pypmxvmd.ik_link(_INDICES.upper_leg),
        ],
    )


def test_hand_toe_foot_and_knee_ik_operations_commit_and_strict_reparse(
    tmp_path: Path,
) -> None:
    source, source_bytes = _write_source(tmp_path)
    source_hash = _sha256(source)
    output = tmp_path / "0047-ik-output.pmx"

    with pypmxvmd.edit_pmx(source, output_path=output) as transaction:
        _apply_explicit_ik_operations(transaction)

    assert transaction.result is not None
    reparsed = pypmxvmd.load_pmx(output)
    assert reparsed.bones[_INDICES.hand_ik].parent_index == _INDICES.upper_body

    toe_ik = reparsed.bones[_INDICES.toe_ik]
    assert toe_ik.ik_loop_count == 5
    assert toe_ik.ik_angle_limit == pytest.approx(1.0)
    assert len(toe_ik.ik_links) == 1
    assert not toe_ik.ik_links[0].has_limits

    foot_links = reparsed.bones[_INDICES.foot_ik].ik_links
    assert foot_links[0].has_limits
    assert not foot_links[1].has_limits

    knee_link = reparsed.bones[_INDICES.knee_ik].ik_links[0]
    assert knee_link.limit_min == pytest.approx(_KNEE_LIMIT_MIN)
    assert knee_link.limit_max == pytest.approx((-pi / 36.0, 0.0, 0.0))
    assert source.read_bytes() == source_bytes
    assert _sha256(source) == source_hash


def test_transaction_updates_ik_target_with_existing_index_and_reparses(
    tmp_path: Path,
) -> None:
    source, source_bytes = _write_source(tmp_path)
    output = tmp_path / "0047-ik-target-output.pmx"

    with pypmxvmd.edit_pmx(source, output_path=output) as transaction:
        transaction.update_bone(
            _INDICES.toe_ik,
            ik_target_index=pypmxvmd.ExistingIndex(_INDICES.ankle),
        )

    assert transaction.result is not None
    assert transaction.result.model.bones[_INDICES.toe_ik].ik_target_index == (
        _INDICES.ankle
    )
    assert pypmxvmd.load_pmx(output).bones[_INDICES.toe_ik].ik_target_index == (
        _INDICES.ankle
    )
    assert source.read_bytes() == source_bytes


@pytest.mark.parametrize("invalid_target", [-1, _INDICES.toe_ik])
def test_invalid_ik_target_update_rolls_back_without_touching_target(
    tmp_path: Path, invalid_target: int
) -> None:
    source, source_bytes = _write_source(tmp_path)
    target = tmp_path / "invalid-target-output.pmx"
    target.write_bytes(b"keep-existing-target")

    with pytest.raises(pypmxvmd.PmxTransactionError):
        with pypmxvmd.edit_pmx(source, output_path=target) as transaction:
            transaction.update_bone(
                _INDICES.toe_ik,
                ik_target_index=invalid_target,
            )

    assert transaction.rolled_back
    assert transaction.result is None
    assert source.read_bytes() == source_bytes
    assert target.read_bytes() == b"keep-existing-target"


def test_invalid_ik_operation_rolls_back_all_prior_changes_and_preserves_files(
    tmp_path: Path,
) -> None:
    source, source_bytes = _write_source(tmp_path)
    target = tmp_path / "existing-target.pmx"
    target.write_bytes(b"keep-existing-target")

    with pytest.raises(pypmxvmd.PmxTransactionError, match="unique IK link"):
        with pypmxvmd.edit_pmx(source, output_path=target) as transaction:
            _apply_explicit_ik_operations(transaction)
            transaction.update_bone(
                _INDICES.toe_ik,
                ik_links=[
                    pypmxvmd.ik_link(_INDICES.ankle),
                    pypmxvmd.ik_link(_INDICES.ankle),
                ],
            )

    assert transaction.rolled_back
    assert transaction.result is None
    assert transaction.model.bones[_INDICES.hand_ik].parent_index == -1
    assert source.read_bytes() == source_bytes
    assert target.read_bytes() == b"keep-existing-target"


def test_unsupported_ik_transaction_fields_fail_closed(tmp_path: Path) -> None:
    source, source_bytes = _write_source(tmp_path)
    target = tmp_path / "unsupported-target.pmx"
    target.write_bytes(b"keep-existing-target")

    with pytest.raises(pypmxvmd.PmxTransactionError, match="Unknown Bone fields"):
        with pypmxvmd.edit_pmx(source, output_path=target) as transaction:
            transaction.update_bone(
                _INDICES.toe_ik,
                ik_target_bone=_INDICES.ankle,
            )

    assert transaction.rolled_back
    assert transaction.result is None
    assert source.read_bytes() == source_bytes
    assert target.read_bytes() == b"keep-existing-target"
