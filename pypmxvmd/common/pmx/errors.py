"""带区段与偏移上下文的 PMX 异常。"""

from __future__ import annotations

from typing import Optional

from pypmxvmd.common.pmx.report import PmxParseReport


class PmxError(ValueError):
    """PMX 格式与完整性错误的基类。"""


class PmxFormatError(PmxError):
    """在已知区段与偏移处无法解析 PMX 记录。"""

    def __init__(
        self,
        message: str,
        *,
        section: str,
        offset: int,
        report: Optional[PmxParseReport] = None,
    ) -> None:
        self.section = section
        self.offset = offset
        self.report = report
        super().__init__(f"{message} [section={section}, offset={offset}]")


class PmxValidationError(PmxError):
    """PMX 模型的语义字段违反了其声明的契约。"""

    def __init__(self, field: str, expected: str, actual: object) -> None:
        self.field = field
        self.expected = expected
        self.actual = actual
        super().__init__(
            f"Invalid PMX field {field}: expected {expected}, actual={actual!r}"
        )


class PmxPatchError(PmxError):
    """基于源数据的 PMX 补丁未通过无损写入安全检查。"""

    def __init__(
        self,
        message: str,
        *,
        field_path: Optional[str] = None,
        offset: Optional[int] = None,
    ) -> None:
        self.field_path = field_path
        self.offset = offset
        context = []
        if field_path is not None:
            context.append(f"field={field_path}")
        if offset is not None:
            context.append(f"offset={offset}")
        suffix = f" [{', '.join(context)}]" if context else ""
        super().__init__(f"{message}{suffix}")


class PmxBoneEditError(PmxPatchError):
    """事务性 Bone 编辑违反了 W11a 安全契约。"""


class PmxRigidBodyEditError(PmxPatchError):
    """事务性 Rigid Body 编辑违反了 W11b 安全契约。"""


class PmxJointEditError(PmxPatchError):
    """事务性 Joint 编辑违反了 W11c 安全契约。"""


class PmxMaterialEditError(PmxPatchError):
    """事务性 Material 编辑违反了 W11d 安全契约。"""


class PmxVertexEditError(PmxPatchError):
    """事务性 Vertex 编辑违反了 W12 安全契约。"""


class PmxFaceEditError(PmxPatchError):
    """事务性 Face 编辑违反了 W12 安全契约。"""


class PmxMorphEditError(PmxPatchError):
    """事务性 Morph 编辑违反了 W12 安全契约。"""


class PmxFrameEditError(PmxPatchError):
    """事务性 Display Frame 编辑违反了 W12 安全契约。"""


class PmxTransactionError(PmxPatchError):
    """模型级 PMX 事务无法安全提交。"""


class PmxInspectionError(PmxError):
    """无法安全地检查所请求的模型。"""


class PmxQueryError(PmxError):
    """资源查询无效或超出其限制。"""


class PmxCapabilityError(PmxError):
    """所请求的操作不被受检模型支持。"""


class PmxAssemblyError(PmxCapabilityError):
    """部件装配会产生歧义或不安全的 PMX 引用。"""


class PmxPlanError(PmxError):
    """试运行计划在未做进一步决策前不可执行。"""


class PmxPlanStaleError(PmxError):
    """已批准的计划不再描述当前输入快照。"""


class PmxComparisonError(PmxError):
    """在请求模式下无法比较两个 PMX 值。"""


class PmxWorkspaceError(PmxError):
    """工作区操作会越出其声明的项目边界。"""


class UnsupportedPmxFeatureError(PmxError):
    """已识别的 PMX 模式或格式特性尚未实现。"""

    def __init__(self, feature: str, *, available: str) -> None:
        self.feature = feature
        self.available = available
        super().__init__(
            f"Unsupported PMX feature {feature!r}; available support: {available}"
        )


class IncompletePmxError(PmxError):
    """通过完整读取 API 请求了部分解析结果。"""

    def __init__(self, report: PmxParseReport) -> None:
        self.report = report
        missing = ", ".join(report.missing_sections) or "none"
        super().__init__(
            "PMX parser did not produce a complete model "
            f"[implementation={report.implementation}, "
            f"offset={report.final_offset}/{report.file_size}, "
            f"trailing_bytes={report.trailing_bytes}, "
            f"missing_sections={missing}]"
        )


class IncompletePmxWriterError(PmxError):
    """显式旧版局部写入器无法序列化此 PMX 模型。"""

    def __init__(self) -> None:
        super().__init__(
            "Legacy partial PMX writing would omit unsupported sections; "
            "refusing to create a lossy file"
        )
