"""汇总来自各个面部部位的编辑意图和计划报告。"""

from dataclasses import dataclass
from typing import Literal

from ..expressions.expression_profile import (
    ExpressionError,
    ExpressionPreset,
    ExpressionProfile,
    MorphPose,
)
from ..expressions.expression_resolution import ExpressionFallbackPolicy
from ..io.vmd_codec import VmdCodec
from ..io.vmd_layout import VmdSection
from ..vmd.vmd_edit_plan import VmdEditPlan
from ..vmd.vmd_edit_transaction import MorphKeySelection
from ..vmd.vmd_frame_codec import VmdBoneTransform


@dataclass(frozen=True, slots=True)
class MorphControlDiagnostic:
    """标注能力缺口、冲突或已接受的显式省略。"""

    code: str
    detail: str
    required: bool = True


@dataclass(frozen=True, slots=True)
class MorphControlBinding:
    """把高层操作对应到实际写入的轨道、帧号和字段。"""

    section: VmdSection
    name: str
    frame: int
    fields: tuple[str, ...]
    source: str


@dataclass(frozen=True, slots=True)
class MorphControlCapabilities:
    """说明模型可以提供的部位能力和待校准候选。"""

    morph_names: tuple[str, ...]
    rotatable_bones: tuple[str, ...]
    translatable_bones: tuple[str, ...]
    bone_candidates: tuple[str, ...]
    inherited_from: tuple[tuple[str, str, float], ...] = ()
    issues: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class MorphControlPolicy:
    """选择同键策略、受保护轨道以及能否发布部分操作。"""

    expression: ExpressionFallbackPolicy = ExpressionFallbackPolicy()
    bone_conflict: Literal["error", "replace"] = "error"
    protected_morph_tracks: frozenset[str] = frozenset()
    protected_bone_tracks: frozenset[str] = frozenset()
    allow_partial: bool = False

    def __post_init__(self) -> None:
        """校验骨骼冲突策略并保存保护范围。"""
        if self.bone_conflict not in ("error", "replace"):
            raise ExpressionError(f"未知的骨骼冲突策略 {self.bone_conflict!r}")
        object.__setattr__(
            self, "protected_morph_tracks", frozenset(self.protected_morph_tracks)
        )
        object.__setattr__(
            self, "protected_bone_tracks", frozenset(self.protected_bone_tracks)
        )


@dataclass(frozen=True, slots=True)
class MorphControlPlan:
    """公开能力、候选操作、诊断与已验证的 VMD 编辑计划。"""

    capabilities: MorphControlCapabilities
    bindings: tuple[MorphControlBinding, ...]
    diagnostics: tuple[MorphControlDiagnostic, ...]
    edit_plan: VmdEditPlan | None

    @property
    def publishable(self) -> bool:
        """返回当前计划是否能发布。"""
        return self.edit_plan is not None

    def require_edit_plan(self) -> VmdEditPlan:
        """返回经过能力与冲突校验的 VMD 计划。"""
        if self.edit_plan is None:
            causes = "; ".join(
                issue.detail for issue in self.diagnostics if issue.required
            )
            raise ExpressionError(f"面部控制计划无法发布：{causes}")
        return self.edit_plan


@dataclass(frozen=True, slots=True)
class _MorphRequest:
    """记录一个部位对指定帧请求的姿态。"""

    pose: MorphPose | ExpressionPreset
    frame: int
    label: str
    source_profile: ExpressionProfile | None


@dataclass(frozen=True, slots=True)
class _BoneRequest:
    """记录一个部位请求的局部骨骼字段。"""

    transform: VmdBoneTransform
    label: str


class _ControlRequests:
    """由各分部位控制器共同持有的暂存状态。"""

    def __init__(self) -> None:
        self.morphs: list[_MorphRequest] = []
        self.bones: list[_BoneRequest] = []
        self.deletions: list[MorphKeySelection] = []
        self.issues: list[MorphControlDiagnostic] = []

    def morph(
        self,
        pose: MorphPose | ExpressionPreset,
        frame: int,
        label: str,
        source_profile: ExpressionProfile | None = None,
    ) -> None:
        """暂存尚未绑定的表情操作。"""
        VmdCodec.validate_frame(frame, context=label)
        self.morphs.append(_MorphRequest(pose, frame, label, source_profile))

    def bone(self, transform: VmdBoneTransform, label: str) -> None:
        """暂存完整校验过的局部骨骼变换。"""
        VmdCodec.validate_frame(transform.frame_number, context=label)
        self.bones.append(_BoneRequest(transform, label))

    def missing(self, code: str, detail: str) -> None:
        """登记一个待调用方补齐的必选能力。"""
        self.issues.append(MorphControlDiagnostic(code, detail))
