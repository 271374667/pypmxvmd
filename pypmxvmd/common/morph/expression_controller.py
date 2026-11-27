"""处理命名表情与指定位点的 Morph 编辑。"""

from dataclasses import replace
from typing import Self

from ..expressions.expression_profile import (
    ExpressionError,
    ExpressionProfile,
    MorphPose,
)
from ..vmd.vmd_edit_transaction import MorphKeySelection
from .morph_control_plan import _ControlRequests


class ExpressionController:
    """在共享请求中暂存表情姿态或明确的关键帧。"""

    def __init__(self, requests: _ControlRequests, profile: ExpressionProfile) -> None:
        self._requests: _ControlRequests = requests
        self._profile: ExpressionProfile = profile

    def set_named(self, name: str, *, frame: int, strength: float = 1.0) -> Self:
        """按目录原名、唯一检索名或明确预设写入姿态。"""
        factor = MorphPose.validate_weight(strength)
        for preset in self._profile.presets:
            if preset.name == name:
                self._requests.morph(
                    replace(preset, pose=preset.pose.scaled(factor)),
                    frame,
                    f"表情 {name!r}",
                    self._profile,
                )
                return self
        try:
            pose = self._profile.pose(name, strength=factor)
        except ExpressionError as exc:
            self._requests.missing("expression_unavailable", str(exc))
        else:
            self._requests.morph(pose, frame, f"表情 {name!r}", self._profile)
        return self

    def set_pose(self, pose: MorphPose, *, frame: int) -> Self:
        """在指定帧请求一个多轨姿态。"""
        self._requests.morph(pose, frame, "表情姿态")
        return self

    def set_morph_key(self, name: str, weight: float, *, frame: int) -> Self:
        """请求调节单个原名的 Morph 键。"""
        self._requests.morph(MorphPose({name: weight}), frame, "表情精确键")
        return self

    def delete_keys(self, selection: MorphKeySelection) -> Self:
        """请求删除明确选中的来源 Morph 键。"""
        self._requests.deletions.append(selection)
        return self
