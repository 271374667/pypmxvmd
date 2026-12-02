from collections.abc import Callable, Mapping

from pypmxvmd.common.kinematics.pmx_ik_solver import PmxIkResult
from pypmxvmd.common.kinematics.pmx_skeleton import PmxBoneSnapshot, PmxSkeleton
from pypmxvmd.common.vmd.vmd_frame_codec import Quaternion, Vec3

class _NativeSkeletonPlan:
    def __init__(self, skeleton: PmxSkeleton) -> None: ...

class _NativeIkWorkspace:
    def __init__(self, plan: _NativeSkeletonPlan) -> None: ...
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
    def __init__(
        self,
        rotations: dict[int, Quaternion],
        position: Callable[[int], Vec3],
        local_rotation: Callable[[int], Quaternion],
        parent_rotation: Callable[[int], Quaternion],
        update: Callable[[int], None],
        *,
        flush: Callable[[], None] | None = None,
    ) -> None: ...
    def solve(
        self,
        chain: PmxBoneSnapshot,
        affected: tuple[int, ...],
        source: str,
        tolerance: float,
    ) -> PmxIkResult: ...
