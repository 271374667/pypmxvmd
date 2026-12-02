#!/usr/bin/env python3
"""
PyPMXVMD - Python MikuMikuDance 文件解析器

用于解析和修改 MikuMikuDance (MMD) 文件的 Python 库:
- VMD (Vocaloid Motion Data) - 动作与动画数据
- PMX (PolygonMoviemaker eXtended) - 3D 模型数据
- VPD (Vocaloid Pose Data) - 姿势/帧数据

Usage:
    import pypmxvmd

    # 解析 VMD 动作文件
    motion = pypmxvmd.load_vmd("motion.vmd")
    pypmxvmd.save_vmd(motion, "modified_motion.vmd")

    # 解析 PMX 模型文件
    model = pypmxvmd.load_pmx("model.pmx")
    pypmxvmd.save_pmx(model, "modified_model.pmx")

    # 解析 VPD 姿势文件
    pose = pypmxvmd.load_vpd("pose.vpd")
    pypmxvmd.save_vpd(pose, "modified_pose.vpd")
"""

from pathlib import Path
from typing import Literal, overload

from .common.expressions.expression_profile import (
    ExpressionDiagnostic,
    ExpressionError,
    ExpressionPreset,
    ExpressionProfile,
    MorphCatalogEntry,
    MorphDisplayLocation,
    MorphPose,
    MorphReference,
)
from .common.expressions.expression_profile_io import ExpressionProfileIO
from .common.expressions.expression_resolution import (
    ExpressionFallbackPolicy,
    ExpressionMapping,
    ExpressionMappingEntry,
    ExpressionResolution,
    ExpressionResolutionEntry,
    ExpressionTarget,
)
from .common.expressions.pmx_expression_profile import (
    ExpressionProfileReport,
    PmxExpressionProfile,
)
from .common.expressions.tda_expression_profile import TdaExpressionProfile
from .common.io.vmd_codec import VmdEncodingError, VmdFormatError
from .common.kinematics import (
    PmxBonePose,
    PmxBoneSnapshot,
    PmxDependencyReport,
    PmxEyeAim,
    PmxEyeAimOptions,
    PmxEyeAimResult,
    PmxIkLinkSnapshot,
    PmxIkResult,
    PmxKinematicsError,
    PmxMorphDependencies,
    PmxMorphDependencyReport,
    PmxMorphPath,
    PmxPoseDiagnostic,
    PmxPoseEvaluator,
    PmxPoseInput,
    PmxPoseOptions,
    PmxPoseResult,
    PmxSkeleton,
    PmxTransform,
    VmdBindingDiagnostic,
    VmdBindingReport,
    VmdBindingTrack,
    VmdCameraPose,
    VmdCameraSampler,
    VmdPoseBinding,
    VmdPoseBindingOptions,
)
from .common.models.pmx import PmxModel

# 导入模型用于类型提示
from .common.models.vmd import VmdMotion
from .common.models.vpd import VpdPose
from .common.morph.expression_controller import ExpressionController
from .common.morph.eye_controller import EyeController
from .common.morph.morph_control_plan import (
    MorphControlBinding,
    MorphControlCapabilities,
    MorphControlDiagnostic,
    MorphControlPlan,
    MorphControlPolicy,
)
from .common.morph.morph_controller import MorphController, MorphControlPose
from .common.morph.morph_rig_profile import (
    BlinkTiming,
    EyeBoneBinding,
    EyeSide,
    GazeReferencePose,
    GazeSpace,
    MorphRigProfile,
)
from .common.morph.mouth_controller import MouthController
from .common.parsers.pmx_parser import PmxParser

# 导入解析器
from .common.parsers.vmd_parser import VmdParser
from .common.parsers.vpd_parser import VpdParser

# PMX 完整性契约
from .common.pmx import (
    DEFAULT_LEGACY_FIELD_PATTERNS,
    DEFAULT_MATERIAL_BATCH_TARGET,
    UINT16_VERTEX_LIMIT,
    IncompletePmxError,
    IncompletePmxWriterError,
    LegacyPatchAudit,
    LegacyPatchEngineAudit,
    LegacyPatchInput,
    LegacyPatchProvider,
    LegacyPatchRecord,
    LegacyPatchWriteMode,
    LegacyPatchWriteResult,
    MaterialVertexBatch,
    MaterialVertexLimitRepairResult,
    MaterialVertexLimitReport,
    MaterialVertexPreconditionError,
    MaterialVertexSplit,
    MaterialVertexUsage,
    PmxAssemblyError,
    PmxAssemblyResult,
    PmxBakeResult,
    PmxBoneBinding,
    PmxBoneCandidate,
    PmxBoneEditError,
    PmxBoneReference,
    PmxBoneSuggestion,
    PmxCapabilities,
    PmxCapabilityError,
    PmxComparison,
    PmxComparisonError,
    PmxCoordinateTransform,
    PmxDependencyGraph,
    PmxDiagnostic,
    PmxDocument,
    PmxEvidence,
    PmxFaceEditError,
    PmxFieldSpan,
    PmxFrameEditError,
    PmxIkChainDiagnostic,
    PmxIkLinkDiagnostic,
    PmxIkSwitchDiagnostic,
    PmxInputSnapshot,
    PmxInspection,
    PmxInspectionError,
    PmxInspectionLimits,
    PmxJointEditError,
    PmxLegacyPatchAdapter,
    PmxMaterialEditError,
    PmxMorphEditError,
    PmxMorphEvaluation,
    PmxMorphState,
    PmxMotionDiagnosticConfig,
    PmxMotionDiagnosticReport,
    PmxMotionDisplayDiagnostic,
    PmxMotionFinding,
    PmxMotionNameMapping,
    PmxMotionNameMappingEntry,
    PmxMotionRepairAppliedEdit,
    PmxMotionRepairApplyRequest,
    PmxMotionRepairApplyResult,
    PmxMotionRepairCandidate,
    PmxMotionRepairConfig,
    PmxMotionRepairEdit,
    PmxMotionRepairEditOverride,
    PmxMotionRepairEvidence,
    PmxMotionRepairNameMapping,
    PmxMotionRepairPlan,
    PmxMotionRepairPrecondition,
    PmxMotionRepairSelection,
    PmxMotionRepairSelectionRequest,
    PmxMotionRepairSourceGuard,
    PmxMotionSource,
    PmxMotionTrackDiagnostic,
    PmxOperationCandidate,
    PmxOperationCandidateEdit,
    PmxOperationCandidateEditOverride,
    PmxOperationChoiceRequirement,
    PmxOperationPlan,
    PmxOperationPrecondition,
    PmxOperationPreflight,
    PmxOperationSelection,
    PmxOperationSelectionRequest,
    PmxOperationSourceGuard,
    PmxOperationVariantPreflight,
    PmxParseReport,
    PmxParseResult,
    PmxPartResult,
    PmxPartSelection,
    PmxPatchError,
    PmxPlanApproval,
    PmxPlanError,
    PmxPlanStaleError,
    PmxQueryError,
    PmxQueryResult,
    PmxRemovalPolicy,
    PmxResourceCandidate,
    PmxResourcePolicy,
    PmxResourceRef,
    PmxRigidBodyEditError,
    PmxRootMotionDiagnostic,
    PmxRootTrackDiagnostic,
    PmxSurfaceFitConfig,
    PmxTransactionError,
    PmxValidationError,
    PmxVariantBuilder,
    PmxVariantBuildResult,
    PmxVariantResult,
    PmxVariantSpec,
    PmxVertexEditError,
    PmxWorkspace,
    PmxWorkspaceError,
    PmxWorkspaceSnapshot,
    SemanticPatch,
    UnsupportedPmxFeatureError,
    adapt_legacy_patches,
    analyze_part,
    apply_plan,
    apply_pmx_motion_repairs,
    assemble_part,
    bake_morph_state,
    bake_or_preserve,
    bind_part_to_target,
    compare_pmx_models,
    detect_material_vertex_limit_issues,
    diagnose_pmx_motion,
    dual_write_legacy_patches,
    edit_pmx_motion_repair_candidate,
    edit_pmx_operation_candidate,
    evaluate_morph_state,
    explain_pmx_dependencies,
    extract_part,
    find_pmx_resources,
    fit_part_to_surface,
    get_pmx_capabilities,
    inspect_pmx,
    make_legacy_bone_parent_patch,
    plan_pmx_operation,
    preflight_pmx_operation,
    preview_morph_state,
    propose_pmx_motion_repairs,
    repair_material_vertex_limits,
    select_pmx_motion_repairs,
    select_pmx_operation_candidates,
    semantic_patch,
    suggest_bone_bindings,
    verify_legacy_patch_engines,
    weighted_bone_rest_pose,
    who_references,
    write_legacy_patches,
)
from .common.pmx.editing import (
    PmxBoneEditor,
    PmxBoneEditResult,
    PmxFaceEditor,
    PmxFaceEditResult,
    PmxFrameEditor,
    PmxFrameEditResult,
    PmxJointEditor,
    PmxJointEditResult,
    PmxMaterialEditor,
    PmxMaterialEditResult,
    PmxMorphEditor,
    PmxMorphEditResult,
    PmxRigidBodyEditor,
    PmxRigidBodyEditResult,
    PmxVertexEditor,
    PmxVertexEditResult,
    edit_pmx_bones,
    edit_pmx_faces,
    edit_pmx_frames,
    edit_pmx_joints,
    edit_pmx_materials,
    edit_pmx_morphs,
    edit_pmx_rigid_bodies,
    edit_pmx_vertices,
    ik_link,
)
from .common.pmx.transaction import (
    AddedBoneRef,
    AddedJointRef,
    AddedRigidBodyRef,
    ExistingIndex,
    PhysicsBodySpec,
    PhysicsBoneRequest,
    PhysicsComponentResult,
    PhysicsComponentSpec,
    PhysicsJointSpec,
    PhysicsWeightOperation,
    PmxEditTransaction,
    PmxExistingIndex,
    PmxIndexMap,
    PmxTemporaryRef,
    PmxTransactionResult,
    PmxWeightEdit,
    TemporaryRef,
    edit_pmx,
    validate_physics_component,
)
from .common.vmd.vmd_document import (
    VmdDiagnostic,
    VmdDocument,
    VmdReadOptions,
    VmdSection,
    VmdSectionInfo,
)
from .common.vmd.vmd_edit_plan import (
    VmdEditConflictError,
    VmdEditPlan,
    VmdEditResult,
    VmdEditSummary,
    VmdOutputConflictError,
    VmdSourceChangedError,
)
from .common.vmd.vmd_edit_transaction import (
    MorphKeySelection,
    VmdEditTransaction,
)
from .common.vmd.vmd_frame_codec import (
    VmdBoneKey,
    VmdBoneTransform,
    VmdCameraKey,
    VmdIkKey,
    VmdIkToggle,
    VmdLightKey,
    VmdShadowKey,
)
from .common.vmd.vmd_sampler import VmdSample, VmdSampler
from .common.vmd.vmd_track_operations import (
    VmdSelection,
    VmdTrackInfo,
    VmdTrackOperations,
)

__version__ = "2.10.0"
__author__ = "PythonImporter"
__description__ = "Python MikuMikuDance File Parser"

# 复用解析器实例以提升效率
_vmd_parser = VmdParser()
_pmx_parser = PmxParser()
_vpd_parser = VpdParser()

load_vmd_document = VmdDocument.from_file
parse_vmd_document = VmdDocument.from_bytes
apply_vmd_edit = VmdEditPlan.apply
replace_vmd_morphs = VmdEditTransaction.replace_vmd_morphs
list_expression_profiles = TdaExpressionProfile.list_expression_profiles
get_expression_profile = TdaExpressionProfile.get_expression_profile
expression_profile_from_pmx = PmxExpressionProfile.from_pmx
validate_expression_profile = PmxExpressionProfile.validate
compose_morph_poses = ExpressionProfile.compose_morph_poses
morph_pose_keys = ExpressionProfile.morph_pose_keys
load_expression_profile = ExpressionProfileIO.load
save_expression_profile = ExpressionProfileIO.save
resolve_expression_pose = ExpressionResolution.resolve
remap_expression_tracks = ExpressionResolution.remap_tracks
index_vmd_tracks = VmdTrackOperations.index
select_vmd_frames = VmdTrackOperations.select
shift_vmd_frames = VmdTrackOperations.shift
clip_vmd = VmdTrackOperations.clip
remap_vmd_tracks = VmdTrackOperations.remap
merge_vmd_tracks = VmdTrackOperations.merge
retime_vmd = VmdTrackOperations.retime


def load_vmd(file_path: str | Path, more_info: bool = False) -> VmdMotion:
    """
    加载 VMD 动作文件。

    Args:
        file_path: VMD 文件路径
        more_info: 是否包含额外的解析信息

    Returns:
        VmdMotion 对象

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式无效
    """
    return _vmd_parser.parse_file(file_path, more_info=more_info)


def save_vmd(motion: VmdMotion, file_path: str | Path) -> None:
    """
    将 VMD 动作保存到文件。

    Args:
        motion: 要保存的 VmdMotion 对象
        file_path: 输出文件路径

    Raises:
        ValueError: 动作数据无效
        IOError: 文件无法写入
    """
    _vmd_parser.write_file(motion, file_path)


@overload
def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: Literal["strict"] = "strict",
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: Literal[True],
) -> PmxDocument: ...


@overload
def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: Literal["document"],
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: bool = False,
) -> PmxDocument: ...


@overload
def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: Literal["strict"] = "strict",
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: Literal[False] = False,
) -> PmxModel: ...


@overload
def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: Literal["partial"],
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: bool = False,
) -> PmxParseResult: ...


@overload
def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: str,
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: bool = False,
) -> PmxDocument | PmxModel | PmxParseResult: ...


def load_pmx(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: str = "strict",
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: bool = False,
) -> PmxDocument | PmxModel | PmxParseResult:
    """
    加载 PMX 模型文件。

    Args:
        file_path: PMX 文件路径
        more_info: 是否包含额外的解析信息
        mode: ``strict`` 返回 PmxModel, ``partial`` 返回 PmxParseResult;
            ``document`` 返回带有源数据的 PmxDocument
        implementation: ``auto``、``python``、``fast`` 或 ``cython``
        strict_eof: strict 模式默认为 True, partial 模式默认为 False
        track_spans: 在 strict 模式下, 返回带字段跨度的 PmxDocument

    Returns:
        PmxModel, 或在 partial 模式下返回明确的 PmxParseResult

    Raises:
        FileNotFoundError: 文件不存在
        IncompletePmxError: 要求严格 EOF 但未到达文件末尾
        ValueError: mode、implementation 或文件格式无效
    """
    if not isinstance(mode, str):
        raise ValueError("PMX read mode must be a string")  # noqa: TRY004
    if strict_eof is not None and type(strict_eof) is not bool:
        raise ValueError("strict_eof must be a bool or None")
    if type(track_spans) is not bool:
        raise ValueError("track_spans must be a bool")
    selected = mode.lower()
    if selected == "document":
        if strict_eof is False:
            raise ValueError("document PMX mode requires strict_eof=True")
        return load_pmx_document(
            file_path,
            more_info,
            implementation=implementation,
            track_spans=True,
        )
    if selected == "strict":
        if strict_eof is False:
            raise ValueError(
                "strict PMX mode requires strict_eof=True; use mode='partial' "
                "for diagnostic incomplete results"
            )
        if track_spans:
            return load_pmx_document(
                file_path,
                more_info,
                implementation=implementation,
                track_spans=True,
            )
        return _pmx_parser.parse_file(
            file_path,
            more_info=more_info,
            implementation=implementation,
            strict_eof=True,
            track_spans=track_spans,
        )
    if selected == "partial":
        result = _pmx_parser.parse_file_partial(
            file_path,
            more_info=more_info,
            implementation=implementation,
            track_spans=track_spans,
        )
        if strict_eof is True and not result.report.is_complete:
            raise IncompletePmxError(result.report)
        return result
    raise ValueError(
        f"Unknown PMX read mode: {mode!r}; expected strict, partial, or document"
    )


def load_pmx_partial(
    file_path: str | Path,
    more_info: bool = False,
    implementation: str = "auto",
    *,
    track_spans: bool = False,
) -> PmxParseResult:
    """使用指定的实现加载 PMX, 并返回完整性证据。

    结果中包含一个 :class:`PmxParseReport`, 描述已加载的区段、
    字节偏移以及缺失的必需区段。受支持的 PMX 2.0/2.1 结果可以是完整的;
    格式错误或未知的记录则明确标记为不完整。
    该诊断 API 返回的不完整模型会被规范写入器拒绝,
    并不代表可以使用高层 PMX 编辑功能。
    """
    return _pmx_parser.parse_file_partial(
        file_path,
        more_info=more_info,
        implementation=implementation,
        track_spans=track_spans,
    )


def load_pmx_document(
    file_path: str | Path,
    more_info: bool = False,
    *,
    implementation: str = "auto",
    track_spans: bool = True,
) -> PmxDocument:
    """加载包含源字段跨度的完整 PMX 2.0/2.1 快照。"""
    if type(track_spans) is not bool:
        raise ValueError("track_spans must be a bool")
    if not track_spans:
        raise ValueError("PmxDocument requires track_spans=True")
    return PmxDocument.from_file(
        file_path,
        more_info=more_info,
        implementation=implementation,
    )


def write_pmx(
    model: PmxModel | PmxDocument,
    file_path: str | Path,
    *,
    mode: str = "canonical",
) -> None:
    """通过显式的 fail-closed 模式校验并写入 PMX。"""
    _pmx_parser.write_file(model, file_path, mode=mode)


def save_pmx(
    model: PmxModel | PmxDocument,
    file_path: str | Path,
    *,
    mode: str = "canonical",
) -> None:
    """
    校验并以原子方式保存规范的 PMX 2.0/2.1 模型。

    Args:
        model: 要保存的 PmxModel 对象
        file_path: 输出文件路径
        mode: PmxModel 使用 ``canonical``, PmxDocument 使用 ``lossless_patch``

    Raises:
        PmxValidationError: 模型无效、不完整或不受支持
        IOError: 文件无法写入
    """
    write_pmx(model, file_path, mode=mode)


def load_vpd(file_path: str | Path, more_info: bool = False) -> VpdPose:
    """
    加载 VPD 姿势文件。

    Args:
        file_path: VPD 文件路径
        more_info: 是否包含额外的解析信息

    Returns:
        VpdPose 对象

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式无效
    """
    return _vpd_parser.parse_file(file_path, more_info=more_info)


def save_vpd(pose: VpdPose, file_path: str | Path) -> None:
    """
    将 VPD 姿势保存到文件。

    Args:
        pose: 要保存的 VpdPose 对象
        file_path: 输出文件路径

    Raises:
        ValueError: 姿势数据无效
        IOError: 文件无法写入
    """
    _vpd_parser.write_file(pose, file_path)


# 用于自动检测的便捷函数
def load(
    file_path: str | Path,
    more_info: bool = False,
    *,
    mode: str | None = None,
    implementation: str = "auto",
    strict_eof: bool | None = None,
    track_spans: bool = False,
) -> VmdMotion | PmxDocument | PmxModel | PmxParseResult | VpdPose:
    """
    自动检测文件类型并加载相应格式。

    Args:
        file_path: 文件路径
        more_info: 是否包含额外的解析信息
        mode: PMX 读取模式; VMD/VPD 请省略
        implementation: PMX 解析器实现
        strict_eof: PMX EOF 策略
        track_spans: PMX strict 读取时返回带源数据的 PMX 文档

    Returns:
        VmdMotion、PmxModel 或 VpdPose 对象

    Raises:
        ValueError: 无法确定文件类型或文件类型不受支持
    """
    path = Path(file_path)
    suffix = path.suffix.lower()

    pmx_options_used = (
        mode is not None
        or implementation != "auto"
        or strict_eof is not None
        or track_spans
    )
    if suffix == ".vmd":
        if pmx_options_used:
            raise ValueError("PMX mode options cannot be used when loading VMD")
        return load_vmd(file_path, more_info)
    if suffix == ".pmx":
        return load_pmx(
            file_path,
            more_info,
            mode="strict" if mode is None else mode,
            implementation=implementation,
            strict_eof=strict_eof,
            track_spans=track_spans,
        )
    if suffix == ".vpd":
        if pmx_options_used:
            raise ValueError("PMX mode options cannot be used when loading VPD")
        return load_vpd(file_path, more_info)
    raise ValueError(f"Unsupported file type: {suffix}")


def save(
    data: VmdMotion | PmxDocument | PmxModel | VpdPose,
    file_path: str | Path,
    *,
    mode: str | None = None,
) -> None:
    """
    自动检测数据类型并以相应格式保存。

    Args:
        data: VmdMotion、PmxModel 或 VpdPose 对象
        file_path: 输出文件路径
        mode: PMX 写入模式; VMD/VPD 请省略

    Raises:
        ValueError: 数据类型不受支持
    """
    if isinstance(data, VmdMotion):
        if mode is not None:
            raise ValueError("PMX write mode cannot be used when saving VMD")
        save_vmd(data, file_path)
    elif isinstance(data, PmxDocument):
        save_pmx(data, file_path, mode="lossless_patch" if mode is None else mode)
    elif isinstance(data, PmxModel):
        save_pmx(data, file_path, mode="canonical" if mode is None else mode)
    elif isinstance(data, VpdPose):
        if mode is not None:
            raise ValueError("PMX write mode cannot be used when saving VPD")
        save_vpd(data, file_path)
    else:
        raise ValueError(f"Unsupported data type: {type(data)}")  # noqa: TRY004


# ===== 文本解析和导出功能 =====


def load_vmd_text(file_path: str | Path, more_info: bool = False) -> VmdMotion:
    """
    从文本格式加载 VMD 动作文件。

    Args:
        file_path: VMD 文本文件路径
        more_info: 是否包含额外的解析信息

    Returns:
        VmdMotion 对象

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式无效
    """
    return _vmd_parser.parse_text_file(file_path, more_info=more_info)


def save_vmd_text(motion: VmdMotion, file_path: str | Path) -> None:
    """
    将 VMD 动作保存到文本文件。

    Args:
        motion: 要保存的 VmdMotion 对象
        file_path: 输出文本文件路径

    Raises:
        ValueError: 动作数据无效
        IOError: 文件无法写入
    """
    _vmd_parser.write_text_file(motion, file_path)


def load_pmx_text(file_path: str | Path, more_info: bool = False) -> PmxModel:
    """
    从文本格式加载 PMX 模型文件。

    Args:
        file_path: PMX 文本文件路径
        more_info: 是否包含额外的解析信息

    Returns:
        PmxModel 对象

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式无效
    """
    return _pmx_parser.parse_text_file(file_path, more_info=more_info)


def save_pmx_text(model: PmxModel, file_path: str | Path) -> None:
    """
    将 PMX 模型保存到文本文件。

    Args:
        model: 要保存的 PmxModel 对象
        file_path: 输出文本文件路径

    Raises:
        ValueError: 模型数据无效
        IOError: 文件无法写入
    """
    _pmx_parser.write_text_file(model, file_path)


def load_vpd_text(file_path: str | Path, more_info: bool = False) -> VpdPose:
    """
    从结构化文本格式加载 VPD 姿势文件。

    Args:
        file_path: VPD 文本文件路径(可以是原始 VPD 或结构化文本)
        more_info: 是否包含额外的解析信息

    Returns:
        VpdPose 对象

    Raises:
        FileNotFoundError: 文件不存在
        ValueError: 文件格式无效
    """
    return _vpd_parser.parse_text_file(file_path, more_info=more_info)


def save_vpd_text(pose: VpdPose, file_path: str | Path) -> None:
    """
    将 VPD 姿势保存到结构化文本文件。

    Args:
        pose: 要保存的 VpdPose 对象
        file_path: 输出文本文件路径

    Raises:
        ValueError: 姿势数据无效
        IOError: 文件无法写入
    """
    _vpd_parser.write_text_file(pose, file_path)


def load_text(file_path: str | Path, more_info: bool = False):
    """
    自动检测文本文件类型并加载相应格式。

    Args:
        file_path: 文本文件路径
        more_info: 是否包含额外的解析信息

    Returns:
        VmdMotion、PmxModel 或 VpdPose 对象

    Raises:
        ValueError: 无法确定文件类型或文件类型不受支持
    """
    path = Path(file_path)

    # 尝试通过读取前几行来检测格式
    try:
        with path.open(encoding="utf-8") as f:
            first_lines = [f.readline().strip() for _ in range(3)]
    except UnicodeDecodeError:
        # 对 VPD 文件尝试使用 shift_jis 编码
        with path.open(encoding="shift_jis") as f:
            first_lines = [f.readline().strip() for _ in range(3)]

    # 检查文件格式标识
    if any("version:" in line for line in first_lines):
        if any(
            "boneframe_ct:" in line or "morphframe_ct:" in line for line in first_lines
        ):
            return load_vmd_text(file_path, more_info)
        if any("vertex_count:" in line for line in first_lines):
            return load_pmx_text(file_path, more_info)
    elif first_lines[0] == "Vocaloid Pose Data file" or any(
        "model_name:" in line for line in first_lines
    ):
        return load_vpd_text(file_path, more_info)

    # 回退到使用文件扩展名判断
    suffix = path.suffix.lower()
    if suffix == ".txt":
        # 先尝试 VMD 文本格式(最常见)
        try:
            return load_vmd_text(file_path, more_info)
        except ValueError:
            try:
                return load_pmx_text(file_path, more_info)
            except ValueError:
                return load_vpd_text(file_path, more_info)
    else:
        raise ValueError(f"Cannot determine text file format for: {file_path}")


def save_text(data, file_path: str | Path) -> None:
    """
    自动检测数据类型并以相应的文本格式保存。

    Args:
        data: VmdMotion、PmxModel 或 VpdPose 对象
        file_path: 输出文本文件路径

    Raises:
        ValueError: 数据类型不受支持
    """
    if isinstance(data, VmdMotion):
        save_vmd_text(data, file_path)
    elif isinstance(data, PmxModel):
        save_pmx_text(data, file_path)
    elif isinstance(data, VpdPose):
        save_vpd_text(data, file_path)
    else:
        raise ValueError(f"Unsupported data type: {type(data)}")  # noqa: TRY004


# 导出公共 API: 按功能分组维护, 不按字母序排序
__all__ = [  # noqa: RUF022
    # 版本信息
    "__version__",
    "__author__",
    "__description__",
    "PmxBonePose",
    "PmxBoneSnapshot",
    "PmxDependencyReport",
    "PmxEyeAim",
    "PmxEyeAimOptions",
    "PmxEyeAimResult",
    "PmxIkLinkSnapshot",
    "PmxIkResult",
    "PmxKinematicsError",
    "PmxMorphDependencies",
    "PmxMorphDependencyReport",
    "PmxMorphPath",
    "PmxPoseDiagnostic",
    "PmxPoseEvaluator",
    "PmxPoseInput",
    "PmxPoseOptions",
    "PmxPoseResult",
    "PmxSkeleton",
    "PmxTransform",
    "VmdBindingDiagnostic",
    "VmdBindingReport",
    "VmdBindingTrack",
    "VmdCameraPose",
    "VmdCameraSampler",
    "VmdPoseBinding",
    "VmdPoseBindingOptions",
    # 二进制文件函数
    "load_vmd",
    "save_vmd",
    "load_vmd_document",
    "parse_vmd_document",
    "apply_vmd_edit",
    "replace_vmd_morphs",
    "MorphKeySelection",
    "VmdBoneKey",
    "VmdBoneTransform",
    "VmdCameraKey",
    "VmdIkKey",
    "VmdIkToggle",
    "VmdLightKey",
    "VmdShadowKey",
    "VmdDiagnostic",
    "VmdDocument",
    "VmdEditConflictError",
    "VmdEditPlan",
    "VmdEditResult",
    "VmdEditSummary",
    "VmdEditTransaction",
    "VmdEncodingError",
    "VmdFormatError",
    "VmdOutputConflictError",
    "VmdReadOptions",
    "VmdSection",
    "VmdSectionInfo",
    "VmdSourceChangedError",
    "ExpressionDiagnostic",
    "ExpressionError",
    "ExpressionFallbackPolicy",
    "ExpressionMapping",
    "ExpressionMappingEntry",
    "ExpressionPreset",
    "ExpressionProfile",
    "ExpressionProfileReport",
    "ExpressionResolution",
    "ExpressionResolutionEntry",
    "ExpressionTarget",
    "MorphCatalogEntry",
    "MorphDisplayLocation",
    "MorphPose",
    "MorphReference",
    "list_expression_profiles",
    "get_expression_profile",
    "expression_profile_from_pmx",
    "validate_expression_profile",
    "compose_morph_poses",
    "morph_pose_keys",
    "load_expression_profile",
    "save_expression_profile",
    "resolve_expression_pose",
    "remap_expression_tracks",
    "VmdSelection",
    "VmdSample",
    "VmdSampler",
    "VmdTrackInfo",
    "index_vmd_tracks",
    "select_vmd_frames",
    "shift_vmd_frames",
    "clip_vmd",
    "remap_vmd_tracks",
    "merge_vmd_tracks",
    "retime_vmd",
    "BlinkTiming",
    "ExpressionController",
    "EyeBoneBinding",
    "EyeController",
    "EyeSide",
    "GazeReferencePose",
    "GazeSpace",
    "MorphControlBinding",
    "MorphControlCapabilities",
    "MorphControlDiagnostic",
    "MorphController",
    "MorphControlPlan",
    "MorphControlPolicy",
    "MorphControlPose",
    "MorphRigProfile",
    "MouthController",
    "load_pmx",
    "load_pmx_partial",
    "load_pmx_document",
    "save_pmx",
    "write_pmx",
    "load_vpd",
    "save_vpd",
    # 文本文件函数
    "load_vmd_text",
    "save_vmd_text",
    "load_pmx_text",
    "save_pmx_text",
    "load_vpd_text",
    "save_vpd_text",
    # 自动检测函数
    "load",
    "save",
    "load_text",
    "save_text",
    # 模型类(用于类型提示)
    "VmdMotion",
    "PmxModel",
    "PmxDocument",
    "PmxFieldSpan",
    "SemanticPatch",
    "semantic_patch",
    "PmxBoneReference",
    "PmxIkChainDiagnostic",
    "PmxIkLinkDiagnostic",
    "PmxIkSwitchDiagnostic",
    "PmxMotionDiagnosticConfig",
    "PmxMotionDiagnosticReport",
    "PmxMotionDisplayDiagnostic",
    "PmxMotionFinding",
    "PmxMotionNameMapping",
    "PmxMotionNameMappingEntry",
    "PmxMotionRepairAppliedEdit",
    "PmxMotionRepairApplyRequest",
    "PmxMotionRepairApplyResult",
    "PmxMotionRepairCandidate",
    "PmxMotionRepairConfig",
    "PmxMotionRepairEdit",
    "PmxMotionRepairEditOverride",
    "PmxMotionRepairEvidence",
    "PmxMotionRepairPlan",
    "PmxMotionRepairPrecondition",
    "PmxMotionRepairSelection",
    "PmxMotionRepairSelectionRequest",
    "PmxMotionRepairSourceGuard",
    "PmxMotionRepairNameMapping",
    "PmxMotionSource",
    "PmxMotionTrackDiagnostic",
    "PmxOperationCandidate",
    "PmxOperationCandidateEdit",
    "PmxOperationCandidateEditOverride",
    "PmxOperationChoiceRequirement",
    "PmxOperationPreflight",
    "PmxOperationPlan",
    "PmxOperationPrecondition",
    "PmxOperationSelection",
    "PmxOperationSelectionRequest",
    "PmxOperationSourceGuard",
    "PmxOperationVariantPreflight",
    "PmxRootMotionDiagnostic",
    "PmxRootTrackDiagnostic",
    "MaterialVertexBatch",
    "MaterialVertexLimitRepairResult",
    "MaterialVertexLimitReport",
    "MaterialVertexPreconditionError",
    "MaterialVertexSplit",
    "MaterialVertexUsage",
    "DEFAULT_MATERIAL_BATCH_TARGET",
    "UINT16_VERTEX_LIMIT",
    "diagnose_pmx_motion",
    "detect_material_vertex_limit_issues",
    "apply_pmx_motion_repairs",
    "edit_pmx_motion_repair_candidate",
    "propose_pmx_motion_repairs",
    "repair_material_vertex_limits",
    "select_pmx_motion_repairs",
    "edit_pmx_operation_candidate",
    "preflight_pmx_operation",
    "select_pmx_operation_candidates",
    "weighted_bone_rest_pose",
    "DEFAULT_LEGACY_FIELD_PATTERNS",
    "LegacyPatchAudit",
    "LegacyPatchEngineAudit",
    "LegacyPatchInput",
    "LegacyPatchProvider",
    "LegacyPatchRecord",
    "LegacyPatchWriteMode",
    "LegacyPatchWriteResult",
    "PmxLegacyPatchAdapter",
    "PmxBoneEditResult",
    "PmxBoneEditor",
    "PmxFaceEditResult",
    "PmxFaceEditor",
    "PmxFrameEditResult",
    "PmxFrameEditor",
    "PmxJointEditResult",
    "PmxJointEditor",
    "PmxMaterialEditResult",
    "PmxMaterialEditor",
    "PmxMorphEditResult",
    "PmxMorphEditor",
    "PmxRigidBodyEditResult",
    "PmxRigidBodyEditor",
    "PmxVertexEditResult",
    "PmxVertexEditor",
    "PmxEditTransaction",
    "PmxWeightEdit",
    "PmxTransactionResult",
    "ExistingIndex",
    "PmxExistingIndex",
    "TemporaryRef",
    "PmxTemporaryRef",
    "AddedRigidBodyRef",
    "AddedBoneRef",
    "AddedJointRef",
    "PhysicsBodySpec",
    "PhysicsJointSpec",
    "PhysicsBoneRequest",
    "PhysicsWeightOperation",
    "PhysicsComponentSpec",
    "PhysicsComponentResult",
    "PmxIndexMap",
    "validate_physics_component",
    "edit_pmx_bones",
    "edit_pmx_faces",
    "edit_pmx_frames",
    "edit_pmx_joints",
    "edit_pmx_materials",
    "edit_pmx_morphs",
    "edit_pmx_rigid_bodies",
    "edit_pmx_vertices",
    "edit_pmx",
    "ik_link",
    "adapt_legacy_patches",
    "dual_write_legacy_patches",
    "make_legacy_bone_parent_patch",
    "verify_legacy_patch_engines",
    "write_legacy_patches",
    "PmxVariantSpec",
    "PmxVariantResult",
    "PmxVariantBuildResult",
    "PmxVariantBuilder",
    "PmxParseReport",
    "PmxParseResult",
    "IncompletePmxError",
    "IncompletePmxWriterError",
    "PmxValidationError",
    "PmxBoneEditError",
    "PmxFaceEditError",
    "PmxFrameEditError",
    "PmxJointEditError",
    "PmxMaterialEditError",
    "PmxMorphEditError",
    "PmxRigidBodyEditError",
    "PmxVertexEditError",
    "PmxTransactionError",
    "PmxAssemblyError",
    "PmxPatchError",
    "UnsupportedPmxFeatureError",
    "VpdPose",
    # 换装、变体与完整性诊断入口
    "PmxAssemblyResult",
    "PmxBakeResult",
    "PmxBoneBinding",
    "PmxBoneCandidate",
    "PmxBoneSuggestion",
    "PmxCapabilities",
    "PmxCapabilityError",
    "PmxComparison",
    "PmxComparisonError",
    "PmxCoordinateTransform",
    "PmxDependencyGraph",
    "PmxDiagnostic",
    "PmxEvidence",
    "PmxInputSnapshot",
    "PmxInspection",
    "PmxInspectionError",
    "PmxInspectionLimits",
    "PmxMorphEvaluation",
    "PmxMorphState",
    "PmxPartResult",
    "PmxPartSelection",
    "PmxPlanApproval",
    "PmxPlanError",
    "PmxPlanStaleError",
    "PmxQueryError",
    "PmxQueryResult",
    "PmxRemovalPolicy",
    "PmxResourceCandidate",
    "PmxResourcePolicy",
    "PmxResourceRef",
    "PmxSurfaceFitConfig",
    "PmxWorkspace",
    "PmxWorkspaceError",
    "PmxWorkspaceSnapshot",
    "analyze_part",
    "apply_plan",
    "assemble_part",
    "bake_morph_state",
    "bake_or_preserve",
    "bind_part_to_target",
    "compare_pmx_models",
    "evaluate_morph_state",
    "explain_pmx_dependencies",
    "extract_part",
    "find_pmx_resources",
    "fit_part_to_surface",
    "get_pmx_capabilities",
    "inspect_pmx",
    "plan_pmx_operation",
    "preview_morph_state",
    "suggest_bone_bindings",
    "who_references",
]
