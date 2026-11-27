"""将各部位请求仲裁为同一份 VMD 编辑计划。"""

from collections import defaultdict
from collections.abc import Callable

from ..expressions.expression_profile import (
    ExpressionError,
    ExpressionProfile,
    MorphPose,
)
from ..expressions.expression_resolution import ExpressionResolution
from ..io.vmd_layout import VmdSection
from ..models.vmd import VmdMorphFrame
from ..vmd.vmd_document import VmdDocument
from ..vmd.vmd_edit_plan import VmdEditPlan
from ..vmd.vmd_edit_transaction import MorphKeySelection
from ..vmd.vmd_frame_codec import Quaternion, Vec3, VmdBoneTransform
from .morph_control_plan import (
    MorphControlBinding,
    MorphControlDiagnostic,
    MorphControlPolicy,
    _ControlRequests,
)


class MorphControlPlanner:
    """合并同帧请求、保护既有轨道并生成审阅报告。"""

    def __init__(
        self,
        requests: _ControlRequests,
        target: ExpressionProfile,
        policy: MorphControlPolicy,
    ) -> None:
        self._requests: _ControlRequests = requests
        self._target: ExpressionProfile = target
        self._policy: MorphControlPolicy = policy
        self.diagnostics: list[MorphControlDiagnostic] = list(requests.issues)
        self.bindings: list[MorphControlBinding] = []

    def build(self, source: VmdDocument, model_name: str | None) -> VmdEditPlan | None:
        """检查所有请求与源坐标后构建共享计划。"""
        morphs = self._morphs()
        bones = self._bones()
        if self._has_blocker():
            return None
        edit = source.edit()
        if model_name is not None:
            self._run(lambda: edit.rename_model(model_name), "model_name")
        for selection in self._requests.deletions:
            safe = self._without_protected(selection)
            if safe.keys or safe.names:
                self._run(
                    lambda safe=safe: edit.delete_morph_keys(safe), "delete_morph"
                )
        if self._policy.allow_partial:
            for morph in morphs:
                self._run(
                    lambda morph=morph: edit.set_morph_keys((morph,), mode="upsert"),
                    "morph_edit",
                )
            for bone in bones:
                self._run(
                    lambda bone=bone: edit.set_bone_transforms((bone,)), "bone_edit"
                )
        else:
            self._run(lambda: edit.set_morph_keys(morphs, mode="upsert"), "morph_edit")
            self._run(lambda: edit.set_bone_transforms(bones), "bone_edit")
        if self._has_blocker():
            return None
        try:
            return edit.plan()
        except ValueError as exc:
            self.diagnostics.append(MorphControlDiagnostic("vmd_plan", str(exc)))
            return None

    def _has_blocker(self) -> bool:
        return not self._policy.allow_partial and any(
            item.required for item in self.diagnostics
        )

    def _run(self, operation: Callable[[], object], code: str) -> None:
        try:
            operation()
        except ValueError as exc:
            self.diagnostics.append(MorphControlDiagnostic(code, str(exc)))

    def _morphs(self) -> tuple[VmdMorphFrame, ...]:
        weights: dict[tuple[str, int], float] = {}
        rejected: set[tuple[str, int]] = set()
        for request in self._requests.morphs:
            resolution = ExpressionResolution.resolve(
                request.pose,
                target=self._target,
                source=request.source_profile,
                policy=self._policy.expression,
            )
            for message in resolution.entries:
                if message.rule == "omitted":
                    self.diagnostics.append(
                        MorphControlDiagnostic("omitted", message.evidence, False)
                    )
            if resolution.pose is None:
                try:
                    resolution.require_pose()
                except ExpressionError as exc:
                    self.diagnostics.append(
                        MorphControlDiagnostic("expression_binding", str(exc))
                    )
                continue
            for name, weight in resolution.pose.weights.items():
                self.bindings.append(
                    MorphControlBinding(
                        VmdSection.MORPH,
                        name,
                        request.frame,
                        ("weight",),
                        request.label,
                    )
                )
                if self._protected(name, VmdSection.MORPH):
                    continue
                key = (name, request.frame)
                if key in weights:
                    try:
                        blended = ExpressionProfile.compose_morph_poses(
                            (
                                MorphPose({name: weights[key]}),
                                MorphPose({name: weight}),
                            ),
                            on_conflict=self._policy.expression.on_conflict,
                            overflow=self._policy.expression.overflow,
                        )
                    except ExpressionError as exc:
                        rejected.add(key)
                        self.diagnostics.append(
                            MorphControlDiagnostic(
                                "morph_conflict",
                                f"{name!r} 第 {request.frame} 帧冲突，{exc}",
                            )
                        )
                        continue
                    weight = blended.weights[name]
                weights[key] = weight

        by_frame: dict[int, dict[str, int | float]] = defaultdict(dict)
        for (name, frame), weight in weights.items():
            if (name, frame) not in rejected:
                by_frame[frame][name] = weight
        frames: list[VmdMorphFrame] = []
        for frame, values in by_frame.items():
            # 也校验由多个部位共同形成的 Group 与子项重叠。
            combined = ExpressionResolution.resolve(
                MorphPose(values), target=self._target
            )
            if combined.pose is None:
                self.diagnostics.extend(
                    MorphControlDiagnostic(
                        "morph_conflict", f"第 {frame} 帧，{issue.detail}"
                    )
                    for issue in combined.conflicts
                )
                continue
            frames.extend(ExpressionProfile.morph_pose_keys(combined.pose, frame))
        return tuple(
            sorted(frames, key=lambda frame: (frame.frame_number, frame.morph_name))
        )

    def _bones(self) -> tuple[VmdBoneTransform, ...]:
        positions: dict[tuple[str, int], Vec3] = {}
        rotations: dict[tuple[str, int], Quaternion] = {}
        rejected: set[tuple[str, int, str]] = set()
        for request in self._requests.bones:
            transform = request.transform
            name, frame = transform.bone_name, transform.frame_number
            fields = tuple(
                field
                for field, value in (
                    ("position", transform.position),
                    ("rotation_xyzw", transform.rotation_xyzw),
                )
                if value is not None
            )
            self.bindings.append(
                MorphControlBinding(VmdSection.BONE, name, frame, fields, request.label)
            )
            if self._protected(name, VmdSection.BONE):
                continue
            key = (name, frame)
            if transform.position is not None:
                if key in positions:
                    self._bone_conflict(name, frame, "position", rejected)
                positions[key] = transform.position
            if transform.rotation_xyzw is not None:
                if key in rotations:
                    self._bone_conflict(name, frame, "rotation_xyzw", rejected)
                rotations[key] = transform.rotation_xyzw
        for name, frame, field in rejected:
            if field == "position":
                positions.pop((name, frame), None)
            else:
                rotations.pop((name, frame), None)
        return tuple(
            VmdBoneTransform(
                name, frame, positions.get((name, frame)), rotations.get((name, frame))
            )
            for name, frame in dict.fromkeys((*positions, *rotations))
        )

    def _bone_conflict(
        self, name: str, frame: int, field: str, rejected: set[tuple[str, int, str]]
    ) -> None:
        if self._policy.bone_conflict == "error":
            rejected.add((name, frame, field))
            self.diagnostics.append(
                MorphControlDiagnostic(
                    "bone_conflict", f"骨骼 {name!r} 第 {frame} 帧的 {field} 有多个请求"
                )
            )

    def _protected(self, name: str, kind: VmdSection) -> bool:
        protected = (
            self._policy.protected_morph_tracks
            if kind is VmdSection.MORPH
            else self._policy.protected_bone_tracks
        )
        if name in protected:
            self.diagnostics.append(
                MorphControlDiagnostic(
                    "protected", f"按策略保留 {kind} 轨道 {name!r}", False
                )
            )
            return True
        return False

    def _without_protected(self, selection: MorphKeySelection) -> MorphKeySelection:
        keys = tuple(
            (name, frame)
            for name, frame in selection.keys
            if not self._protected(name, VmdSection.MORPH)
        )
        names = tuple(
            name
            for name in selection.names
            if not self._protected(name, VmdSection.MORPH)
        )
        return MorphKeySelection(keys, names, selection.frame_range)
