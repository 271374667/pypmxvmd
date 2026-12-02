"""编译 PMX 骨骼静态字段并提供稳定索引依赖查询。"""

from __future__ import annotations

from collections import OrderedDict, deque
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass, field
from hashlib import sha256
from heapq import heappop, heappush
from json import dumps
from math import hypot, isfinite
from types import MappingProxyType
from typing import Self

from ..models.pmx import (
    PmxBone,
    PmxBoneIkLink,
    PmxModel,
    PmxMorph,
    PmxMorphItemBone,
    PmxMorphItemFlip,
    PmxMorphItemGroup,
    PmxMorphItemImpulse,
)
from ..pmx.types import MorphType, RigidBodyPhysMode
from ..vmd.vmd_frame_codec import Quaternion
from ..vmd.vmd_rotation import VmdRotation
from .pmx_kinematics_math import PmxKinematicsMath as Math

Vec3 = tuple[float, float, float]


class PmxKinematicsError(ValueError):
    """报告骨架编译、姿态输入或求值依赖的错误。"""


@dataclass(frozen=True, slots=True)
class PmxIkLinkSnapshot:
    """保存 IK 链接的 PMX 源索引和可选角度范围。"""

    bone_index: int
    limit_min: Vec3 | None = None
    limit_max: Vec3 | None = None


@dataclass(frozen=True, slots=True)
class PmxBoneSnapshot:
    """保存一次骨架编译所需的不可变骨骼字段。"""

    index: int
    name_jp: str
    name_en: str
    position: Vec3
    rest_offset: Vec3
    parent_index: int
    deform_layer: int
    deform_after_physics: bool
    rotateable: bool
    translateable: bool
    inherit_local: bool
    inherit_rot: bool
    inherit_trans: bool
    inherit_parent_index: int | None
    inherit_ratio: float | None
    fixed_axis: Vec3 | None
    local_axis_x: Vec3 | None
    local_axis_z: Vec3 | None
    external_parent_index: int | None
    ik_target_index: int | None
    ik_loop_count: int | None
    ik_angle_limit: float | None
    ik_links: tuple[PmxIkLinkSnapshot, ...]
    tail: int | Vec3

    def local_basis(self) -> tuple[Vec3, Vec3, Vec3] | None:
        """返回 PMX 声明的正交本地 X、Y、Z 基底。

        Note:
            此基底用于调用方转换本地轴坐标。原生 VMD 动画增量无需此转换。

        Raises:
            PmxKinematicsError: 声明的轴为零或平行。
        """
        if self.local_axis_x is None or self.local_axis_z is None:
            return None
        x_len = hypot(*self.local_axis_x)
        z_len = hypot(*self.local_axis_z)
        if min(x_len, z_len) <= 1e-12:
            raise PmxKinematicsError(f"bones[{self.index}] 的本地轴长度为零")
        x = Math.scale(self.local_axis_x, 1 / x_len)
        y = Math.cross(Math.scale(self.local_axis_z, 1 / z_len), x)
        length = hypot(*y)
        if length <= 1e-12:
            raise PmxKinematicsError(f"bones[{self.index}] 的本地 X 与 Z 轴平行")
        y = Math.scale(y, 1 / length)
        return x, y, Math.cross(x, y)


@dataclass(frozen=True, slots=True)
class PmxMorphItemSnapshot:
    """保存 Group、Flip 或 Bone Morph 条目的索引和值。"""

    kind: MorphType
    target_index: int
    weight: float
    translation: Vec3 | None = None
    rotation: Quaternion | None = None


@dataclass(frozen=True, slots=True)
class PmxMorphSnapshot:
    """保存一次骨架编译中与姿态或依赖查询相关的 Morph 字段。"""

    index: int
    name_jp: str
    name_en: str
    morph_type: MorphType
    items: tuple[PmxMorphItemSnapshot, ...]


@dataclass(frozen=True, slots=True)
class PmxDependencyReport:
    """描述求值闭包和从输入骨骼可影响到的骨骼。"""

    requested: tuple[int, ...]
    required: tuple[int, ...]
    affected: tuple[int, ...]
    prerequisite_paths: Mapping[int, tuple[int, ...]]
    affected_paths: Mapping[int, tuple[int, ...]]
    ik_controllers: tuple[int, ...] = ()
    morph_indices: tuple[int, ...] = ()


_DEPENDENCIES_CACHE_MAXSIZE = 128


@dataclass(slots=True)
class _DependencyCacheEntry:
    """缓存单组请求索引对应的依赖报告、拓扑顺序与局部下游顺序。"""

    report: PmxDependencyReport
    order: tuple[int, ...]
    order_set: frozenset[int]
    dirty_orders: dict[int, tuple[int, ...]]
    ik_affected_orders: dict[int, tuple[int, ...]]
    ik_deferred_orders: dict[int, tuple[int, ...]]


@dataclass(frozen=True, slots=True)
class PmxSkeleton:
    """提供 PMX 骨骼不可变快照、拓扑顺序和索引依赖查询。"""

    bones: tuple[PmxBoneSnapshot, ...]
    fingerprint: str
    topological_order: tuple[int, ...]
    _prerequisites: tuple[tuple[int, ...], ...] = field(repr=False)
    _dependents: tuple[tuple[int, ...], ...] = field(repr=False)
    _name_indices: Mapping[str, tuple[int, ...]] = field(repr=False)
    morphs: tuple[PmxMorphSnapshot, ...] = ()
    _morph_name_indices: Mapping[str, tuple[int, ...]] = field(
        default_factory=dict, repr=False
    )
    ik_order: tuple[int, ...] = ()
    physics_bones: frozenset[int] = frozenset()
    _ik_affected: Mapping[int, tuple[int, ...]] = field(
        default_factory=dict, repr=False
    )
    _ik_by_bone: tuple[tuple[int, ...], ...] = field(default=(), repr=False)
    _morph_by_bone: tuple[tuple[int, ...], ...] = field(default=(), repr=False)
    _all_bone_indices: tuple[int, ...] = field(init=False, repr=False, compare=False)
    _prerequisites_with_ik: tuple[tuple[int, ...], ...] = field(
        init=False, repr=False, compare=False
    )
    _invalid_fixed_axis: frozenset[int] = field(init=False, repr=False, compare=False)
    _unit_fixed_axis: Mapping[int, Vec3] = field(init=False, repr=False, compare=False)
    _ik_static_supported: Mapping[int, bool] = field(
        init=False, repr=False, compare=False
    )
    _ik_link_indices: Mapping[int, tuple[int, ...]] = field(
        init=False, repr=False, compare=False
    )
    _ik_minimal_orders: Mapping[int, Mapping[int, tuple[int, ...]]] = field(
        init=False, repr=False, compare=False
    )
    _ik_minimal_union: Mapping[int, tuple[int, ...]] = field(
        init=False, repr=False, compare=False
    )
    _ik_affected_order: Mapping[int, tuple[int, ...]] = field(
        init=False, repr=False, compare=False
    )
    _ik_deferred_order: Mapping[int, tuple[int, ...]] = field(
        init=False, repr=False, compare=False
    )
    _descendants_cache: dict[int, Mapping[int, tuple[int, ...]]] = field(
        init=False, repr=False, compare=False
    )
    _full_dep_entry: list[_DependencyCacheEntry] = field(
        init=False, repr=False, compare=False
    )
    _dep_cache: OrderedDict[tuple[int, ...], _DependencyCacheEntry] = field(
        init=False, repr=False, compare=False
    )
    _native_ik_plan: list[object] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        """预计算静态依赖边、固定轴单位向量、IK 静态支持条件与缓存容器。"""
        bone_count = len(self.bones)
        object.__setattr__(self, "_all_bone_indices", tuple(range(bone_count)))
        combined: list[tuple[int, ...]] = []
        invalid_fixed: set[int] = set()
        unit_fixed: dict[int, Vec3] = {}
        for index, bone in enumerate(self.bones):
            parents = self._prerequisites[index]
            ik_by = self._ik_by_bone[index] if index < len(self._ik_by_bone) else ()
            ik_inputs = (
                ()
                if bone.ik_target_index is None
                else (
                    bone.ik_target_index,
                    *(link.bone_index for link in bone.ik_links),
                )
            )
            combined.append((*parents, *ik_by, *ik_inputs))
            if bone.fixed_axis is not None:
                if hypot(*bone.fixed_axis) <= 1e-12:
                    invalid_fixed.add(index)
                else:
                    unit_fixed[index] = Math.unit_vector(bone.fixed_axis)
        object.__setattr__(self, "_prerequisites_with_ik", tuple(combined))
        object.__setattr__(self, "_invalid_fixed_axis", frozenset(invalid_fixed))
        object.__setattr__(self, "_unit_fixed_axis", MappingProxyType(unit_fixed))

        ik_static: dict[int, bool] = {}
        ik_links_map: dict[int, tuple[int, ...]] = {}
        ik_minimal_orders: dict[int, Mapping[int, tuple[int, ...]]] = {}
        ik_minimal_union: dict[int, tuple[int, ...]] = {}
        ik_affected_order: dict[int, tuple[int, ...]] = {}
        ik_deferred_order: dict[int, tuple[int, ...]] = {}
        topo = self.topological_order
        for controller in self.ik_order:
            chain = self.bones[controller]
            target = chain.ik_target_index
            if target is None:
                continue
            link_indices = tuple(link.bone_index for link in chain.ik_links)
            ik_links_map[controller] = link_indices
            affected = self._ik_affected.get(controller, ())
            affected_set = set(affected)
            ancestors: set[int] = set()
            parent = self.bones[target].parent_index
            while parent >= 0:
                ancestors.add(parent)
                parent = self.bones[parent].parent_index
            ik_static[controller] = (
                bool(chain.ik_links)
                and controller not in affected_set
                and all(
                    link.bone_index in ancestors
                    and self.bones[link.bone_index].external_parent_index is None
                    and (
                        link.limit_min is None
                        or self.bones[link.bone_index].fixed_axis is None
                    )
                    for link in chain.ik_links
                )
            )
            # 预计算 IK 迭代期最小更新子图与链尾旁支刷新表。
            read_nodes = (target, *link_indices)
            prereqs_of_reads = set(self._walk_edges(read_nodes, self._prerequisites))
            per_link: dict[int, tuple[int, ...]] = {}
            minimal_union: set[int] = set()
            for link_index in link_indices:
                if link_index in per_link:
                    continue
                desc = self._walk_edges((link_index,), self._dependents)
                minimal_set = set(desc) & prereqs_of_reads
                minimal_union.update(minimal_set)
                per_link[link_index] = tuple(i for i in topo if i in minimal_set)
            ik_minimal_orders[controller] = MappingProxyType(per_link)
            ik_minimal_union[controller] = tuple(i for i in topo if i in minimal_union)
            aff_order = tuple(i for i in topo if i in affected_set)
            ik_affected_order[controller] = aff_order
            ik_deferred_order[controller] = tuple(
                i for i in aff_order if i not in minimal_union
            )
        object.__setattr__(self, "_ik_static_supported", MappingProxyType(ik_static))
        object.__setattr__(self, "_ik_link_indices", MappingProxyType(ik_links_map))
        object.__setattr__(
            self, "_ik_minimal_orders", MappingProxyType(ik_minimal_orders)
        )
        object.__setattr__(
            self, "_ik_minimal_union", MappingProxyType(ik_minimal_union)
        )
        object.__setattr__(
            self, "_ik_affected_order", MappingProxyType(ik_affected_order)
        )
        object.__setattr__(
            self, "_ik_deferred_order", MappingProxyType(ik_deferred_order)
        )
        object.__setattr__(self, "_descendants_cache", {})
        object.__setattr__(self, "_full_dep_entry", [])
        object.__setattr__(self, "_dep_cache", OrderedDict())
        object.__setattr__(self, "_native_ik_plan", [])

    @classmethod
    def compile(cls, model: PmxModel) -> Self:
        """从 PMX 模型复制并验证骨架求值所需字段。

        Args:
            model: 已完整解析或由调用者构造的 PMX 模型。

        Returns:
            包含原始骨骼索引的不可变骨架快照。

        Raises:
            PmxKinematicsError: 解析不完整、字段无效或依赖存在循环。
        """
        if model.parse_report is not None and not model.parse_report.is_complete:
            raise PmxKinematicsError("不完整 PMX 模型不能编译为姿态骨架")
        source_bones = model.bones
        if any(not isinstance(bone, PmxBone) for bone in source_bones):
            raise PmxKinematicsError("PMX bones 包含非 PmxBone 条目")
        count = len(source_bones)
        snapshots: list[PmxBoneSnapshot] = []
        prerequisites: list[set[int]] = [set() for _ in source_bones]
        dependents: list[set[int]] = [set() for _ in source_bones]
        name_indices: dict[str, list[int]] = {}
        morph_name_indices: dict[str, list[int]] = {}

        for index, bone in enumerate(source_bones):
            if not isinstance(bone, PmxBone):
                raise PmxKinematicsError(f"bones[{index}] 不是 PmxBone")
            position = cls._vector(bone.position, f"bones[{index}].position")
            parent = cls._index(
                bone.parent_index,
                count,
                f"bones[{index}].parent_index",
                allow_root=True,
            )
            if parent == index:
                raise PmxKinematicsError(f"bones[{index}].parent_index 不能指向自身")
            if type(bone.deform_layer) is not int or bone.deform_layer < 0:
                raise PmxKinematicsError(f"bones[{index}].deform_layer 无效")
            flags = bone.bone_flags
            tail = (
                cls._index(bone.tail, count, f"bones[{index}].tail", allow_root=True)
                if flags.tail_usebonelink
                else cls._vector(bone.tail, f"bones[{index}].tail")
            )

            inherit_parent: int | None = None
            inherit_ratio: float | None = None
            if flags.inherit_rot or flags.inherit_trans:
                inherit_parent = cls._index(
                    bone.inherit_parent_index,
                    count,
                    f"bones[{index}].inherit_parent_index",
                )
                if inherit_parent == index:
                    raise PmxKinematicsError(
                        f"bones[{index}].inherit_parent_index 不能指向自身"
                    )
                ratio = bone.inherit_ratio
                if (
                    ratio is None
                    or type(ratio) not in (int, float)
                    or not isfinite(ratio)
                ):
                    raise PmxKinematicsError(f"bones[{index}].inherit_ratio 无效")
                inherit_ratio = float(ratio)

            fixed_axis = (
                cls._vector(bone.fixed_axis, f"bones[{index}].fixed_axis")
                if flags.has_fixedaxis
                else None
            )
            local_axis_x = (
                cls._vector(bone.local_axis_x, f"bones[{index}].local_axis_x")
                if flags.has_localaxis
                else None
            )
            local_axis_z = (
                cls._vector(bone.local_axis_z, f"bones[{index}].local_axis_z")
                if flags.has_localaxis
                else None
            )
            external_parent = (
                bone.external_parent_index if flags.has_external_parent else None
            )
            if flags.has_external_parent and type(external_parent) is not int:
                raise PmxKinematicsError(f"bones[{index}].external_parent_index 无效")
            ik_target: int | None = None
            ik_loop_count: int | None = None
            ik_angle_limit: float | None = None
            links: list[PmxIkLinkSnapshot] = []
            if flags.ik:
                ik_target = cls._index(
                    bone.ik_target_index, count, f"bones[{index}].ik_target_index"
                )
                if type(bone.ik_loop_count) is not int or bone.ik_loop_count < 0:
                    raise PmxKinematicsError(f"bones[{index}].ik_loop_count 无效")
                angle_limit = bone.ik_angle_limit
                if (
                    angle_limit is None
                    or type(angle_limit) not in (int, float)
                    or not isfinite(angle_limit)
                    or angle_limit < 0
                ):
                    raise PmxKinematicsError(f"bones[{index}].ik_angle_limit 无效")
                ik_loop_count = bone.ik_loop_count
                ik_angle_limit = float(angle_limit)
                link_indices: set[int] = set()
                for link_index, link in enumerate(bone.ik_links):
                    if not isinstance(link, PmxBoneIkLink):
                        raise PmxKinematicsError(
                            f"bones[{index}].ik_links[{link_index}] 不是 PmxBoneIkLink"
                        )
                    target = cls._index(
                        link.bone_index,
                        count,
                        f"bones[{index}].ik_links[{link_index}].bone_index",
                    )
                    if target in link_indices:
                        raise PmxKinematicsError(
                            f"bones[{index}].ik_links 含重复骨骼索引 {target}"
                        )
                    link_indices.add(target)
                    minimum = maximum = None
                    if link.has_limits:
                        minimum = cls._vector(
                            link.limit_min,
                            f"bones[{index}].ik_links[{link_index}].limit_min",
                        )
                        maximum = cls._vector(
                            link.limit_max,
                            f"bones[{index}].ik_links[{link_index}].limit_max",
                        )
                        if any(
                            low > high
                            for low, high in zip(minimum, maximum, strict=True)
                        ):
                            raise PmxKinematicsError(
                                f"bones[{index}].ik_links[{link_index}] 限位上下界倒置"
                            )
                    links.append(PmxIkLinkSnapshot(target, minimum, maximum))

            parent_position = (
                (0.0, 0.0, 0.0)
                if parent == -1
                else cls._vector(
                    source_bones[parent].position, f"bones[{parent}].position"
                )
            )
            offset: Vec3 = (
                position[0] - parent_position[0],
                position[1] - parent_position[1],
                position[2] - parent_position[2],
            )
            snapshots.append(
                PmxBoneSnapshot(
                    index=index,
                    name_jp=bone.name_jp,
                    name_en=bone.name_en,
                    position=position,
                    rest_offset=offset,
                    parent_index=parent,
                    deform_layer=bone.deform_layer,
                    deform_after_physics=flags.deform_after_phys,
                    rotateable=flags.rotateable,
                    translateable=flags.translateable,
                    inherit_local=flags.inherit_local,
                    inherit_rot=flags.inherit_rot,
                    inherit_trans=flags.inherit_trans,
                    inherit_parent_index=inherit_parent,
                    inherit_ratio=inherit_ratio,
                    fixed_axis=fixed_axis,
                    local_axis_x=local_axis_x,
                    local_axis_z=local_axis_z,
                    external_parent_index=external_parent,
                    ik_target_index=ik_target,
                    ik_loop_count=ik_loop_count,
                    ik_angle_limit=ik_angle_limit,
                    ik_links=tuple(links),
                    tail=tail,
                )
            )
            if bone.name_jp:
                name_indices.setdefault(bone.name_jp, []).append(index)
            for dependency in (parent, inherit_parent):
                if dependency is not None and dependency >= 0:
                    prerequisites[index].add(dependency)
                    dependents[dependency].add(index)

        rigid_bones = tuple(
            cls._index(
                body.bone_index,
                count,
                f"rigidbodies[{index}].bone_index",
                allow_root=True,
            )
            for index, body in enumerate(model.rigidbodies)
        )
        physics_bones = frozenset(
            bone
            for bone, body in zip(rigid_bones, model.rigidbodies, strict=True)
            if bone >= 0 and body.physics_mode != RigidBodyPhysMode.BONE
        )
        morph_snapshots: list[PmxMorphSnapshot] = []
        for morph_index, morph in enumerate(model.morphs):
            if not isinstance(morph, PmxMorph):
                raise PmxKinematicsError(f"morphs[{morph_index}] 不是 PmxMorph")
            try:
                morph_type = MorphType(morph.morph_type)
            except ValueError as exc:
                raise PmxKinematicsError(
                    f"morphs[{morph_index}].morph_type 无效"
                ) from exc
            items: list[PmxMorphItemSnapshot] = []
            for item_index, item in enumerate(morph.items):
                field_name = f"morphs[{morph_index}].items[{item_index}]"
                if morph_type in (MorphType.GROUP, MorphType.FLIP):
                    expected = (
                        PmxMorphItemGroup
                        if morph_type is MorphType.GROUP
                        else PmxMorphItemFlip
                    )
                    if not isinstance(item, expected):
                        raise PmxKinematicsError(f"{field_name} 类型与 Morph 不符")
                    target = cls._index(
                        item.morph_index,
                        len(model.morphs),
                        f"{field_name}.morph_index",
                    )
                    weight = item.value
                    if type(weight) not in (int, float) or not isfinite(weight):
                        raise PmxKinematicsError(f"{field_name}.value 无效")
                    items.append(
                        PmxMorphItemSnapshot(morph_type, target, float(weight))
                    )
                elif morph_type is MorphType.BONE:
                    if not isinstance(item, PmxMorphItemBone):
                        raise PmxKinematicsError(f"{field_name} 类型与 Morph 不符")
                    target = cls._index(
                        item.bone_index, count, f"{field_name}.bone_index"
                    )
                    translation = cls._vector(
                        item.translation, f"{field_name}.translation"
                    )
                    rotation = cls._quaternion(item.rotation, f"{field_name}.rotation")
                    items.append(
                        PmxMorphItemSnapshot(
                            MorphType.BONE,
                            target,
                            1.0,
                            translation,
                            rotation,
                        )
                    )
                elif morph_type is MorphType.IMPULSE:
                    if not isinstance(item, PmxMorphItemImpulse):
                        raise PmxKinematicsError(f"{field_name} 类型与 Morph 不符")
                    rigid_index = cls._index(
                        item.rigidbody_index,
                        len(rigid_bones),
                        f"{field_name}.rigidbody_index",
                    )
                    items.append(
                        PmxMorphItemSnapshot(morph_type, rigid_bones[rigid_index], 1.0)
                    )
            morph_snapshots.append(
                PmxMorphSnapshot(
                    morph_index,
                    morph.name_jp,
                    morph.name_en,
                    morph_type,
                    tuple(items),
                )
            )
            if morph.name_jp:
                morph_name_indices.setdefault(morph.name_jp, []).append(morph_index)

        schedule = tuple(
            (bone.deform_after_physics, bone.deform_layer, bone.index)
            for bone in snapshots
        )
        order = cls._topological_order(prerequisites, dependents, schedule)
        ik_order = tuple(
            index
            for _, _, index in sorted(schedule)
            if snapshots[index].ik_target_index is not None
        )
        children = tuple(tuple(sorted(items)) for items in dependents)
        ik_affected = {
            index: tuple(
                sorted(
                    cls._walk_edges(
                        tuple(link.bone_index for link in snapshots[index].ik_links),
                        children,
                    )
                )
            )
            for index in ik_order
        }
        ik_by_bone: list[list[int]] = [[] for _ in snapshots]
        for index, affected in ik_affected.items():
            for bone_index in affected:
                ik_by_bone[bone_index].append(index)
        morph_by_bone = cls._morph_affects(morph_snapshots, count)
        fingerprint_data = (
            tuple(astuple(bone) for bone in snapshots),
            tuple(astuple(morph) for morph in morph_snapshots),
            tuple(sorted(physics_bones)),
        )
        fingerprint = sha256(
            dumps(fingerprint_data, ensure_ascii=False, separators=(",", ":")).encode(
                "utf-8"
            )
        ).hexdigest()
        return cls(
            tuple(snapshots),
            fingerprint,
            order,
            tuple(tuple(sorted(items)) for items in prerequisites),
            children,
            MappingProxyType(
                {name: tuple(indices) for name, indices in name_indices.items()}
            ),
            tuple(morph_snapshots),
            MappingProxyType(
                {name: tuple(indices) for name, indices in morph_name_indices.items()}
            ),
            ik_order,
            physics_bones,
            MappingProxyType(ik_affected),
            tuple(tuple(indices) for indices in ik_by_bone),
            morph_by_bone,
        )

    def bone(self, index: int) -> PmxBoneSnapshot:
        """按原始 PMX 索引返回快照骨骼。"""
        if type(index) is not int or not 0 <= index < len(self.bones):
            raise IndexError(f"骨骼索引越界: {index!r}")
        return self.bones[index]

    def name_indices(self, name: str) -> tuple[int, ...]:
        """返回日文原名的全部匹配项以保留重名歧义。"""
        return self._name_indices.get(name, ())

    def morph_name_indices(self, name: str) -> tuple[int, ...]:
        """返回 Morph 日文原名的全部匹配项。"""
        return self._morph_name_indices.get(name, ())

    def dependencies(self, bone_indices: Iterable[int]) -> PmxDependencyReport:
        """计算指定输出所需的前置骨骼及输入骨骼的影响范围。

        Args:
            bone_indices: 一个或多个 PMX 源骨骼索引。

        Returns:
            包含必需前置骨骼、受影响骨骼和最短索引路径的报告。

        Raises:
            PmxKinematicsError: 任一输入索引无效。
        """
        requested = tuple(dict.fromkeys(bone_indices))
        bone_count = len(self.bones)
        for index in requested:
            if type(index) is not int or not 0 <= index < bone_count:
                raise PmxKinematicsError(f"骨骼索引无效: {index!r}")
        return self._dependencies_entry(requested).report

    def _dependencies_entry(
        self, requested: tuple[int, ...] | None
    ) -> _DependencyCacheEntry:
        """按请求索引元组查表或计算并缓存依赖报告与拓扑顺序。"""
        is_full = requested is None or requested == self._all_bone_indices
        if is_full:
            if self._full_dep_entry:
                return self._full_dep_entry[0]
            target_requested = self._all_bone_indices
        else:
            assert requested is not None
            cached = self._dep_cache.get(requested)
            if cached is not None:
                self._dep_cache.move_to_end(requested)
                return cached
            target_requested = requested

        # IK 的控制点、末端和链接独立于 FK 拓扑。
        required_paths = self._walk_edges(target_requested, self._prerequisites_with_ik)
        affected_paths = self._walk_edges(target_requested, self._dependents)
        morph_by_bone = self._morph_by_bone
        morphs = (
            tuple(
                sorted(
                    {
                        morph
                        for index in required_paths
                        for morph in morph_by_bone[index]
                    }
                )
            )
            if morph_by_bone
            else ()
        )
        report = PmxDependencyReport(
            target_requested,
            tuple(sorted(required_paths)),
            tuple(sorted(affected_paths)),
            MappingProxyType(required_paths),
            MappingProxyType(affected_paths),
            tuple(index for index in self.ik_order if index in required_paths),
            morphs,
        )
        order = (
            self.topological_order
            if is_full
            else tuple(i for i in self.topological_order if i in required_paths)
        )
        entry = _DependencyCacheEntry(
            report,
            order,
            frozenset(order),
            {},
            dict(self._ik_affected_order) if is_full else {},
            dict(self._ik_deferred_order) if is_full else {},
        )
        if is_full:
            self._full_dep_entry.append(entry)
        else:
            self._dep_cache[target_requested] = entry
            if len(self._dep_cache) > _DEPENDENCIES_CACHE_MAXSIZE:
                self._dep_cache.popitem(last=False)
        return entry

    def ik_affected(self, controller: int) -> tuple[int, ...]:
        """返回控制骨的链接及父级和付与关系的下游索引。"""
        return self._ik_affected[controller]

    def _ik_affected_order_for(
        self, entry: _DependencyCacheEntry, controller: int
    ) -> tuple[int, ...]:
        """返回指定依赖项内按拓扑序排列的受影响骨骼索引。"""
        cached = entry.ik_affected_orders.get(controller)
        if cached is not None:
            return cached
        order_set = entry.order_set
        filtered = tuple(
            i for i in self._ik_affected_order.get(controller, ()) if i in order_set
        )
        entry.ik_affected_orders[controller] = filtered
        return filtered

    def _ik_deferred_order_for(
        self, entry: _DependencyCacheEntry, controller: int
    ) -> tuple[int, ...]:
        """返回指定依赖项内 IK 迭代期延后刷新的旁支骨骼拓扑序。"""
        cached = entry.ik_deferred_orders.get(controller)
        if cached is not None:
            return cached
        order_set = entry.order_set
        filtered = tuple(
            i for i in self._ik_deferred_order.get(controller, ()) if i in order_set
        )
        entry.ik_deferred_orders[controller] = filtered
        return filtered

    def descendants(self, index: int) -> Mapping[int, tuple[int, ...]]:
        """查询包括自身在内的父级及付与下游路径。"""
        self.bone(index)
        cached = self._descendants_cache.get(index)
        if cached is None:
            cached = MappingProxyType(self._walk_edges((index,), self._dependents))
            self._descendants_cache[index] = cached
        return cached

    @staticmethod
    def _morph_affects(
        morphs: list[PmxMorphSnapshot], bone_count: int
    ) -> tuple[tuple[int, ...], ...]:
        reverse: list[set[int]] = [set() for _ in morphs]
        direct: list[set[int]] = [set() for _ in range(bone_count)]
        for morph in morphs:
            for item in morph.items:
                if item.kind in (MorphType.GROUP, MorphType.FLIP):
                    reverse[item.target_index].add(morph.index)
                elif item.target_index >= 0:
                    direct[item.target_index].add(morph.index)
        edges = tuple(tuple(sorted(items)) for items in reverse)
        return tuple(
            tuple(sorted(PmxSkeleton._walk_edges(tuple(sorted(indices)), edges)))
            for indices in direct
        )

    @staticmethod
    def _vector(value: object, field_name: str) -> Vec3:
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 3
            or any(type(component) not in (int, float) for component in value)
            or any(not isfinite(component) for component in value)
        ):
            raise PmxKinematicsError(f"{field_name} 必须是三个有限数值")
        return float(value[0]), float(value[1]), float(value[2])

    @staticmethod
    def _quaternion(value: object, field_name: str) -> Quaternion:
        if (
            not isinstance(value, (list, tuple))
            or len(value) != 4
            or any(type(component) not in (int, float) for component in value)
            or any(not isfinite(component) for component in value)
        ):
            raise PmxKinematicsError(f"{field_name} 必须是四个有限数值")
        try:
            return VmdRotation.unit(
                (float(value[0]), float(value[1]), float(value[2]), float(value[3]))
            )
        except ValueError as exc:
            raise PmxKinematicsError(f"{field_name} 四元数无效") from exc

    @staticmethod
    def _index(
        value: object, count: int, field_name: str, *, allow_root: bool = False
    ) -> int:
        if type(value) is not int or not (
            (allow_root and value == -1) or 0 <= value < count
        ):
            expected = "-1 或有效骨骼索引" if allow_root else "有效骨骼索引"
            raise PmxKinematicsError(f"{field_name} 必须是{expected}: {value!r}")
        return value

    @staticmethod
    def _topological_order(
        prerequisites: list[set[int]],
        dependents: list[set[int]],
        schedule: tuple[tuple[bool, int, int], ...],
    ) -> tuple[int, ...]:
        pending = [len(items) for items in prerequisites]
        ready: list[tuple[bool, int, int]] = []
        for index, size in enumerate(pending):
            if size == 0:
                heappush(ready, schedule[index])
        order: list[int] = []
        while ready:
            _, _, index = heappop(ready)
            order.append(index)
            for dependent in sorted(dependents[index]):
                pending[dependent] -= 1
                if pending[dependent] == 0:
                    heappush(ready, schedule[dependent])
        if len(order) != len(prerequisites):
            cycle = tuple(index for index, size in enumerate(pending) if size)
            raise PmxKinematicsError(f"父级与付与依赖存在循环: {cycle}")
        return tuple(order)

    def _walk(
        self,
        starts: tuple[int, ...],
        edges: tuple[tuple[int, ...], ...],
        *,
        with_ik: bool = False,
    ) -> dict[int, tuple[int, ...]]:
        if not with_ik:
            return self._walk_edges(starts, edges)
        return self._walk_edges(starts, self._prerequisites_with_ik)

    @staticmethod
    def _walk_edges(
        starts: tuple[int, ...], edges: tuple[tuple[int, ...], ...]
    ) -> dict[int, tuple[int, ...]]:
        paths: dict[int, tuple[int, ...]] = {}
        pending: deque[tuple[int, tuple[int, ...]]] = deque(
            (index, (index,)) for index in starts
        )
        while pending:
            index, path = pending.popleft()
            previous = paths.get(index)
            if previous is not None and len(previous) <= len(path):
                continue
            paths[index] = path
            for neighbor in edges[index]:
                pending.append((neighbor, (*path, neighbor)))
        return paths
