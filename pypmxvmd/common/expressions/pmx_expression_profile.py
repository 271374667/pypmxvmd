"""从严格 PMX 模型读取完整表情目录。"""

from collections import defaultdict
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

from ..models.pmx import PmxModel, PmxMorphItemFlip, PmxMorphItemGroup
from ..pmx.document import PmxDocument
from ..pmx.types import MorphType
from .expression_profile import (
    ExpressionDiagnostic,
    ExpressionError,
    ExpressionProfile,
    MorphCatalogEntry,
    MorphDisplayLocation,
    MorphReference,
)

PmxExpressionSource = PmxModel | PmxDocument | str | Path


@dataclass(frozen=True, slots=True)
class ExpressionProfileReport:
    """汇报目录中各条控制与目标模型的对应情况。"""

    profile_id: str
    target_fingerprint: str
    diagnostics: tuple[ExpressionDiagnostic, ...]

    @property
    def valid(self) -> bool:
        """指示目录声明的全部控制是否唯一且可用于 VMD。"""
        return not self.diagnostics


class PmxExpressionProfile:
    """抽取 PMX 目录与验证内置或用户目录。"""

    @staticmethod
    def from_pmx(
        source: PmxExpressionSource, *, profile_id: str | None = None
    ) -> ExpressionProfile:
        """从路径、来源文档或内存模型获得独立目录。"""
        if isinstance(source, (str, Path)):
            source = PmxDocument.from_file(source)
        if isinstance(source, PmxDocument):
            model = source.model
            source_hash = sha256(source.source_bytes).hexdigest()
        else:
            model = source
            source_hash = None
        locations: dict[int, list[MorphDisplayLocation]] = defaultdict(list)
        count = len(model.morphs)
        for frame_index, display in enumerate(model.frames):
            for place, item in enumerate(display.items):
                if item.is_morph:
                    if not 0 <= item.index < count:
                        raise ExpressionError(
                            f"显示枠[{frame_index}].items[{place}] 引用了不存在的 Morph {item.index}"
                        )
                    locations[item.index].append(
                        MorphDisplayLocation(
                            frame_index, place, display.name_jp, display.name_en
                        )
                    )
        entries: list[MorphCatalogEntry] = []
        for index, morph in enumerate(model.morphs):
            references: list[MorphReference] = []
            if morph.morph_type in (MorphType.GROUP, MorphType.FLIP):
                item_type = (
                    PmxMorphItemGroup
                    if morph.morph_type == MorphType.GROUP
                    else PmxMorphItemFlip
                )
                for item in morph.items:
                    if not isinstance(item, item_type):
                        raise ExpressionError(
                            f"morph[{index}] 含非法 {morph.morph_type.name} 引用"
                        )
                    references.append(MorphReference(item.morph_index, item.value))
            entries.append(
                MorphCatalogEntry(
                    index,
                    morph.name_jp,
                    morph.name_en,
                    morph.panel,
                    morph.morph_type,
                    tuple(locations[index]),
                    tuple(references),
                )
            )
        names = (model.header.name_jp, model.header.name_en)
        return ExpressionProfile(
            profile_id if profile_id is not None else f"pmx:{names[0] or names[1]}",
            tuple(entries),
            names,
            source_hash,
        )

    @classmethod
    def validate(
        cls, profile: ExpressionProfile, model: PmxExpressionSource
    ) -> ExpressionProfileReport:
        """验证目录中的原名、面板、类型、编码及声明的显示枠。"""
        target = cls.from_pmx(model, profile_id=profile.profile_id)
        issues: list[ExpressionDiagnostic] = []
        for entry in profile.entries:
            name = entry.name_jp
            matches = target.exact(name)
            if len(matches) != 1 or len(profile.exact(name)) != 1:
                code = "missing" if not matches else "duplicate"
                issues.append(
                    ExpressionDiagnostic(code, name, f"目标匹配数为 {len(matches)}")
                )
                continue
            actual = matches[0]
            if error := actual.vmd_name_error:
                issues.append(ExpressionDiagnostic("encoding", name, error))
            if (entry.panel, entry.morph_type) != (actual.panel, actual.morph_type):
                issues.append(
                    ExpressionDiagnostic(
                        "type_or_panel", name, "PMX 面板或类型发生变化"
                    )
                )
            if (
                entry.display_locations
                and entry.display_locations != actual.display_locations
            ):
                issues.append(
                    ExpressionDiagnostic("display", name, "显示枠或条目位置发生变化")
                )
        return ExpressionProfileReport(
            profile.profile_id, target.fingerprint, tuple(issues)
        )
