"""按索引计算 PMX 骨骼的局部、模型和场景空间姿态。"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from math import isfinite
from types import MappingProxyType
from typing import TYPE_CHECKING, Literal, Protocol, Self

from ..pmx.types import MorphType
from ..vmd.vmd_frame_codec import Quaternion, Vec3
from ..vmd.vmd_rotation import VmdRotation
from .pmx_ik_solver import PmxIkResult, PmxIkSolver
from .pmx_kinematics_math import PmxKinematicsMath as Math
from .pmx_morph_dependencies import PmxMorphDependencies
from .pmx_skeleton import (
    PmxBoneSnapshot,
    PmxDependencyReport,
    PmxKinematicsError,
    PmxSkeleton,
    _DependencyCacheEntry,
)

if TYPE_CHECKING:
    from ._fast_pmx_ik_solver import (
        PmxIkSolver as _FastPmxIkSolverType,
    )
    from ._fast_pmx_ik_solver import (
        _NativeIkWorkspace as _FastNativeIkWorkspaceType,
    )
    from ._fast_pmx_ik_solver import (
        _NativeSkeletonPlan as _FastNativeSkeletonPlanType,
    )

_CythonPmxIkSolver: type[_FastPmxIkSolverType] | None
_NativeIkWorkspace: type[_FastNativeIkWorkspaceType] | None
_NativeSkeletonPlan: type[_FastNativeSkeletonPlanType] | None
try:
    from ._fast_pmx_ik_solver import (
        PmxIkSolver as _FastPmxIkSolver,
    )
    from ._fast_pmx_ik_solver import (
        _NativeIkWorkspace as _FastNativeIkWorkspace,
    )
    from ._fast_pmx_ik_solver import (
        _NativeSkeletonPlan as _FastNativeSkeletonPlan,
    )

    _CythonPmxIkSolver = _FastPmxIkSolver
    _NativeIkWorkspace = _FastNativeIkWorkspace
    _NativeSkeletonPlan = _FastNativeSkeletonPlan
except Exception:
    _CythonPmxIkSolver = None
    _NativeIkWorkspace = None
    _NativeSkeletonPlan = None

_BUILTIN_CYTHON_SOLVER = _CythonPmxIkSolver
_ZERO_VEC: Vec3 = (0.0, 0.0, 0.0)
_IDENTITY: Quaternion = (0.0, 0.0, 0.0, 1.0)


@dataclass(frozen=True, slots=True)
class PmxTransform:
    """保存 PMX 原生坐标中的平移与 xyzw 旋转。"""

    translation: Vec3 = (0.0, 0.0, 0.0)
    rotation: Quaternion = (0.0, 0.0, 0.0, 1.0)

    def __post_init__(self) -> None:
        """校验向量并把旋转规范化为单位四元数。"""
        translation = self.translation
        if len(translation) != 3:
            raise PmxKinematicsError("变换平移必须是三个有限数值")
        for value in translation:
            if type(value) not in (int, float) or not isfinite(value):
                raise PmxKinematicsError("变换平移必须是三个有限数值")
        rotation = self.rotation
        if len(rotation) != 4:
            raise PmxKinematicsError("变换旋转必须是 xyzw 四元数")
        try:
            normalized = VmdRotation.unit(rotation)
        except (TypeError, ValueError) as exc:
            raise PmxKinematicsError(f"变换旋转无效: {exc}") from exc
        object.__setattr__(
            self,
            "translation",
            (float(translation[0]), float(translation[1]), float(translation[2])),
        )
        object.__setattr__(self, "rotation", normalized)

    @classmethod
    def _from_trusted(cls, translation: Vec3, rotation: Quaternion) -> PmxTransform:
        """内部免校验构造通道,仅接受已验证的 float 平移与单位四元数。"""
        instance = object.__new__(cls)
        object.__setattr__(instance, "translation", translation)
        object.__setattr__(instance, "rotation", rotation)
        return instance


@dataclass(frozen=True, slots=True)
class PmxPoseInput:
    """封存一个时点的 Bone 增量、Morph 权重和 IK 显式开关。"""

    bone_deltas: Mapping[int, PmxTransform] = field(default_factory=dict)
    morph_weights: Mapping[int, float] = field(default_factory=dict)
    ik_enabled: Mapping[int, bool] = field(default_factory=dict)
    skeleton_fingerprint: str | None = None
    source_sha256: str | None = None
    display_enabled: bool | None = None
    ik_sources: Mapping[int, str] = field(default_factory=dict, kw_only=True)
    binding_diagnostics: tuple[PmxPoseDiagnostic, ...] = field(default=(), kw_only=True)

    def __post_init__(self) -> None:
        """复制并验证输入映射以避免调用方后续修改姿态。"""
        bones: dict[int, PmxTransform] = {}
        for index, transform in self.bone_deltas.items():
            if (
                type(index) is not int
                or index < 0
                or not isinstance(transform, PmxTransform)
            ):
                raise PmxKinematicsError(f"Bone 姿态输入无效: {index!r}")
            bones[index] = transform
        morphs: dict[int, float] = {}
        for index, weight in self.morph_weights.items():
            if (
                type(index) is not int
                or index < 0
                or type(weight) not in (int, float)
                or not isfinite(weight)
            ):
                raise PmxKinematicsError(f"Morph 姿态输入无效: {index!r}={weight!r}")
            morphs[index] = float(weight)
        ik: dict[int, bool] = {}
        for index, enabled in self.ik_enabled.items():
            if type(index) is not int or index < 0 or type(enabled) is not bool:
                raise PmxKinematicsError(f"IK 姿态输入无效: {index!r}={enabled!r}")
            ik[index] = enabled
        object.__setattr__(self, "bone_deltas", MappingProxyType(bones))
        object.__setattr__(self, "morph_weights", MappingProxyType(morphs))
        object.__setattr__(self, "ik_enabled", MappingProxyType(ik))
        if self.display_enabled is not None and type(self.display_enabled) is not bool:
            raise PmxKinematicsError("display_enabled 必须是 bool 或 None")
        sources = dict(self.ik_sources)
        if any(
            index not in ik or not isinstance(source, str)
            for index, source in sources.items()
        ):
            raise PmxKinematicsError("IK 开关来源需要对应的布尔状态")
        object.__setattr__(self, "ik_sources", MappingProxyType(sources))
        object.__setattr__(self, "binding_diagnostics", tuple(self.binding_diagnostics))

    @classmethod
    def _from_trusted(
        cls,
        bone_deltas: dict[int, PmxTransform],
        morph_weights: dict[int, float],
        ik_enabled: dict[int, bool],
        *,
        skeleton_fingerprint: str | None,
        source_sha256: str | None,
        display_enabled: bool | None,
        ik_sources: dict[int, str],
        binding_diagnostics: tuple[PmxPoseDiagnostic, ...],
    ) -> Self:
        """内部免复制校验通道, 仅接受由 VMD 绑定新构造并已校验的映射。"""
        instance = object.__new__(cls)
        object.__setattr__(instance, "bone_deltas", MappingProxyType(bone_deltas))
        object.__setattr__(instance, "morph_weights", MappingProxyType(morph_weights))
        object.__setattr__(instance, "ik_enabled", MappingProxyType(ik_enabled))
        object.__setattr__(instance, "skeleton_fingerprint", skeleton_fingerprint)
        object.__setattr__(instance, "source_sha256", source_sha256)
        object.__setattr__(instance, "display_enabled", display_enabled)
        object.__setattr__(instance, "ik_sources", MappingProxyType(ik_sources))
        object.__setattr__(instance, "binding_diagnostics", binding_diagnostics)
        return instance


@dataclass(frozen=True, slots=True)
class PmxPoseOptions:
    """声明姿态求值阶段及可选模型到场景空间的变换。"""

    phase: Literal["before_physics", "after_physics"] = "before_physics"
    scene_root: PmxTransform | None = None
    external_parents: Mapping[int, PmxTransform] = field(default_factory=dict)
    physics_transforms: Mapping[int, PmxTransform] = field(default_factory=dict)
    ik_tolerance: float = 1e-7

    def __post_init__(self) -> None:
        """验证阶段和场景变换类型。"""
        if self.phase not in ("before_physics", "after_physics"):
            raise PmxKinematicsError(f"姿态求值阶段无效: {self.phase!r}")
        if self.scene_root is not None and not isinstance(
            self.scene_root, PmxTransform
        ):
            raise PmxKinematicsError("scene_root 必须是 PmxTransform")
        external = MappingProxyType(dict(self.external_parents))
        physics = MappingProxyType(dict(self.physics_transforms))
        for transforms in (external, physics):
            if any(
                type(index) is not int or not isinstance(transform, PmxTransform)
                for index, transform in transforms.items()
            ):
                raise PmxKinematicsError("外部与物理变换需要整数索引与 PmxTransform")
        object.__setattr__(self, "external_parents", external)
        object.__setattr__(self, "physics_transforms", physics)
        if (
            type(self.ik_tolerance) not in (int, float)
            or not isfinite(self.ik_tolerance)
            or self.ik_tolerance <= 0
        ):
            raise PmxKinematicsError("ik_tolerance 必须是有限正值")


@dataclass(frozen=True, slots=True)
class PmxPoseDiagnostic:
    """标出姿态不可用的原因及其依赖路径。"""

    code: str
    bone_path: tuple[int, ...]
    morph_path: tuple[int, ...] = ()
    ik_controller: int | None = None


@dataclass(frozen=True, slots=True)
class PmxBonePose:
    """保存单骨骼的输入、有效局部变换和空间姿态。"""

    index: int
    rest_offset: Vec3
    animation_delta: PmxTransform
    local_transform: PmxTransform | None
    model_transform: PmxTransform | None
    scene_transform: PmxTransform | None
    status: Literal["available", "approximate", "unavailable"]
    diagnostics: tuple[PmxPoseDiagnostic, ...] = ()


@dataclass(frozen=True, slots=True)
class PmxPoseResult:
    """保存指定骨骼的姿态及本次依赖闭包。"""

    skeleton_fingerprint: str
    phase: Literal["before_physics", "after_physics"]
    bones: Mapping[int, PmxBonePose]
    dependencies: PmxDependencyReport
    ik_results: tuple[PmxIkResult, ...] = ()
    display_enabled: bool | None = None

    def __post_init__(self) -> None:
        """封存求值结果映射。"""
        object.__setattr__(self, "bones", MappingProxyType(dict(self.bones)))

    def bone(self, index: int) -> PmxBonePose:
        """返回本次已请求的骨骼结果。"""
        try:
            return self.bones[index]
        except KeyError as exc:
            raise KeyError(f"骨骼 {index} 不在本次姿态结果中") from exc


_IDENTITY_TRANSFORM = PmxTransform()
_DEFAULT_OPTIONS = PmxPoseOptions()


class PmxPoseEvaluator:
    """使用编译骨架和单帧输入求值 FK、变形和受限 IK。"""

    def __init__(self, skeleton: PmxSkeleton) -> None:
        """创建绑定到不可变骨架快照的可复用求值器。"""
        self._skeleton = skeleton
        self._morph_graph = PmxMorphDependencies(skeleton)
        self._native_workspace: _FastNativeIkWorkspaceType | None = None
        # 原生常驻 FK 只处理普通骨骼. 含外部父级, 物理后变形或无效固定轴的骨骼
        # 及其依赖闭包继续走 Python 求值, 保留诊断与回退语义。
        self._native_special_bones: frozenset[int] = frozenset(
            index
            for index, bone in enumerate(skeleton.bones)
            if (
                bone.external_parent_index is not None
                or bone.deform_after_physics
                or index in skeleton._invalid_fixed_axis
            )
        )

    def _get_native_workspace(self) -> _FastNativeIkWorkspaceType | None:
        """在未替换内置 Cython 求解器时返回可复用的原生 IK 工作缓冲。"""
        if (
            _BUILTIN_CYTHON_SOLVER is None
            or _CythonPmxIkSolver is not _BUILTIN_CYTHON_SOLVER
            or _NativeSkeletonPlan is None
            or _NativeIkWorkspace is None
            or not self._skeleton.bones
        ):
            return None
        if self._native_workspace is not None:
            return self._native_workspace
        try:
            plan_cache = self._skeleton._native_ik_plan
            if plan_cache:
                plan = plan_cache[0]
            else:
                plan = _NativeSkeletonPlan(self._skeleton)
                plan_cache.append(plan)
            assert isinstance(plan, _NativeSkeletonPlan)
            self._native_workspace = _NativeIkWorkspace(plan)
        except Exception:
            return None
        return self._native_workspace

    def evaluate(
        self,
        pose: PmxPoseInput,
        *,
        bone_indices: Iterable[int] | None = None,
        options: PmxPoseOptions | None = None,
    ) -> PmxPoseResult:
        """计算全骨架或指定索引的静止或动画姿态。

        Args:
            pose: 按 PMX 原始索引提供的单帧姿态输入。
            bone_indices: 要返回的索引, None 表示全部, 空集合表示不返回骨骼。
            options: 求值阶段及可选场景根变换。

        Returns:
            包含指定骨骼姿态和依赖闭包的不可变结果。

        Raises:
            PmxKinematicsError: 输入绑定到其他骨架或索引超出当前骨架。
        """
        if pose.skeleton_fingerprint not in (None, self._skeleton.fingerprint):
            raise PmxKinematicsError("姿态输入绑定到不同的 PMX 骨架快照")
        self._validate_pose_indices(pose)
        settings = _DEFAULT_OPTIONS if options is None else options
        if bone_indices is None:
            dep_entry = self._skeleton._dependencies_entry(None)
            requested = self._skeleton._all_bone_indices
        else:
            requested = tuple(dict.fromkeys(bone_indices))
            bone_count = len(self._skeleton.bones)
            for index in requested:
                if type(index) is not int or not 0 <= index < bone_count:
                    raise PmxKinematicsError(f"骨骼索引无效: {index!r}")
            dep_entry = self._skeleton._dependencies_entry(requested)
        dependencies = dep_entry.report
        if settings.physics_transforms:
            for index in settings.physics_transforms:
                self._skeleton.bone(index)
        frame = _PoseFrame(
            self._skeleton,
            pose,
            settings,
            dep_entry,
            self._morph_graph,
            self._get_native_workspace(),
            self._native_special_bones,
        )
        ik_results = frame.compute()
        result_bones = frame.materialize_requested(requested, settings.scene_root)
        return PmxPoseResult(
            self._skeleton.fingerprint,
            settings.phase,
            result_bones,
            dependencies,
            ik_results,
            pose.display_enabled,
        )

    def _validate_pose_indices(self, pose: PmxPoseInput) -> None:
        bone_limit = len(self._skeleton.bones)
        if pose.bone_deltas:
            for index in pose.bone_deltas:
                if index >= bone_limit:
                    raise PmxKinematicsError(f"Bone 姿态索引超出骨架: {index}")
        if pose.ik_enabled:
            bones = self._skeleton.bones
            for index in pose.ik_enabled:
                if index >= bone_limit:
                    raise PmxKinematicsError(f"IK 姿态索引超出骨架: {index}")
                if bones[index].ik_target_index is None:
                    raise PmxKinematicsError(f"IK 姿态索引不是控制骨: {index}")
        if pose.morph_weights:
            morph_limit = len(self._skeleton.morphs)
            for index in pose.morph_weights:
                if index >= morph_limit:
                    raise PmxKinematicsError(f"Morph 姿态索引超出骨架: {index}")


class _IkSolver(Protocol):
    """描述 Python 与 Cython IK 求解器共用的调用面。"""

    def solve(
        self,
        chain: PmxBoneSnapshot,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
    ) -> PmxIkResult: ...


class _PoseFrame:
    """保存单次求值的数据并在链接旋转后更新受影响节点。"""

    def __init__(
        self,
        skeleton: PmxSkeleton,
        pose: PmxPoseInput,
        options: PmxPoseOptions,
        dep_entry: _DependencyCacheEntry,
        morph_graph: PmxMorphDependencies,
        native_workspace: _FastNativeIkWorkspaceType | None = None,
        native_special_bones: frozenset[int] = frozenset(),
    ) -> None:
        self.skeleton = skeleton
        self.pose = pose
        self.options = options
        self._dep_entry = dep_entry
        self.dependencies = dep_entry.report
        self.order = dep_entry.order
        self._order_set = dep_entry.order_set
        self._morph_graph = morph_graph
        self._native_special_bones = native_special_bones
        bone_count = len(skeleton.bones)
        self._bone_diag: list[tuple[PmxPoseDiagnostic, ...]] = [()] * bone_count
        self._local_trans: list[Vec3 | None] = [None] * bone_count
        self._local_rot: list[Quaternion | None] = [None] * bone_count
        self._model_trans: list[Vec3 | None] = [None] * bone_count
        self._model_rot: list[Quaternion | None] = [None] * bone_count
        self.local_ik: dict[int, Quaternion] = {}
        self._diagnostics: dict[int, list[PmxPoseDiagnostic]] = {}
        self._base = dict(pose.bone_deltas)
        self._dirty = dep_entry.dirty_orders
        self._identity = _IDENTITY_TRANSFORM
        self._after_physics = False
        self._solver: _IkSolver | None = None
        self._python_solver: PmxIkSolver | None = None
        self._cython_active = False
        self._native_workspace = native_workspace
        self._native_resident = False
        self._active_minimal_orders: Mapping[int, tuple[int, ...]] | None = None
        self._active_minimal_union: tuple[int, ...] | None = None
        for issue in pose.binding_diagnostics:
            self._diagnostics.setdefault(issue.bone_path[0], []).append(issue)

    def _ensure_solver(self) -> _IkSolver:
        if self._solver is not None:
            return self._solver
        self._python_solver = PmxIkSolver(
            self.local_ik,
            self._position,
            self._local_rotation,
            self._parent_rotation,
            self._update,
            flush=self._flush_active_ik,
        )
        self._solver = self._python_solver
        if _CythonPmxIkSolver is not None:
            try:
                if _CythonPmxIkSolver is _BUILTIN_CYTHON_SOLVER:
                    self._solver = _CythonPmxIkSolver(
                        self.local_ik,
                        self._position,
                        self._local_rotation,
                        self._parent_rotation,
                        self._update,
                        flush=self._flush_active_ik,
                    )
                else:
                    self._solver = _CythonPmxIkSolver(
                        self.local_ik,
                        self._position,
                        self._local_rotation,
                        self._parent_rotation,
                        self._update,
                    )
                self._cython_active = True
            except Exception:
                self._solver = self._python_solver
        return self._solver

    def _parent_rotation(self, index: int) -> Quaternion:
        parent_index = self.skeleton.bones[index].parent_index
        if parent_index < 0:
            return _IDENTITY
        rot = self._model_rot[parent_index]
        assert rot is not None
        return rot

    def compute(self) -> tuple[PmxIkResult, ...]:
        """执行 Morph、变形、物理前后的 IK 与外部姿态组合。"""
        self._apply_morphs()
        controllers = self.dependencies.ik_controllers
        bones = self.skeleton.bones
        workspace = self._native_workspace
        can_resident = (
            workspace is not None
            and not self._diagnostics
            and self.options.phase == "before_physics"
            and not self.options.physics_transforms
            and getattr(workspace, "supports_full_fk", False)
            and self._native_special_bones.isdisjoint(self.order)
            and all(
                (not self.pose.ik_enabled.get(c, False))
                or self.skeleton._ik_static_supported.get(c, False)
                for c in controllers
            )
        )
        if can_resident and workspace is not None:
            try:
                workspace.begin_frame_fk(self.order, self._base)
                self._native_resident = True
            except Exception:
                self._native_resident = False
                self._native_workspace = None
        if not self._native_resident:
            for index in self.order:
                self._compute_bone(index)
        results = [
            self._solve(index)
            for index in controllers
            if not bones[index].deform_after_physics
        ]
        self._after_physics = self.options.phase == "after_physics"
        if self._after_physics:
            for index in self.order:
                self._compute_bone(index)
        if controllers:
            results.extend(
                self._solve(index)
                for index in controllers
                if bones[index].deform_after_physics
            )
        return tuple(results)

    def _apply_morphs(self) -> None:
        if not self.pose.morph_weights:
            return
        graph = self._morph_graph
        weights: dict[int, float] = {}
        relevant = frozenset(self.dependencies.morph_indices)
        for source, weight in sorted(self.pose.morph_weights.items()):
            if not weight or source not in relevant:
                continue
            for path in graph.paths(source):
                index = path.indices[-1]
                morph = self.skeleton.morphs[index]
                if path.issue is not None:
                    if (
                        self.options.phase == "before_physics"
                        and path.issue == "impulse_morph"
                    ):
                        continue
                    if path.weight != 0:
                        for bone_index in graph.bone_targets(morph):
                            self._mark(bone_index, path.issue, morph_path=path.indices)
                    if path.issue == "morph_cycle":
                        for node in graph.paths(index):
                            for bone_index in graph.bone_targets(
                                self.skeleton.morphs[node.indices[-1]]
                            ):
                                self._mark(
                                    bone_index, path.issue, morph_path=path.indices
                                )
                    continue
                if morph.morph_type is MorphType.BONE and path.weight is not None:
                    weights[index] = weights.get(index, 0.0) + weight * path.weight
        for index, weight in sorted(weights.items()):
            for item in self.skeleton.morphs[index].items:
                current = self._base.get(item.target_index, self._identity)
                assert item.translation is not None
                assert item.rotation is not None
                self._base[item.target_index] = PmxTransform._from_trusted(
                    Math.add(current.translation, Math.scale(item.translation, weight)),
                    Math.multiply(
                        current.rotation,
                        Math.slerp_identity(item.rotation, weight),
                    ),
                )

    def _compute_bone(self, index: int) -> None:
        bone = self.skeleton.bones[index]
        raw_diag = self._diagnostics.get(index)
        diagnostics: list[PmxPoseDiagnostic] | None = (
            list(raw_diag) if raw_diag else None
        )
        external = None
        if bone.external_parent_index is not None:
            external = self.options.external_parents.get(bone.external_parent_index)
            if external is None:
                if diagnostics is None:
                    diagnostics = []
                diagnostics.append(
                    PmxPoseDiagnostic("external_parent_transform_required", (index,))
                )
        if bone.deform_after_physics and not self._after_physics:
            if diagnostics is None:
                diagnostics = []
            diagnostics.append(
                PmxPoseDiagnostic("after_physics_bone_deferred", (index,))
            )
        physics = (
            self.options.physics_transforms.get(index) if self._after_physics else None
        )
        if (
            self._after_physics
            and index in self.skeleton.physics_bones
            and physics is None
        ):
            if diagnostics is None:
                diagnostics = []
            diagnostics.append(
                PmxPoseDiagnostic("physics_transform_required", (index,))
            )
        parent_index = bone.parent_index
        inherit_index = bone.inherit_parent_index
        if parent_index >= 0:
            parent_diag = self._bone_diag[parent_index]
            if parent_diag:
                if diagnostics is None:
                    diagnostics = []
                diagnostics.extend(
                    replace(issue, bone_path=(*issue.bone_path, index))
                    for issue in parent_diag
                )
        if (
            inherit_index is not None
            and inherit_index >= 0
            and inherit_index != parent_index
        ):
            inherit_diag = self._bone_diag[inherit_index]
            if inherit_diag:
                if diagnostics is None:
                    diagnostics = []
                diagnostics.extend(
                    replace(issue, bone_path=(*issue.bone_path, index))
                    for issue in inherit_diag
                )
        if index in self.skeleton._invalid_fixed_axis:
            if diagnostics is None:
                diagnostics = []
            diagnostics.append(PmxPoseDiagnostic("invalid_fixed_axis", (index,)))
        if diagnostics:
            self._local_trans[index] = None
            self._local_rot[index] = None
            self._model_trans[index] = None
            self._model_rot[index] = None
            self._bone_diag[index] = tuple(dict.fromkeys(diagnostics))
            return
        if parent_index < 0:
            parent_trans = _ZERO_VEC
            parent_rot = _IDENTITY
        else:
            p_trans = self._model_trans[parent_index]
            p_rot = self._model_rot[parent_index]
            assert p_trans is not None
            assert p_rot is not None
            parent_trans = p_trans
            parent_rot = p_rot
        if external is not None:
            parent_trans, parent_rot = Math.compose(
                external.translation, external.rotation, parent_trans, parent_rot
            )
        base = self._base.get(index, self._identity)
        translation = (
            bone.rest_offset
            if base is self._identity
            else Math.add(bone.rest_offset, base.translation)
        )
        ik_rotation = self.local_ik.get(index)
        rotation = (
            base.rotation
            if ik_rotation is None
            else (
                ik_rotation
                if base is self._identity
                else Math.multiply(ik_rotation, base.rotation)
            )
        )
        if inherit_index is not None:
            inherited_translation, inherited_rotation = self._append_raw(
                bone, parent_rot
            )
            translation = Math.add(translation, inherited_translation)
            rotation = Math.multiply(rotation, inherited_rotation)
        if bone.fixed_axis is not None:
            rotation = Math.fixed_axis_unit(
                rotation, self.skeleton._unit_fixed_axis[index]
            )
        if physics is None:
            model_trans, model_rot = Math.compose(
                parent_trans, parent_rot, translation, rotation
            )
        else:
            model_trans = physics.translation
            model_rot = physics.rotation
            inverse = Math.conjugate(parent_rot)
            translation = Math.rotate(inverse, Math.subtract(model_trans, parent_trans))
            rotation = Math.multiply(inverse, model_rot)
        self._bone_diag[index] = ()
        self._local_trans[index] = translation
        self._local_rot[index] = rotation
        self._model_trans[index] = model_trans
        self._model_rot[index] = model_rot

    def _compute_bone_fast(self, index: int) -> None:
        """IK 迭代期轻量更新单骨局部与模型变换,跳过对象与诊断分配。"""
        bone = self.skeleton.bones[index]
        parent_index = bone.parent_index
        if parent_index < 0:
            parent_trans = _ZERO_VEC
            parent_rot = _IDENTITY
        else:
            p_trans = self._model_trans[parent_index]
            p_rot = self._model_rot[parent_index]
            assert p_trans is not None
            assert p_rot is not None
            parent_trans = p_trans
            parent_rot = p_rot
        ext_index = bone.external_parent_index
        if ext_index is not None:
            external = self.options.external_parents[ext_index]
            parent_trans, parent_rot = Math.compose(
                external.translation, external.rotation, parent_trans, parent_rot
            )
        base = self._base.get(index)
        if base is None:
            translation = bone.rest_offset
            ik_rotation = self.local_ik.get(index)
            rotation = _IDENTITY if ik_rotation is None else ik_rotation
        else:
            translation = Math.add(bone.rest_offset, base.translation)
            ik_rotation = self.local_ik.get(index)
            rotation = (
                base.rotation
                if ik_rotation is None
                else Math.multiply(ik_rotation, base.rotation)
            )
        if bone.inherit_parent_index is not None:
            inherited_translation, inherited_rotation = self._append_raw(
                bone, parent_rot
            )
            translation = Math.add(translation, inherited_translation)
            rotation = Math.multiply(rotation, inherited_rotation)
        if bone.fixed_axis is not None:
            rotation = Math.fixed_axis_unit(
                rotation, self.skeleton._unit_fixed_axis[index]
            )
        physics = (
            self.options.physics_transforms.get(index) if self._after_physics else None
        )
        if physics is None:
            model_trans, model_rot = Math.compose(
                parent_trans, parent_rot, translation, rotation
            )
        else:
            model_trans = physics.translation
            model_rot = physics.rotation
            inverse = Math.conjugate(parent_rot)
            translation = Math.rotate(inverse, Math.subtract(model_trans, parent_trans))
            rotation = Math.multiply(inverse, model_rot)
        self._local_trans[index] = translation
        self._local_rot[index] = rotation
        self._model_trans[index] = model_trans
        self._model_rot[index] = model_rot

    def materialize_requested(
        self,
        requested: tuple[int, ...],
        scene_root: PmxTransform | None,
    ) -> dict[int, PmxBonePose]:
        """仅对 requested 骨骼一次性物化不可变 PmxBonePose 字典。"""
        if self._native_resident and self._native_workspace is not None:
            return self._native_workspace.materialize_bones(
                requested,
                self.skeleton.bones,
                self.pose.bone_deltas,
                self._identity,
                scene_root,
                PmxTransform,
                PmxBonePose,
            )
        bones = self.skeleton.bones
        deltas = self.pose.bone_deltas
        identity = self._identity
        bone_diag = self._bone_diag
        local_trans = self._local_trans
        local_rot = self._local_rot
        model_trans = self._model_trans
        model_rot = self._model_rot
        make_tf = PmxTransform._from_trusted
        result: dict[int, PmxBonePose] = {}
        if scene_root is None:
            for index in requested:
                bone = bones[index]
                delta = deltas.get(index, identity)
                diag = bone_diag[index]
                if diag:
                    result[index] = PmxBonePose(
                        index,
                        bone.rest_offset,
                        delta,
                        None,
                        None,
                        None,
                        "unavailable",
                        diag,
                    )
                    continue
                l_trans = local_trans[index]
                l_rot = local_rot[index]
                m_trans = model_trans[index]
                m_rot = model_rot[index]
                assert l_trans is not None
                assert l_rot is not None
                assert m_trans is not None
                assert m_rot is not None
                result[index] = PmxBonePose(
                    index,
                    bone.rest_offset,
                    delta,
                    make_tf(l_trans, l_rot),
                    make_tf(m_trans, m_rot),
                    None,
                    "available",
                )
            return result
        scene_trans = scene_root.translation
        scene_rot = scene_root.rotation
        for index in requested:
            bone = bones[index]
            delta = deltas.get(index, identity)
            diag = bone_diag[index]
            if diag:
                result[index] = PmxBonePose(
                    index,
                    bone.rest_offset,
                    delta,
                    None,
                    None,
                    None,
                    "unavailable",
                    diag,
                )
                continue
            l_trans = local_trans[index]
            l_rot = local_rot[index]
            m_trans = model_trans[index]
            m_rot = model_rot[index]
            assert l_trans is not None
            assert l_rot is not None
            assert m_trans is not None
            assert m_rot is not None
            s_trans, s_rot = Math.compose(scene_trans, scene_rot, m_trans, m_rot)
            result[index] = PmxBonePose(
                index,
                bone.rest_offset,
                delta,
                make_tf(l_trans, l_rot),
                make_tf(m_trans, m_rot),
                make_tf(s_trans, s_rot),
                "available",
            )
        return result

    def _append_raw(
        self, bone: PmxBoneSnapshot, parent_rot: Quaternion
    ) -> tuple[Vec3, Quaternion]:
        source = bone.inherit_parent_index
        assert source is not None
        if not bone.inherit_local:
            # 普通付与使用局部增量。父节点旋转会在 FK 时另行应用。
            l_trans = self._local_trans[source]
            l_rot = self._local_rot[source]
            assert l_trans is not None
            assert l_rot is not None
            displacement = Math.subtract(
                l_trans, self.skeleton.bones[source].rest_offset
            )
            rotation = l_rot
        else:
            m_trans = self._model_trans[source]
            m_rot = self._model_rot[source]
            assert m_trans is not None
            assert m_rot is not None
            inverse = Math.conjugate(parent_rot)
            rest = self.skeleton.bones[source].position
            displacement = Math.rotate(inverse, Math.subtract(m_trans, rest))
            rotation = Math.multiply(Math.multiply(inverse, m_rot), parent_rot)
        ratio = bone.inherit_ratio or 0.0
        return (
            Math.scale(displacement, ratio) if bone.inherit_trans else _ZERO_VEC,
            Math.slerp_identity(rotation, ratio) if bone.inherit_rot else _IDENTITY,
        )

    def _flush_active_ik(self) -> None:
        """在写回最佳局部旋转后按拓扑序一次性刷新当前 IK 最小子图。"""
        minimal_union = self._active_minimal_union
        if minimal_union is None:
            return
        for item in minimal_union:
            self._compute_bone_fast(item)

    def _solve(self, index: int) -> PmxIkResult:
        chain = self.skeleton.bones[index]
        target = chain.ik_target_index
        assert target is not None
        enabled = self.pose.ik_enabled.get(index, False)
        source = self.pose.ik_sources.get(
            index, "manual" if index in self.pose.ik_enabled else "manual_default"
        )
        affected = self.skeleton.ik_affected(index)
        if not enabled:
            reason = "disabled"
        elif self._native_resident and self._native_workspace is not None:
            workspace = self._native_workspace
            deferred_order = self.skeleton._ik_deferred_order_for(
                self._dep_entry, index
            )
            resident_result: PmxIkResult | None = None
            try:
                resident_result = workspace.solve_chain_in_place(
                    index,
                    affected,
                    source,
                    self.options.ik_tolerance,
                    deferred_order,
                )
            except Exception:
                resident_result = None
            if resident_result is not None:
                return resident_result
            workspace.export_to_lists(
                self.order,
                self._local_trans,
                self._local_rot,
                self._model_trans,
                self._model_rot,
                self.local_ik,
            )
            self._native_resident = False
            self._native_workspace = None
            for item in self.skeleton._ik_affected_order_for(self._dep_entry, index):
                self._compute_bone(item)
            self._ensure_solver()
            self._cython_active = False
            self._solver = self._python_solver
            assert self._python_solver is not None
            minimal_orders = self.skeleton._ik_minimal_orders[index]
            minimal_union = self.skeleton._ik_minimal_union[index]
            self._active_minimal_orders = minimal_orders
            self._active_minimal_union = minimal_union
            try:
                fallback_result = self._python_solver.solve(
                    chain, affected, source, self.options.ik_tolerance
                )
            finally:
                self._active_minimal_orders = None
                self._active_minimal_union = None
            for item in deferred_order:
                self._compute_bone(item)
            return fallback_result
        elif chain.deform_after_physics and not self._after_physics:
            reason = "deferred"
        elif not self._supported(chain, target, affected):
            reason = "unsupported_chain"
        elif any(
            self._model_trans[item] is None
            for item in (index, target, *self.skeleton._ik_link_indices[index])
        ):
            reason = "unavailable_dependencies"
        else:
            minimal_orders = self.skeleton._ik_minimal_orders[index]
            minimal_union = self.skeleton._ik_minimal_union[index]
            result: PmxIkResult | None = None
            if self._native_workspace is not None and not (
                self._after_physics and self.options.physics_transforms
            ):
                rotation_indices = self.skeleton._ik_link_indices[index]
                rotations_before = {
                    bone_index: self.local_ik[bone_index]
                    for bone_index in rotation_indices
                    if bone_index in self.local_ik
                }
                try:
                    result = self._native_workspace.solve_chain(
                        index,
                        affected,
                        source,
                        self.options.ik_tolerance,
                        self._local_trans,
                        self._local_rot,
                        self._model_trans,
                        self._model_rot,
                        self._base,
                        self.local_ik,
                    )
                except Exception:
                    for bone_index in rotation_indices:
                        if bone_index in rotations_before:
                            self.local_ik[bone_index] = rotations_before[bone_index]
                        else:
                            self.local_ik.pop(bone_index, None)
                    for item in self.skeleton._ik_affected_order_for(
                        self._dep_entry, index
                    ):
                        self._compute_bone(item)
                    self._native_workspace = None
                    self._ensure_solver()
                    self._cython_active = False
                    self._solver = self._python_solver
            if result is None:
                solver = self._ensure_solver()
                self._active_minimal_orders = minimal_orders
                self._active_minimal_union = minimal_union
                try:
                    if not self._cython_active:
                        result = solver.solve(
                            chain, affected, source, self.options.ik_tolerance
                        )
                    else:
                        rotation_indices = self.skeleton._ik_link_indices[index]
                        rotations_before = {
                            bone_index: self.local_ik[bone_index]
                            for bone_index in rotation_indices
                            if bone_index in self.local_ik
                        }
                        try:
                            result = solver.solve(
                                chain, affected, source, self.options.ik_tolerance
                            )
                        except Exception:
                            self._active_minimal_orders = None
                            self._active_minimal_union = None
                            for bone_index in rotation_indices:
                                if bone_index in rotations_before:
                                    self.local_ik[bone_index] = rotations_before[
                                        bone_index
                                    ]
                                else:
                                    self.local_ik.pop(bone_index, None)
                            for item in self.skeleton._ik_affected_order_for(
                                self._dep_entry, index
                            ):
                                self._compute_bone(item)
                            self._cython_active = False
                            self._solver = self._python_solver
                            assert self._python_solver is not None
                            self._active_minimal_orders = minimal_orders
                            self._active_minimal_union = minimal_union
                            result = self._python_solver.solve(
                                chain, affected, source, self.options.ik_tolerance
                            )
                finally:
                    self._active_minimal_orders = None
                    self._active_minimal_union = None
            for item in self.skeleton._ik_deferred_order_for(self._dep_entry, index):
                self._compute_bone(item)
            return result
        if reason in ("unsupported_chain", "unavailable_dependencies"):
            for link in chain.ik_links:
                self._mark(link.bone_index, reason, ik_controller=index)
                self._update(link.bone_index)
        return PmxIkResult(
            index, target, enabled, source, 0, None, None, None, reason, affected
        )

    def _supported(
        self, chain: PmxBoneSnapshot, target: int, affected: tuple[int, ...]
    ) -> bool:
        if not self.skeleton._ik_static_supported.get(chain.index, False):
            return False
        if not self._after_physics or not self.options.physics_transforms:
            return True
        physics = self.options.physics_transforms
        return all(
            bone_index not in physics
            for bone_index in self.skeleton._ik_link_indices[chain.index]
        )

    def _mark(
        self,
        index: int,
        code: str,
        *,
        morph_path: tuple[int, ...] = (),
        ik_controller: int | None = None,
    ) -> None:
        self._diagnostics.setdefault(index, []).append(
            PmxPoseDiagnostic(code, (index,), morph_path, ik_controller)
        )

    def _update(self, index: int) -> None:
        minimal_orders = self._active_minimal_orders
        if minimal_orders is not None:
            order = minimal_orders.get(index)
            if order is not None:
                for item in order:
                    self._compute_bone_fast(item)
                return
        if index not in self._dirty:
            downstream = self.skeleton.descendants(index)
            self._dirty[index] = tuple(
                item for item in self.order if item in downstream
            )
        for item in self._dirty[index]:
            self._compute_bone(item)

    def _position(self, index: int) -> Vec3:
        trans = self._model_trans[index]
        assert trans is not None
        return trans

    def _local_rotation(self, index: int) -> Quaternion:
        rot = self._local_rot[index]
        assert rot is not None
        return rot
