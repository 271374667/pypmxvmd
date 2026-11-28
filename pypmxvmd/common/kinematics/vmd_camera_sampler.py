"""在给定时间映射下查询 VMD 相机的空间位姿。"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..io.vmd_layout import VmdSection
from ..vmd.vmd_document import VmdDocument
from ..vmd.vmd_frame_codec import Quaternion, Vec3, VmdCameraKey, VmdFrameCodec
from ..vmd.vmd_sampler import VmdSampler
from ..vmd.vmd_track_operations import VmdSelection
from .pmx_kinematics_math import PmxKinematicsMath as Math
from .pmx_pose_evaluator import PmxTransform


@dataclass(frozen=True, slots=True)
class VmdCameraPose:
    """保存相机位置、关注点、朝向和镜头状态。

    Note:
        四元数把本地 +Z 前向和 +Y 上向转换到结果空间。
        distance 保留 VMD 原符号。fov_degrees 保存格式中的视角。
    """

    source_frame: float
    position: Vec3
    focus: Vec3
    rotation: Quaternion
    forward: Vec3
    up: Vec3
    distance: float
    fov_degrees: int
    perspective: bool
    holding_cut: bool

    @classmethod
    def from_key(
        cls,
        key: VmdCameraKey,
        *,
        source_frame: float | None = None,
        scene_root: PmxTransform | None = None,
        holding_cut: bool = False,
    ) -> VmdCameraPose:
        """在 PMX 原生轴或调用方给定的场景坐标中解释一条记录。

        Note:
            采用 MMD Tools 相机基底换回原生轴后的旋转次序。
            依次应用负 Z、负 X、负 Y 欧拉角。保留距离符号。
        """
        VmdFrameCodec.validate_floats(key.rotation_radians, 3, "camera.rotation")
        VmdFrameCodec.validate_floats(key.position, 3, "camera.position")
        VmdFrameCodec.validate_floats((key.distance,), 1, "camera.distance")
        x, y, z = key.rotation_radians
        rotation = Math.multiply(
            Math.axis_angle((0, 1, 0), -y),
            Math.multiply(
                Math.axis_angle((1, 0, 0), -x), Math.axis_angle((0, 0, 1), -z)
            ),
        )
        focus = key.position
        if scene_root is not None:
            focus = Math.add(
                scene_root.translation, Math.rotate(scene_root.rotation, focus)
            )
            rotation = Math.multiply(scene_root.rotation, rotation)
        perspective = VmdCodec.camera_perspective(key.perspective_flag, 0)
        offset = Math.rotate(rotation, (0, 0, key.distance))
        forward_sign = -1 if not perspective and key.distance > 0 else 1
        return cls(
            float(key.frame_number) if source_frame is None else source_frame,
            Math.add(focus, offset),
            focus,
            rotation
            if forward_sign > 0
            else Math.multiply(rotation, (0.0, 1.0, 0.0, 0.0)),
            Math.rotate(rotation, (0, 0, forward_sign)),
            Math.rotate(rotation, (0, 1, 0)),
            key.distance,
            key.fov,
            perspective,
            holding_cut,
        )


class VmdCameraSampler:
    """独立采样内嵌或单独的 VMD Camera 段。"""

    def __init__(self, document: VmdDocument, *, cut_adjacent: bool = True) -> None:
        """预编译相机轨道和相邻帧切镜规则。"""
        self._sampler = VmdSampler(
            document, selection=VmdSelection((VmdSection.CAMERA,))
        )
        self._keys = tuple(
            sorted(document.read_camera_frames(), key=lambda key: key.frame_number)
        )
        self._times = tuple(key.frame_number for key in self._keys)
        self._cut_adjacent = cut_adjacent

    def sample(
        self,
        frame: float,
        *,
        frame_map: Callable[[float], float] | None = None,
        scene_root: PmxTransform | None = None,
    ) -> VmdCameraPose | None:
        """映射到来源帧并返回相机位姿。空轨返回 None。

        Args:
            frame: 调用方帧坐标。
            frame_map: 可选的调用方帧到 VMD 来源帧映射。
            scene_root: 可选的模型到场景空间变换。
        """
        source = frame if frame_map is None else frame_map(frame)
        if type(source) not in (int, float) or not 0 <= source <= VmdCodec.max_frame:
            raise VmdEncodingError(f"VMD 相机时间无效: {source!r}")
        sample = self._sampler.sample(source, output_frame=0).camera
        if sample is None:
            return None
        index = bisect_right(self._times, source)
        cut = (
            self._cut_adjacent
            and 0 < index < len(self._times)
            and self._times[index] - self._times[index - 1] == 1
            and source != self._times[index - 1]
        )
        return VmdCameraPose.from_key(
            self._keys[index - 1] if cut else sample,
            source_frame=float(source),
            scene_root=scene_root,
            holding_cut=cut,
        )
