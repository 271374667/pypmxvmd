"""提供基于 PMX 目标模型的 Morph 与眼球编辑门面。"""

from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from typing import Self

from ..expressions.expression_profile import ExpressionProfile, MorphPose
from ..expressions.pmx_expression_profile import (
    PmxExpressionProfile,
    PmxExpressionSource,
)
from ..expressions.tda_expression_profile import TdaExpressionProfile
from ..models.pmx import PmxModel
from ..pmx.document import PmxDocument
from ..vmd.vmd_document import VmdDocument
from ..vmd.vmd_edit_plan import VmdEditPlan
from ..vmd.vmd_frame_codec import Vec3
from .expression_controller import ExpressionController
from .eye_controller import EyeController
from .morph_control_plan import (
    MorphControlCapabilities,
    MorphControlDiagnostic,
    MorphControlPlan,
    MorphControlPolicy,
    _ControlRequests,
)
from .morph_control_planner import MorphControlPlanner
from .morph_rig_profile import (
    BlinkTiming,
    EyeSide,
    GazeReferencePose,
    GazeSpace,
    MorphRigProfile,
)
from .mouth_controller import MouthController


@dataclass(frozen=True, slots=True)
class MorphControlPose:
    """在同一帧提供可选的视线、眼皮、表情与嘴部姿态。"""

    gaze_target: Vec3 | None = None
    gaze_space: GazeSpace = "head_local"
    reference_pose: GazeReferencePose | None = None
    left_lid: float | None = None
    right_lid: float | None = None
    expression: str | MorphPose | None = None
    expression_strength: float = 1.0
    mouth_open: float | None = None
    viseme: str | None = None
    viseme_strength: float = 1.0


class MorphController:
    """将同一模型上的眼部、表情和口型请求合并写出。"""

    def __init__(
        self,
        document: PmxDocument | PmxModel,
        rig: MorphRigProfile | None,
        expressions: ExpressionProfile | None,
    ) -> None:
        original = document.model if isinstance(document, PmxDocument) else document
        path = document.source_path if isinstance(document, PmxDocument) else None
        digest = (
            sha256(document.source_bytes).hexdigest()
            if isinstance(document, PmxDocument)
            else None
        )
        target = PmxExpressionProfile.from_pmx(document)
        tda = MorphRigProfile.tda_v4x()
        if rig is None:
            rig = tda if digest == tda.source_sha256 else MorphRigProfile()
        if expressions is None:
            expressions = (
                TdaExpressionProfile.get_expression_profile(
                    TdaExpressionProfile.profile_id
                )
                if digest == tda.source_sha256
                else target
            )
        self._model: PmxModel = original
        self._pmx_path: Path | None = path
        self._digest: str | None = digest
        self._target: ExpressionProfile = target
        self._rig: MorphRigProfile = rig
        self._snapshot = rig._bind(original, digest)
        eyes, issues = self._snapshot
        self._requests: _ControlRequests = _ControlRequests()
        self._eyes: EyeController = EyeController(self._requests, rig, eyes)
        self._expressions: ExpressionController = ExpressionController(
            self._requests, expressions
        )
        self._mouth: MouthController = MouthController(self._requests, rig)
        self._capabilities: MorphControlCapabilities = MorphControlCapabilities(
            tuple(
                entry.name_jp
                for entry in target.entries
                if entry.vmd_encodable and len(target.exact(entry.name_jp)) == 1
            ),
            tuple(name for name, bone in eyes.items() if bone.rotateable),
            tuple(name for name, bone in eyes.items() if bone.translateable),
            tuple(
                bone.name_jp
                for bone in original.bones
                if "目" in bone.name_jp or "eye" in bone.name_jp.casefold()
            ),
            tuple(
                (name, *bone.inherited)
                for name, bone in eyes.items()
                if bone.inherited is not None
            ),
            issues,
        )

    @classmethod
    def from_pmx(
        cls,
        source: PmxExpressionSource,
        *,
        rig: MorphRigProfile | None = None,
        expressions: ExpressionProfile | None = None,
    ) -> Self:
        """从严格 PMX、来源文档或内存模型构建绑定。"""
        if isinstance(source, (str, Path)):
            source = PmxDocument.from_file(source)
        return cls(source, rig, expressions)

    @property
    def eyes(self) -> EyeController:
        """返回共享的眼球和眼皮控制器。"""
        return self._eyes

    @property
    def expressions(self) -> ExpressionController:
        """返回共享的表情控制器。"""
        return self._expressions

    @property
    def mouth(self) -> MouthController:
        """返回共享的口部控制器。"""
        return self._mouth

    def look_at(
        self,
        target: Vec3,
        *,
        frame: int,
        space: GazeSpace = "head_local",
        reference_pose: GazeReferencePose | None = None,
    ) -> Self:
        """在绑定的眼球骨骼上请求经校准的视线。"""
        self.eyes.look_at(
            target, frame=frame, space=space, reference_pose=reference_pose
        )
        return self

    def blink(
        self, start_frame: int, *, timing: BlinkTiming, side: EyeSide = "both"
    ) -> Self:
        """请求指定侧别的眨眼动作。"""
        self.eyes.blink(start_frame, timing=timing, side=side)
        return self

    def set_expression(self, name: str, *, frame: int, strength: float = 1.0) -> Self:
        """应用一个表情原名或注册的指名姿态。"""
        self.expressions.set_named(name, frame=frame, strength=strength)
        return self

    def set_mouth_open(self, amount: float, *, frame: int) -> Self:
        """写入调用方指定的张口程度。"""
        self.mouth.set_open(amount, frame=frame)
        return self

    def close_mouth(self, *, frame: int) -> Self:
        """写入明确的张口释放键和可选闭唇姿态。"""
        self.mouth.close(frame=frame)
        return self

    def set_pose(self, pose: MorphControlPose, *, frame: int) -> Self:
        """在同一帧应用已提供的部位输入。"""
        if pose.gaze_target is not None:
            self.look_at(
                pose.gaze_target,
                frame=frame,
                space=pose.gaze_space,
                reference_pose=pose.reference_pose,
            )
        if pose.left_lid is not None or pose.right_lid is not None:
            self.eyes.set_lid_closure(
                frame=frame, left=pose.left_lid, right=pose.right_lid
            )
        if isinstance(pose.expression, str):
            self.set_expression(
                pose.expression, frame=frame, strength=pose.expression_strength
            )
        elif pose.expression is not None:
            self.expressions.set_pose(
                pose.expression.scaled(pose.expression_strength), frame=frame
            )
        if pose.mouth_open is not None:
            self.set_mouth_open(pose.mouth_open, frame=frame)
        if pose.viseme is not None:
            self.mouth.set_viseme(
                pose.viseme, frame=frame, strength=pose.viseme_strength
            )
        return self

    def plan(
        self,
        source: VmdDocument | None = None,
        *,
        model_name: str | None = None,
        policy: MorphControlPolicy | None = None,
    ) -> MorphControlPlan:
        """生成可审阅、可在新路径发布的共享编辑计划。"""
        planner = MorphControlPlanner(
            self._requests, self._target, policy or MorphControlPolicy()
        )
        try:
            self._check_model()
        except (OSError, ValueError) as exc:
            planner.diagnostics.append(MorphControlDiagnostic("pmx_stale", str(exc)))
            edit = None
        else:
            edit = planner.build(
                VmdDocument.empty() if source is None else source, model_name
            )
            if (
                edit is not None
                and self._pmx_path is not None
                and self._digest is not None
            ):
                edit = edit._with_dependency(self._pmx_path, self._digest)
        return MorphControlPlan(
            self._capabilities,
            tuple(planner.bindings),
            tuple(planner.diagnostics),
            edit,
        )

    def _check_model(self) -> None:
        if self._pmx_path is not None and self._digest is not None:
            VmdEditPlan._verify_path(self._pmx_path, self._digest)
        catalog = PmxExpressionProfile.from_pmx(self._model)
        if (
            catalog.fingerprint != self._target.fingerprint
            or self._rig._bind(self._model, self._digest) != self._snapshot
        ):
            raise ValueError("面部控制绑定的 PMX 目录或骨骼已改变")
