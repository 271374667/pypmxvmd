"""Verify ordered control extension and actual canonical transaction rollback."""

from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path
from typing import cast

import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import (
    PmxBone,
    PmxFrame,
    PmxFrameItem,
    PmxHeader,
    PmxModel,
    PmxMorph,
    PmxMorphItemBone,
    PmxMorphItemGroup,
)
from pypmxvmd.common.pmx import (
    MorphType,
    PmxTransactionError,
    PmxValidationError,
)
from pypmxvmd.common.pmx.transaction import PmxEditTransaction


class TestPmxBoneMorphItems:
    """Use complete PMX 2.0/2.1 inputs and full canonical byte comparisons."""

    @staticmethod
    def model(version: float = 2.0) -> PmxModel:
        model = PmxModel()
        model.header = PmxHeader(version=version)
        model.bones = [PmxBone(name_jp="original"), PmxBone(name_jp="exclusive")]
        model.morphs = [
            PmxMorph(
                name_jp="controller",
                morph_type=MorphType.BONE,
                items=[PmxMorphItemBone(0, [0.0, 0.25, 0.0])],
            ),
            PmxMorph(
                name_jp="group",
                morph_type=MorphType.GROUP,
                items=[PmxMorphItemGroup(0, 0.5)],
            ),
        ]
        model.frames = [PmxFrame(items=[PmxFrameItem(is_morph=True, index=0)])]
        return model

    @pytest.mark.parametrize("version", [2.0, 2.1])
    def test_order_copies_source_isolation_and_strict_result(
        self, tmp_path: Path, version: float
    ) -> None:
        source = self.model(version)
        path = tmp_path / "source.pmx"
        pypmxvmd.save_pmx(source, path)
        original_bytes = path.read_bytes()
        items = [
            PmxMorphItemBone(1, [0.0, 0.5, 0.0], [0.0, 0.0, 0.6, 0.8]),
            PmxMorphItemBone(1),
        ]
        expected = deepcopy(pypmxvmd.load_pmx(path))
        expected.morphs[0].items.extend(deepcopy(items))
        expected_path = tmp_path / "expected.pmx"
        pypmxvmd.save_pmx(expected, expected_path)
        with pypmxvmd.edit_pmx(path) as transaction:
            assert transaction.append_bone_morph_items(0, items) is transaction
            items[0].translation[1] = 999.0
        assert transaction.result is not None
        assert transaction.result.output_path is None
        actual_path = tmp_path / "actual.pmx"
        pypmxvmd.save_pmx(transaction.result.model, actual_path)
        assert actual_path.read_bytes() == expected_path.read_bytes()
        assert path.read_bytes() == original_bytes
        assert len(source.morphs[0].items) == 1
        assert len(transaction.result.model.morphs[0].items) == 3

    @pytest.mark.parametrize(
        "kind",
        [
            "index",
            "bool",
            "wrong_morph",
            "empty",
            "wrong_item",
            "bone",
            "translation",
            "quaternion",
            "nonfinite",
        ],
    )
    def test_invalid_calls_leave_all_model_bytes_unchanged(
        self, tmp_path: Path, kind: str
    ) -> None:
        source = self.model()
        path = tmp_path / "before.pmx"
        pypmxvmd.save_pmx(source, path)
        with pypmxvmd.edit_pmx(source) as transaction:
            item = PmxMorphItemBone(1)
            index = 0
            items: list[PmxMorphItemBone | PmxMorphItemGroup] = [
                PmxMorphItemBone(1),
                item,
            ]
            match kind:
                case "index":
                    index = 9
                case "bool":
                    index = True
                case "wrong_morph":
                    index = 1
                case "empty":
                    items = []
                case "wrong_item":
                    items = [PmxMorphItemGroup(0)]
                case "bone":
                    item.bone_index = 9
                case "translation":
                    item.translation = [1.0, 2.0]
                case "quaternion":
                    item.rotation = [0.0, 0.0, 1.0]
                case "nonfinite":
                    item.rotation = [0.0, 0.0, 0.0, float("nan")]
            with pytest.raises((PmxTransactionError, PmxValidationError)):
                transaction.append_bone_morph_items(
                    index, cast(Sequence[PmxMorphItemBone], items)
                )
            after = tmp_path / "after.pmx"
            pypmxvmd.save_pmx(transaction.model, after)
            assert after.read_bytes() == path.read_bytes()

    def test_full_nested_batch_rollback_after_all_items_added(
        self, tmp_path: Path
    ) -> None:
        source = self.model()
        path = tmp_path / "source.pmx"
        pypmxvmd.save_pmx(source, path)
        with pypmxvmd.edit_pmx(source) as transaction:
            with pytest.raises(RuntimeError, match="after full append"):
                self.fail_after_all_items(transaction)
            after = tmp_path / "after.pmx"
            pypmxvmd.save_pmx(transaction.model, after)
            assert after.read_bytes() == path.read_bytes()

    @staticmethod
    def fail_after_all_items(transaction: PmxEditTransaction) -> None:
        with transaction.atomic_batch():
            transaction.add_bone(name_jp="new")
            transaction.append_bone_morph_items(0, [PmxMorphItemBone(2)])
            assert len(transaction.model.morphs[0].items) == 2
            raise RuntimeError("after full append")

    def test_closed_transaction_rejects_append(self) -> None:
        transaction = pypmxvmd.edit_pmx(self.model())
        transaction.rollback()
        with pytest.raises(PmxTransactionError, match="closed"):
            transaction.append_bone_morph_items(0, [PmxMorphItemBone(1)])
