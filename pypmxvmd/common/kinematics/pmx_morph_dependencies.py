"""查询 Morph 引用路径和骨骼影响。"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from math import isfinite

from ..pmx.types import MorphType
from .pmx_skeleton import PmxKinematicsError, PmxMorphSnapshot, PmxSkeleton


@dataclass(frozen=True, slots=True)
class PmxMorphPath:
    """保存源索引路径及其系数。"""

    indices: tuple[int, ...]
    weight: float | None
    issue: str | None = None
    item_indices: tuple[int, ...] = ()


@dataclass(frozen=True, slots=True)
class PmxMorphDependencyReport:
    """保存各条展开路径和共用的下游 Morph 或骨骼。"""

    paths: tuple[PmxMorphPath, ...]
    overlaps: tuple[int, ...]
    affected_bones: tuple[int, ...]


class PmxMorphDependencies:
    """按 PMX 源索引遍历 Group 和 Flip 引用。"""

    def __init__(self, skeleton: PmxSkeleton) -> None:
        self._skeleton = skeleton

    def query(self, morph_indices: Iterable[int]) -> PmxMorphDependencyReport:
        """查询形变路径和重叠。Flip 之后的有效权重未知。"""
        roots = tuple(dict.fromkeys(morph_indices))
        paths = tuple(path for root in roots for path in self.paths(root))
        sources: dict[int, set[int]] = {}
        affected: set[int] = set()
        for path in paths:
            index = path.indices[-1]
            if path.weight != 0:
                sources.setdefault(index, set()).add(path.indices[0])
                affected.update(self.bone_targets(self._skeleton.morphs[index]))
        return PmxMorphDependencyReport(
            paths,
            tuple(sorted(index for index, roots in sources.items() if len(roots) > 1)),
            tuple(sorted(affected)),
        )

    def paths(self, index: int) -> Iterable[PmxMorphPath]:
        """按原条目顺序返回引用路径并标出循环和未支持语义。"""
        morphs = self._skeleton.morphs
        if type(index) is not int or not 0 <= index < len(morphs):
            raise PmxKinematicsError(f"Morph 索引无效: {index!r}")
        pending = [PmxMorphPath((index,), 1.0)]
        while pending:
            path = pending.pop()
            morph = morphs[path.indices[-1]]
            if path.indices[-1] in path.indices[:-1]:
                yield PmxMorphPath(path.indices, None, "morph_cycle", path.item_indices)
                continue
            if morph.morph_type is MorphType.IMPULSE:
                yield PmxMorphPath(
                    path.indices, path.weight, "impulse_morph", path.item_indices
                )
                continue
            yield path
            if morph.morph_type not in (MorphType.GROUP, MorphType.FLIP):
                continue
            for item_index in reversed(range(len(morph.items))):
                item = morph.items[item_index]
                issue = path.issue
                weight = path.weight
                if morph.morph_type is MorphType.FLIP and weight != 0:
                    issue = "flip_morph"
                    weight = None
                if weight is not None:
                    weight *= item.weight
                    if not isfinite(weight):
                        raise PmxKinematicsError(f"Morph 路径权重溢出: {path.indices}")
                pending.append(
                    PmxMorphPath(
                        (*path.indices, item.target_index),
                        weight,
                        issue,
                        (*path.item_indices, item_index),
                    )
                )

    @staticmethod
    def bone_targets(morph: PmxMorphSnapshot) -> tuple[int, ...]:
        """返回 Bone 或 Impulse 条目直接涉及的骨骼索引。"""
        if morph.morph_type not in (MorphType.BONE, MorphType.IMPULSE):
            return ()
        return tuple(
            item.target_index for item in morph.items if item.target_index >= 0
        )
