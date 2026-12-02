"""Cython 加速 PMX IK 求解器的类型存根。"""

from collections.abc import Callable, Mapping
from typing import TypeVar

from ..vmd.vmd_frame_codec import Quaternion, Vec3
from .pmx_ik_solver import PmxIkResult
from .pmx_skeleton import PmxBoneSnapshot, PmxSkeleton

_PoseT = TypeVar("_PoseT")

class _NativeSkeletonPlan:
    """为只读 PmxSkeleton 编译全骨架 FK 与静态支持 IK 链的原生 C 规划。"""

    def __init__(self, skeleton: PmxSkeleton) -> None: ...

class _NativeIkWorkspace:
    """挂在 PmxPoseEvaluator 上的可复用原生 C 工作缓冲。"""

    @property
    def supports_full_fk(self) -> bool: ...
    def __init__(self, plan: _NativeSkeletonPlan) -> None: ...
    def begin_frame_fk(
        self,
        order_tuple: tuple[int, ...],
        base_map: Mapping[int, object],
    ) -> None: ...
    def solve_chain_in_place(
        self,
        controller_index: int,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
        deferred_order: tuple[int, ...],
    ) -> PmxIkResult | None: ...
    def export_to_lists(
        self,
        order_tuple: tuple[int, ...],
        local_trans_list: list[Vec3 | None],
        local_rot_list: list[Quaternion | None],
        model_trans_list: list[Vec3 | None],
        model_rot_list: list[Quaternion | None],
        local_ik_map: dict[int, Quaternion],
    ) -> None: ...
    def materialize_bones(
        self,
        requested: tuple[int, ...],
        bones: tuple[PmxBoneSnapshot, ...],
        bone_deltas: Mapping[int, object],
        identity_tf: object,
        scene_root: object | None,
        tf_cls: type[object],
        pose_cls: type[_PoseT],
    ) -> dict[int, _PoseT]: ...
    def solve_chain(
        self,
        controller_index: int,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
        local_trans_list: list[Vec3 | None],
        local_rot_list: list[Quaternion | None],
        model_trans_list: list[Vec3 | None],
        model_rot_list: list[Quaternion | None],
        base_map: Mapping[int, object],
        local_ik_map: dict[int, Quaternion],
    ) -> PmxIkResult | None: ...

class PmxIkSolver:
    """用 Cython 加速 PMX 受限 IK 链的 CCD 求解过程。"""

    def __init__(
        self,
        local_ik: dict[int, Quaternion],
        position: Callable[[int], Vec3],
        local_rotation: Callable[[int], Quaternion],
        parent_rotation: Callable[[int], Quaternion],
        update: Callable[[int], None],
        flush: Callable[[], None] | None = None,
    ) -> None: ...
    def solve(
        self,
        chain: PmxBoneSnapshot,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
    ) -> PmxIkResult: ...
