"""针对不可信 PMX 输入的集中资源限制。"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class PmxLimits:
    """在分配或遍历 PMX 记录之前应用的资源上限。

    有意处理超大模型的应用程序可以向
    :class:`~pypmxvmd.common.parsers.pmx_parser.PmxParser` 传入更大的实例。
    默认值对常规 MMD 资源有意设置得较为宽松，同时仍会拒绝明显恶意的长度与计数字段。
    """

    max_source_bytes: int = 2 * 1024 * 1024 * 1024
    max_count: int = 10_000_000
    max_string_bytes: int = 16 * 1024 * 1024
    max_patch_count: int = 10_000_000

    def __post_init__(self) -> None:
        for name in (
            "max_source_bytes",
            "max_count",
            "max_string_bytes",
            "max_patch_count",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be greater than zero")


DEFAULT_PMX_LIMITS = PmxLimits()
