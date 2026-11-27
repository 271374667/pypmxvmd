"""定义独立于时间轴的表情目录、姿态与预设。"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import astuple, dataclass, field, replace
from hashlib import sha256
from json import dumps
from math import isfinite
from types import MappingProxyType
from typing import Literal, Self

from ..io.vmd_codec import VmdCodec, VmdEncodingError
from ..models.vmd import VmdMorphFrame
from ..pmx.types import MorphPanel, MorphType

MorphConflictPolicy = Literal["error", "replace", "max", "add"]
MorphOverflowPolicy = Literal["error", "clamp"]


class ExpressionError(ValueError):
    """报告表情目录、权重、组合或模型绑定的冲突。"""


@dataclass(frozen=True, slots=True)
class MorphPose:
    """快照化保存单一时点的原名及权重。"""

    weights: Mapping[str, float]

    def __post_init__(self) -> None:
        """校验权重并保留输入顺序与显式零值。"""
        values: dict[str, float] = {}
        for name, weight in self.weights.items():
            if not isinstance(name, str):
                raise ExpressionError(f"Morph 名称必须为字符串：{name!r}")
            values[name] = self.validate_weight(weight)
        object.__setattr__(self, "weights", MappingProxyType(values))

    @staticmethod
    def validate_weight(value: float) -> float:
        """将 0..1 的有限数值转成浮点权重。"""
        if type(value) not in (float, int) or not 0 <= value <= 1:
            raise ExpressionError(f"Morph 权重必须在 0..1 范围内：{value!r}")
        return float(value)

    def scaled(self, strength: float) -> Self:
        """返回按指定强度缩放的独立姿态。"""
        factor = self.validate_weight(strength)
        return type(self)(
            {name: weight * factor for name, weight in self.weights.items()}
        )


@dataclass(frozen=True, slots=True)
class ExpressionPreset:
    """为一个表情姿态命名，并声明可单独省略的成分。"""

    name: str
    pose: MorphPose
    optional: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        """检验名称和可选成分。"""
        if not isinstance(self.name, str) or not self.name or "\0" in self.name:
            raise ExpressionError("表情预设名称必须是非空且不含 NUL 的字符串")
        optional = frozenset(self.optional)
        if not optional.issubset(self.pose.weights):
            raise ExpressionError("可选成分必须出现在预设姿态中")
        object.__setattr__(self, "optional", optional)


@dataclass(frozen=True, slots=True)
class MorphDisplayLocation:
    """标明 PMX 显示枠和条目原始位置。"""

    frame_index: int
    item_index: int
    name_jp: str
    name_en: str = ""


@dataclass(frozen=True, slots=True)
class MorphReference:
    """保存 Group 或 Flip 的目标索引与原始比例。"""

    morph_index: int
    weight: float

    def __post_init__(self) -> None:
        """拒绝无法解释的引用权重。"""
        if type(self.morph_index) is not int or not isfinite(self.weight):
            raise ExpressionError("Morph 引用必须使用整数索引与有限权重")


@dataclass(frozen=True, slots=True)
class MorphCatalogEntry:
    """描述一条模型原生 Morph 及绑定所需的元数据。"""

    index: int
    name_jp: str
    name_en: str
    panel: MorphPanel
    morph_type: MorphType
    display_locations: tuple[MorphDisplayLocation, ...] = ()
    references: tuple[MorphReference, ...] = ()
    tags: tuple[str, ...] = ()

    @property
    def vmd_name_error(self) -> str | None:
        """提供名称写入固定宽度 VMD Morph 字段时的诊断。"""
        try:
            VmdCodec.encode_name(
                self.name_jp, VmdCodec.track_name_width, context=f"morph[{self.index}]"
            )
        except VmdEncodingError as exc:
            return str(exc)
        return None

    @property
    def vmd_encodable(self) -> bool:
        """说明当前原名可否编码为 VMD Morph 名称。"""
        return self.vmd_name_error is None


@dataclass(frozen=True, slots=True)
class ExpressionDiagnostic:
    """报告目录条目或名称相关的诊断。"""

    code: str
    name: str
    detail: str


@dataclass(frozen=True, slots=True)
class ExpressionProfile:
    """提供一个版本化的模型表情目录及调用方配置。

    Attributes:
        profile_id: 调用者使用的配置标识。
        entries: PMX Morph 原始顺序中的不可变条目。
        model_names: PMX 头部的日文和英文原名。
        source_sha256: 路径或来源文档提供的 PMX 哈希。
        source_reference: 可核验的模型来源说明。
        presets: 调用方定义的指名姿态。
        aliases: 模型绑定的明确别名与所指原名。
        fingerprint: 用于验证绑定仍适用的目录指纹。
    """

    profile_id: str
    entries: tuple[MorphCatalogEntry, ...]
    model_names: tuple[str, str] = ("", "")
    source_sha256: str | None = None
    source_reference: str | None = None
    presets: tuple[ExpressionPreset, ...] = ()
    aliases: tuple[tuple[str, str], ...] = ()
    fingerprint: str = field(init=False)
    _by_name: Mapping[str, tuple[MorphCatalogEntry, ...]] = field(
        init=False, repr=False
    )
    _by_index: Mapping[int, MorphCatalogEntry] = field(init=False, repr=False)

    def __post_init__(self) -> None:
        """建立精确的索引并签入目录配置。"""
        if not self.profile_id:
            raise ExpressionError("表情目录需要配置 ID")
        if self.source_sha256 is not None and (
            len(self.source_sha256) != 64
            or any(char not in "0123456789abcdef" for char in self.source_sha256)
        ):
            raise ExpressionError("源模型 SHA-256 格式无效")
        entries = tuple(self.entries)
        presets = tuple(self.presets)
        aliases = tuple(self.aliases)
        by_index = {entry.index: entry for entry in entries}
        if len(by_index) != len(entries) or any(index < 0 for index in by_index):
            raise ExpressionError("表情目录的源索引必须非负且唯一")
        by_name: dict[str, list[MorphCatalogEntry]] = {}
        for entry in entries:
            by_name.setdefault(entry.name_jp, []).append(entry)
        self._validate_references(by_index)
        preset_names = {preset.name for preset in presets}
        alias_map = dict(aliases)
        if len(preset_names) != len(presets) or len(alias_map) != len(aliases):
            raise ExpressionError("表情预设或别名重复")
        if preset_names.intersection(by_name) or preset_names.intersection(alias_map):
            raise ExpressionError("表情预设名称与目录名称或别名冲突")
        for alias, name in aliases:
            if (
                not alias
                or "\0" in alias
                or alias in by_name
                or len(by_name.get(name, ())) != 1
            ):
                raise ExpressionError(f"别名 {alias!r} 必须绑定一个唯一原名：{name!r}")
        payload = dumps(
            (
                self.profile_id,
                self.model_names,
                [astuple(entry) for entry in entries],
                aliases,
            ),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        object.__setattr__(self, "entries", entries)
        object.__setattr__(self, "presets", presets)
        object.__setattr__(self, "aliases", aliases)
        object.__setattr__(self, "_by_index", MappingProxyType(by_index))
        object.__setattr__(
            self,
            "_by_name",
            MappingProxyType({name: tuple(items) for name, items in by_name.items()}),
        )
        object.__setattr__(self, "fingerprint", sha256(payload).hexdigest())

    @staticmethod
    def _validate_references(by_index: Mapping[int, MorphCatalogEntry]) -> None:
        inbound = dict.fromkeys(by_index, 0)
        for entry in by_index.values():
            for item in entry.references:
                if item.morph_index not in inbound:
                    raise ExpressionError(
                        f"morph[{entry.index}] 引用了不存在的索引 {item.morph_index}"
                    )
                inbound[item.morph_index] += 1
        pending = [index for index, degree in inbound.items() if degree == 0]
        visited = 0
        while pending:
            entry = by_index[pending.pop()]
            visited += 1
            for item in entry.references:
                inbound[item.morph_index] -= 1
                if inbound[item.morph_index] == 0:
                    pending.append(item.morph_index)
        if visited != len(by_index):
            raise ExpressionError("表情目录中的 Group 或 Flip 引用形成循环")

    def list_morphs(
        self,
        *,
        panel: MorphPanel | None = None,
        morph_type: MorphType | None = None,
        tag: str | None = None,
    ) -> tuple[MorphCatalogEntry, ...]:
        """按面板、类型或标签筛选并保留目录顺序。"""
        return tuple(
            entry
            for entry in self.entries
            if (panel is None or entry.panel == panel)
            and (morph_type is None or entry.morph_type == morph_type)
            and (tag is None or tag in entry.tags)
        )

    def exact(self, name: str) -> tuple[MorphCatalogEntry, ...]:
        """返回精确匹配的全部日文原名条目。"""
        return self._by_name.get(name, ())

    @property
    def diagnostics(self) -> tuple[ExpressionDiagnostic, ...]:
        """列出写出名称问题以及原名或英文检索名的歧义。"""
        issues: list[ExpressionDiagnostic] = []
        for entry in self.entries:
            if error := entry.vmd_name_error:
                issues.append(ExpressionDiagnostic("encoding", entry.name_jp, error))
        for field_name, names in (
            ("name_jp", [entry.name_jp for entry in self.entries]),
            ("name_en", [entry.name_en for entry in self.entries if entry.name_en]),
        ):
            for name, count in Counter(names).items():
                if count > 1:
                    issues.append(
                        ExpressionDiagnostic(
                            "duplicate", name, f"{field_name} 有 {count} 条匹配"
                        )
                    )
        return tuple(issues)

    def get_preset(self, name: str) -> ExpressionPreset:
        """按名称取得预设，含可选成分。"""
        for preset in self.presets:
            if preset.name == name:
                return preset
        raise ExpressionError(f"找不到表情预设 {name!r}")

    def pose(self, name: str | int, *, strength: float = 1.0) -> MorphPose:
        """按原名、源索引、唯一英文名或已注册名称获取姿态。"""
        if isinstance(name, str):
            for preset in self.presets:
                if preset.name == name:
                    return preset.pose.scaled(strength)
            canonical = dict(self.aliases).get(name, name)
            matches = self.exact(canonical)
            if not matches:
                matches = tuple(
                    entry for entry in self.entries if entry.name_en == name
                )
        else:
            entry = self._by_index.get(name)
            matches = () if entry is None else (entry,)
        if len(matches) != 1:
            indices = [entry.index for entry in matches]
            raise ExpressionError(f"表情 {name!r} 无法唯一选择，匹配索引 {indices}")
        return MorphPose({matches[0].name_jp: strength})

    def with_preset(
        self,
        preset: ExpressionPreset,
        *,
        if_exists: Literal["error", "replace"] = "error",
    ) -> Self:
        """返回新增或显式覆盖表情预设的目录。"""
        presets = {item.name: item for item in self.presets}
        if if_exists not in ("error", "replace"):
            raise ExpressionError(f"预设覆盖策略无效：{if_exists!r}")
        if preset.name in presets and if_exists == "error":
            raise ExpressionError(f"表情预设已存在：{preset.name!r}")
        presets[preset.name] = preset
        return replace(self, presets=tuple(presets.values()))

    def without_preset(self, name: str) -> Self:
        """返回移除指定表情预设的目录。"""
        preset = self.get_preset(name)
        return replace(
            self, presets=tuple(item for item in self.presets if item is not preset)
        )

    def with_alias(self, alias: str, target_name: str) -> Self:
        """注册已经核验的模型侧别名。"""
        return replace(self, aliases=(*self.aliases, (alias, target_name)))

    @staticmethod
    def compose_morph_poses(
        layers: Iterable[MorphPose],
        *,
        on_conflict: MorphConflictPolicy = "error",
        overflow: MorphOverflowPolicy = "error",
    ) -> MorphPose:
        """按指定冲突及溢出策略顺序叠加离散姿态。"""
        if on_conflict not in ("error", "replace", "max", "add"):
            raise ExpressionError(f"未知的表情组合策略：{on_conflict!r}")
        if overflow not in ("error", "clamp"):
            raise ExpressionError(f"未知的溢出处理策略：{overflow!r}")
        result: dict[str, float] = {}
        for layer in layers:
            for name, weight in layer.weights.items():
                if name in result:
                    if on_conflict == "error":
                        raise ExpressionError(f"组合包含重复 Morph {name!r}")
                    if on_conflict == "max":
                        weight = max(result[name], weight)
                    elif on_conflict == "add":
                        weight += result[name]
                result[name] = min(weight, 1.0) if overflow == "clamp" else weight
        return MorphPose(result)

    @staticmethod
    def morph_pose_keys(
        pose: MorphPose, frame_number: int, *, strength: float = 1.0
    ) -> tuple[VmdMorphFrame, ...]:
        """将姿态写成一个指定时点的独立 VMD 关键帧对象。"""
        VmdCodec.validate_frame(frame_number, context="morph.pose")
        keys: list[VmdMorphFrame] = []
        for name, weight in pose.scaled(strength).weights.items():
            VmdCodec.encode_name(
                name, VmdCodec.track_name_width, context="morph.pose.name"
            )
            keys.append(VmdMorphFrame(name, frame_number, weight))
        return tuple(keys)
