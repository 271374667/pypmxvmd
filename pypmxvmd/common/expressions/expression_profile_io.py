"""保存和读取具有版本约束的表情目录 JSON。"""

import json
from dataclasses import astuple
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import cast

from ..pmx.types import MorphPanel, MorphType
from .expression_profile import (
    ExpressionError,
    ExpressionPreset,
    ExpressionProfile,
    MorphCatalogEntry,
    MorphDisplayLocation,
    MorphPose,
    MorphReference,
)


class ExpressionProfileIO:
    """读写独立配置文件，复用目录和权重校验。"""

    @staticmethod
    def save(profile: ExpressionProfile, path: str | Path) -> None:
        """将配置以 UTF-8 原子发布到新路径。"""
        payload = {
            "version": 1,
            "profile_id": profile.profile_id,
            "model_names": profile.model_names,
            "source_sha256": profile.source_sha256,
            "source_reference": profile.source_reference,
            "entries": [astuple(entry) for entry in profile.entries],
            "presets": [
                (
                    preset.name,
                    list(preset.pose.weights.items()),
                    sorted(preset.optional),
                )
                for preset in profile.presets
            ],
            "aliases": profile.aliases,
        }
        data = (
            json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        ).encode("utf-8")
        target = Path(path)
        temp_path: Path | None = None
        try:
            with NamedTemporaryFile(
                dir=target.parent,
                prefix=".expression-profile-",
                suffix=".tmp",
                delete=False,
            ) as stream:
                temp_path = Path(stream.name)
                stream.write(data)
            target.hardlink_to(temp_path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    @staticmethod
    def load(path: str | Path) -> ExpressionProfile:
        """读取并验证已知版本、目录、引用与组合权重。"""
        data = Path(path).read_text(encoding="utf-8")
        try:
            record = json.loads(data, object_pairs_hook=_ProfileDecoder.unique_object)
            if (
                not isinstance(record, dict)
                or type(record.get("version")) is not int
                or record["version"] != 1
            ):
                raise ExpressionError("不支持的表情配置版本")
            parsed = cast(dict[str, object], record)
            jp, en = _ProfileDecoder.sequence(parsed["model_names"], 2)
            entries = tuple(
                _ProfileDecoder.entry(item)
                for item in _ProfileDecoder.sequence(parsed["entries"])
            )
            presets = tuple(
                _ProfileDecoder.preset(item)
                for item in _ProfileDecoder.sequence(parsed["presets"])
            )
            aliases = tuple(
                (_ProfileDecoder.text(left), _ProfileDecoder.text(right))
                for item in _ProfileDecoder.sequence(parsed["aliases"])
                for left, right in (_ProfileDecoder.sequence(item, 2),)
            )
            return ExpressionProfile(
                _ProfileDecoder.text(parsed["profile_id"]),
                entries,
                (_ProfileDecoder.text(jp), _ProfileDecoder.text(en)),
                _ProfileDecoder.optional_text(parsed["source_sha256"]),
                _ProfileDecoder.optional_text(parsed["source_reference"]),
                presets,
                aliases,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ExpressionError(f"无法读取表情配置 {path}：{exc}") from exc


class _ProfileDecoder:
    """校验 JSON 的形状，再构造不可变目录对象。"""

    @staticmethod
    def unique_object(items: list[tuple[str, object]]) -> dict[str, object]:
        """拒绝 JSON 对象内的重复字段。"""
        result = dict(items)
        if len(result) != len(items):
            raise ExpressionError("表情配置包含重复字段")
        return result

    @staticmethod
    def sequence(value: object, count: int | None = None) -> list[object]:
        """验证数组类型及可选的字段数。"""
        if not isinstance(value, list) or (count is not None and len(value) != count):
            raise ExpressionError(f"表情配置数组结构无效，字段数应为 {count}")
        return cast(list[object], value)

    @staticmethod
    def text(value: object) -> str:
        """读取字符串字段。"""
        if not isinstance(value, str):
            raise ExpressionError(f"表情配置需要字符串，实际为 {value!r}")
        return value

    @classmethod
    def optional_text(cls, value: object) -> str | None:
        """读取可选字符串字段。"""
        return None if value is None else cls.text(value)

    @staticmethod
    def integer(value: object) -> int:
        """读取 JSON 整数字段。"""
        if type(value) is not int:
            raise ExpressionError(f"表情配置需要整数，实际为 {value!r}")
        return value

    @staticmethod
    def number(value: object) -> float:
        """读取 JSON 数值字段。"""
        if not isinstance(value, (float, int)) or isinstance(value, bool):
            raise ExpressionError(f"表情配置需要数值，实际为 {value!r}")
        return float(value)

    @classmethod
    def entry(cls, value: object) -> MorphCatalogEntry:
        """解析一条目录项及其 PMX 显示枠和引用。"""
        index, jp, en, panel, kind, displays, references, tags = cls.sequence(value, 8)
        locations = tuple(
            MorphDisplayLocation(
                cls.integer(frame), cls.integer(place), cls.text(djp), cls.text(den)
            )
            for item in cls.sequence(displays)
            for frame, place, djp, den in (cls.sequence(item, 4),)
        )
        links = tuple(
            MorphReference(cls.integer(target), cls.number(weight))
            for item in cls.sequence(references)
            for target, weight in (cls.sequence(item, 2),)
        )
        return MorphCatalogEntry(
            cls.integer(index),
            cls.text(jp),
            cls.text(en),
            MorphPanel(cls.integer(panel)),
            MorphType(cls.integer(kind)),
            locations,
            links,
            tuple(cls.text(tag) for tag in cls.sequence(tags)),
        )

    @classmethod
    def preset(cls, value: object) -> ExpressionPreset:
        """解析指名姿态，保留权重顺序并拒绝重复成分。"""
        name, weights, optional = cls.sequence(value, 3)
        pairs = cls.sequence(weights)
        decoded = {
            cls.text(morph): cls.number(weight)
            for item in pairs
            for morph, weight in (cls.sequence(item, 2),)
        }
        if len(decoded) != len(pairs):
            raise ExpressionError("表情预设存在重复 Morph 成分")
        return ExpressionPreset(
            cls.text(name),
            MorphPose(decoded),
            frozenset(cls.text(item) for item in cls.sequence(optional)),
        )
