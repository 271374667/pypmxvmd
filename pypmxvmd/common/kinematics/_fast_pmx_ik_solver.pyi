from collections.abc import Callable

from pypmxvmd.common.kinematics.pmx_ik_solver import PmxIkResult
from pypmxvmd.common.kinematics.pmx_skeleton import PmxBoneSnapshot
from pypmxvmd.common.vmd.vmd_frame_codec import Quaternion, Vec3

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
