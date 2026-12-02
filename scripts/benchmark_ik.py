#!/usr/bin/env python3
"""运行 IK 性能基准并归档可复核报告。"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUTPUT_ROOT = PROJECT_ROOT / "outputs" / "03_运行输出" / "benchmark-ik"
BENCHMARK_TARGET = "tests/test_cython_kinematics.py"
BENCHMARK_MARKER = "benchmark"

_CASE_PATTERN = re.compile(
    r"\[(?P<label>[^\]]+)\] bones=(?P<bones>\d+) \| "
    r"Python e2e=(?P<python_total>\d+\.\d+)s "
    r"\(IK=(?P<python_ik>\d+\.\d+)s, (?P<python_ratio>\d+\.\d+)%\) \| "
    r"Native Cython e2e=(?P<native_total>\d+\.\d+)s "
    r"\(IK=(?P<native_ik>\d+\.\d+)s, (?P<native_ratio>\d+\.\d+)%\) \| "
    r"speedup e2e=(?P<e2e_speedup>\d+\.\d+)x IK=(?P<ik_speedup>\d+\.\d+)x$"
)
_TREND_PATTERN = re.compile(
    r"IK trend: Python=(?P<python_total>\d+\.\d+)s "
    r"Cython=(?P<cython_total>\d+\.\d+)s$"
)


@dataclass(frozen=True, slots=True)
class _IkCaseMetrics:
    """保存单个基准场景的端到端与 IK 内核耗时。"""

    label: str
    bones: int
    python_total: float
    python_ik: float
    python_ik_ratio: float
    native_total: float
    native_ik: float
    native_ik_ratio: float
    e2e_speedup: float
    ik_speedup: float


@dataclass(frozen=True, slots=True)
class _TrendMetrics:
    """保存两节链在 5 参数兼容路径上的耗时趋势。"""

    python_total: float
    cython_total: float


@dataclass(frozen=True, slots=True)
class IkBenchmarkReport:
    """保存一次基准运行的元数据与逐场景结果。"""

    generated_at: str
    python_version: str
    platform: str
    command: str
    cases: tuple[_IkCaseMetrics, ...]
    trend: _TrendMetrics | None


class BenchmarkIk:
    """运行 pytest 基准用例并把可复核报告写入 outputs。

    Attributes:
        output_root: 报告根目录, 每次运行在其中新建时间戳子目录。
    """

    def __init__(self, output_root: Path = DEFAULT_OUTPUT_ROOT) -> None:
        """初始化基准运行器。

        Args:
            output_root: 报告根目录, 默认写到 `outputs/03_运行输出/benchmark-ik`。
        """
        self._output_root = output_root

    def run(self) -> int:
        """执行基准并写出 JSON、Markdown 与原始日志。

        Returns:
            进程退出码, 0 表示基准通过且报告已写出。

        Note:
            基准必须单进程运行, 因此显式传 `-n 0`, 不受默认并行配置影响。
        """
        uv = shutil.which("uv")
        if uv is None:
            sys.stderr.write("未找到 uv 请先安装并确保它位于 PATH 中\n")
            return 1
        command = (
            uv,
            "run",
            "pytest",
            "-n",
            "0",
            "-m",
            BENCHMARK_MARKER,
            BENCHMARK_TARGET,
            "-s",
        )
        sys.stdout.write(f"运行基准: {' '.join(command)}\n")
        process = subprocess.run(
            command,
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            check=False,
        )
        output = f"{process.stdout}\n{process.stderr}"
        run_dir = self._create_run_dir()
        log_path = run_dir / "benchmark.log"
        log_path.write_text(output, encoding="utf-8")
        if process.returncode != 0:
            sys.stderr.write(f"基准执行失败, 原始日志: {log_path}\n")
            return process.returncode
        cases, trend = self._parse(output)
        if not cases:
            sys.stderr.write(
                "未从基准输出解析到任何场景, 请确认 Cython 扩展已编译"
                f" (`python scripts/build_cython.py`), 原始日志: {log_path}\n"
            )
            return 1
        report = IkBenchmarkReport(
            generated_at=time.strftime("%Y-%m-%d %H:%M:%S"),
            python_version=platform.python_version(),
            platform=platform.platform(),
            command=" ".join(command),
            cases=tuple(cases),
            trend=trend,
        )
        json_path = run_dir / "benchmark.json"
        json_path.write_text(
            json.dumps(asdict(report), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        markdown_path = run_dir / "benchmark.md"
        markdown_path.write_text(self._render_markdown(report), encoding="utf-8")
        self._print_summary(report, run_dir)
        return 0

    def _create_run_dir(self) -> Path:
        """为本次运行创建时间戳目录。

        Returns:
            已创建的报告目录。
        """
        stamp = time.strftime("%Y%m%d-%H%M%S")
        run_dir = self._output_root / stamp
        run_dir.mkdir(parents=True, exist_ok=False)
        return run_dir

    @staticmethod
    def _parse(output: str) -> tuple[list[_IkCaseMetrics], _TrendMetrics | None]:
        """从 pytest 输出中解析场景耗时与趋势行。

        Args:
            output: pytest 合并后的标准输出与标准错误。

        Returns:
            逐场景指标列表与可选的两节链趋势。
        """
        cases: list[_IkCaseMetrics] = []
        trend: _TrendMetrics | None = None
        for line in output.splitlines():
            stripped = line.strip()
            # pytest 进度点会与场景行连在同一行, 因此不做行首锚定
            case_match = _CASE_PATTERN.search(stripped)
            if case_match is not None:
                cases.append(
                    _IkCaseMetrics(
                        label=case_match.group("label"),
                        bones=int(case_match.group("bones")),
                        python_total=float(case_match.group("python_total")),
                        python_ik=float(case_match.group("python_ik")),
                        python_ik_ratio=float(case_match.group("python_ratio")),
                        native_total=float(case_match.group("native_total")),
                        native_ik=float(case_match.group("native_ik")),
                        native_ik_ratio=float(case_match.group("native_ratio")),
                        e2e_speedup=float(case_match.group("e2e_speedup")),
                        ik_speedup=float(case_match.group("ik_speedup")),
                    )
                )
                continue
            trend_match = _TREND_PATTERN.search(stripped)
            if trend_match is not None:
                trend = _TrendMetrics(
                    python_total=float(trend_match.group("python_total")),
                    cython_total=float(trend_match.group("cython_total")),
                )
        return cases, trend

    @staticmethod
    def _render_markdown(report: IkBenchmarkReport) -> str:
        """把报告渲染成英文可归档的 Markdown 表格。

        Args:
            report: 本次基准报告。

        Returns:
            Markdown 文本。
        """
        lines = [
            f"# IK benchmark {report.generated_at}",
            "",
            f"- command: `{report.command}`",
            f"- python: {report.python_version}",
            f"- platform: {report.platform}",
            "",
            "| scenario | bones | Python e2e (s) | Python IK share |"
            " Native e2e (s) | Native IK share | e2e speedup | IK speedup |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        lines.extend(
            f"| {case.label} | {case.bones} | {case.python_total:.4f} | "
            f"{case.python_ik_ratio:.1f}% | {case.native_total:.4f} | "
            f"{case.native_ik_ratio:.1f}% | {case.e2e_speedup:.2f}x | "
            f"{case.ik_speedup:.2f}x |"
            for case in report.cases
        )
        if report.trend is not None:
            lines.extend(
                [
                    "",
                    "| compatibility path | 80 evaluations (s) |",
                    "| --- | --- |",
                    f"| Python | {report.trend.python_total:.4f} |",
                    f"| Cython (5-argument) | {report.trend.cython_total:.4f} |",
                ]
            )
        lines.extend(
            [
                "",
                "Single-process trend measurement on one machine; not a cross-platform",
                "performance promise. Re-run this script to reproduce it.",
                "",
            ]
        )
        return "\n".join(lines)

    @staticmethod
    def _print_summary(report: IkBenchmarkReport, run_dir: Path) -> None:
        """在控制台打印摘要与报告路径。

        Args:
            report: 本次基准报告。
            run_dir: 报告所在目录。
        """
        sys.stdout.write(f"Python {report.python_version} | {report.platform}\n")
        for case in report.cases:
            sys.stdout.write(
                f"[{case.label}] bones={case.bones} "
                f"Python={case.python_total:.4f}s "
                f"Native={case.native_total:.4f}s "
                f"e2e={case.e2e_speedup:.2f}x IK={case.ik_speedup:.2f}x\n"
            )
        if report.trend is not None:
            sys.stdout.write(
                f"[compatibility-80x] Python={report.trend.python_total:.4f}s "
                f"Cython={report.trend.cython_total:.4f}s\n"
            )
        sys.stdout.write(f"报告目录: {run_dir}\n")


def main() -> int:
    """脚本入口。"""
    return BenchmarkIk().run()


if __name__ == "__main__":
    raise SystemExit(main())
