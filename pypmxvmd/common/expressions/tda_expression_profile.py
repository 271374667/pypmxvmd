"""保存经过原模型核对的 Tda V4X Ver1.00 表情元数据。"""

from typing import ClassVar

from ..pmx.types import MorphPanel, MorphType
from .expression_profile import (
    ExpressionError,
    ExpressionProfile,
    MorphCatalogEntry,
    MorphDisplayLocation,
)


class TdaExpressionProfile:
    """提供可在没有 PMX 文件时读取的版本化内置目录。"""

    profile_id: ClassVar[str] = "tda_miku_v4x@1.00"
    _source_sha256: ClassVar[str] = (
        "a3876a152b456d4d4e99b2b8fbb7d87c5308c0ad0c624b3163a7dc84dcbaca77"
    )
    _groups: ClassVar[tuple[tuple[MorphPanel, MorphType, str], ...]] = (
        (
            MorphPanel.EYE,
            MorphType.VERTEX,
            (
                "まばたき 笑い ウィンク ウィンク右 ウィンク２ ｳｨﾝｸ２右 なごみ はぅ "
                "びっくり じと目 ｷﾘｯ はちゅ目 はちゅ目縦潰れ はちゅ目横潰れ"
            ),
        ),
        (
            MorphPanel.MOUTH,
            MorphType.VERTEX,
            (
                "あ い う え お あ２ ん ▲ ∧ □ ワ ω ω□ にやり にやり２ にっこり "
                "ぺろっ てへぺろ てへぺろ２ 口角上げ 口角下げ 口横広げ 歯無し上 歯無し下"
            ),
        ),
        (MorphPanel.OTHER, MorphType.VERTEX, "涙 輪郭"),
        (
            MorphPanel.EYE,
            MorphType.VERTEX,
            "星目 はぁと 瞳小 瞳縦潰れ 光下 恐ろしい子！",
        ),
        (MorphPanel.OTHER, MorphType.VERTEX, "照れ がーん"),
        (
            MorphPanel.EYEBROW,
            MorphType.VERTEX,
            "真面目 困る にこり 怒り 上 下 前 眉頭左 眉頭右",
        ),
        (
            MorphPanel.OTHER,
            MorphType.VERTEX,
            "メガネ LightUp LightOff LightBlink LightBS",
        ),
        (MorphPanel.EYE, MorphType.MATERIAL, "ハイライト消 映り込み消"),
        (MorphPanel.OTHER, MorphType.MATERIAL, "青ざめる 髪影消 照れ消 AL未使用"),
        (MorphPanel.MOUTH, MorphType.VERTEX, "ハンサム"),
    )
    _display_order: ClassVar[tuple[int, ...]] = (
        *range(14, 38),
        68,
        *range(11),
        42,
        43,
        44,
        62,
        63,
        45,
        11,
        12,
        13,
        40,
        41,
        *range(48, 57),
        46,
        38,
        47,
        39,
        57,
        64,
        65,
        66,
        58,
        59,
        60,
        61,
        67,
    )
    _entry_tags: ClassVar[dict[str, tuple[str, ...]]] = {
        "まばたき": ("blink",),
        "笑い": ("smile",),
        "にこり": ("smile",),
        "にっこり": ("smile",),
        "ウィンク": ("wink",),
        "ウィンク右": ("wink",),
        "ウィンク２": ("wink",),
        "ｳｨﾝｸ２右": ("wink",),
        "照れ": ("blush",),
        "あ": ("viseme",),
        "い": ("viseme",),
        "う": ("viseme",),
        "え": ("viseme",),
        "お": ("viseme",),
    }

    @classmethod
    def list_expression_profiles(cls) -> tuple[str, ...]:
        """列出可用的内置表情目录。"""
        return (cls.profile_id,)

    @classmethod
    def get_expression_profile(cls, profile_id: str) -> ExpressionProfile:
        """按版本 ID 加载只读的内置目录。"""
        if profile_id != cls.profile_id:
            raise ExpressionError(f"未知的内置表情目录 {profile_id!r}")
        locations = {index: pos for pos, index in enumerate(cls._display_order)}
        entries: list[MorphCatalogEntry] = []
        for panel, morph_type, group in cls._groups:
            for name in group.split():
                index = len(entries)
                entries.append(
                    MorphCatalogEntry(
                        index,
                        name,
                        name if name.startswith("Light") else "",
                        panel,
                        morph_type,
                        (MorphDisplayLocation(1, locations[index], "表情", "Exp"),),
                        tags=cls._entry_tags.get(name, ()),
                    )
                )
        return ExpressionProfile(
            profile_id,
            tuple(entries),
            ("Tda式初音ミクV4X", "Tda MIKU V4X"),
            cls._source_sha256,
            "https://bowlroll.net/file/146088",
        )
