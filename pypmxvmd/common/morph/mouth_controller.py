"""处理张口、闭口与显式口形绑定。"""

from typing import Self

from ..expressions.expression_profile import MorphPose
from .morph_control_plan import _ControlRequests
from .morph_rig_profile import MorphRigProfile


class MouthController:
    """在共享请求中暂存嘴部关键帧，从指定绑定解析口形。"""

    def __init__(self, requests: _ControlRequests, rig: MorphRigProfile) -> None:
        self._requests: _ControlRequests = requests
        self._rig: MorphRigProfile = rig

    def set_open(self, amount: float, *, frame: int) -> Self:
        """按已校准的张口姿态缩放。"""
        factor = MorphPose.validate_weight(amount)
        pose = self._rig.mouth_open
        if pose is None:
            self._requests.missing("mouth_open_unbound", "模型缺少张口绑定")
        else:
            self._requests.morph(pose.scaled(factor), frame, "张口")
        return self

    def close(self, *, frame: int) -> Self:
        """对明确绑定的张口轨写零键，并使用可选的闭唇姿态。"""
        opened = self._rig.mouth_open
        closed = self._rig.mouth_closed
        if opened is None and closed is None:
            self._requests.missing("mouth_close_unbound", "模型缺少张口或闭唇绑定")
            return self
        weights: dict[str, float] = {}
        if opened is not None:
            weights.update(dict.fromkeys(opened.weights, 0.0))
        if closed is not None:
            weights.update(closed.weights)
        self._requests.morph(MorphPose(weights), frame, "闭口")
        return self

    def set_viseme(self, viseme: str, *, frame: int, strength: float = 1.0) -> Self:
        """按应用提供的标识使用明确绑定的口形。"""
        factor = MorphPose.validate_weight(strength)
        pose = dict(self._rig.visemes).get(viseme)
        if pose is None:
            self._requests.missing("viseme_unbound", f"模型缺少口形 {viseme!r} 的绑定")
        else:
            self._requests.morph(pose.scaled(factor), frame, f"口形 {viseme!r}")
        return self

    def set_morph_key(self, name: str, weight: float, *, frame: int) -> Self:
        """请求写入一个已命名的模型口部控制键。"""
        self._requests.morph(MorphPose({name: weight}), frame, "口部精确键")
        return self
