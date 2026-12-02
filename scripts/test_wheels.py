#!/usr/bin/env python3
"""对 outputs/01_dist 中每个 wheel 做隔离安装与定向回归测试。"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DIST_DIR = PROJECT_ROOT / "outputs" / "01_dist"
DEFAULT_WORK_ROOT = PROJECT_ROOT / "outputs" / "02_build" / "wheel-tests"
TARGET_TESTS = (
    PROJECT_ROOT / "tests" / "test_cython_kinematics.py",
    PROJECT_ROOT / "tests" / "test_cython_parsers.py",
    PROJECT_ROOT / "tests" / "test_pmx_kinematics.py",
)
TEST_MARKER_EXPRESSION = "not benchmark"
SMOKE_SOURCE = """
import pypmxvmd
from pypmxvmd.common.io import _fast_binary
from pypmxvmd.common.kinematics import pmx_pose_evaluator
from pypmxvmd.common.parsers import _fast_pmx, _fast_vmd

loaded = (_fast_binary, _fast_pmx, _fast_vmd)
assert loaded, "原生扩展未加载"
assert "site-packages" in pypmxvmd.__file__, pypmxvmd.__file__
assert pmx_pose_evaluator._CythonPmxIkSolver is not None, "缺少 IK 兼容求解入口"
assert pmx_pose_evaluator._NativeIkWorkspace is not None, "缺少常驻 IK 工作缓冲"
print(f"{pypmxvmd.__version__} {pypmxvmd.__file__}")
"""
_WHEEL_PATTERN = re.compile(
    r"^pypmxvmd-(?P<version>[^-]+)-cp(?P<tag>\d+)-cp(?P=tag)-win_amd64\.whl$"
)
_PASSED_PATTERN = re.compile(r"(?P<count>\d+) passed")


@dataclass(frozen=True, slots=True)
class _WheelOutcome:
    """保存单个 wheel 的验证结论。"""

    wheel: str
    python_version: str
    installed_version: str
    passed: int
    returncode: int
    log_path: Path


class TestWheels:
    """在独立环境中安装每个 wheel 并运行定向回归测试。

    Attributes:
        dist_dir: 待验证的分发目录, 默认 `outputs/01_dist`。
        work_root: 虚拟环境与日志的工作根目录。
    """

    def __init__(
        self,
        dist_dir: Path = DEFAULT_DIST_DIR,
        work_root: Path = DEFAULT_WORK_ROOT,
    ) -> None:
        """初始化 wheel 验证器。

        Args:
            dist_dir: 存放 wheel 的目录。
            work_root: 每个版本独立虚拟环境与日志的根目录。
        """
        self._dist_dir = dist_dir
        self._work_root = work_root

    def run(self) -> int:
        """逐个 wheel 安装并验证。

        Returns:
            进程退出码, 全部通过返回 0。

        Note:
            测试在空工作目录下用已安装的 wheel 运行, 避免仓库内的源码包
            遮蔽 site-packages 中的安装结果。
        """
        uv = shutil.which("uv")
        if uv is None:
            sys.stderr.write("未找到 uv 请先安装并确保它位于 PATH 中\n")
            return 1
        wheels = self._discover()
        if not wheels:
            sys.stderr.write(f"{self._dist_dir} 中没有可验证的 wheel\n")
            return 1
        self._work_root.mkdir(parents=True, exist_ok=True)
        outcomes = [
            self._verify_wheel(uv, wheel, python_version)
            for wheel, python_version in wheels
        ]
        return self._report(outcomes)

    def _discover(self) -> list[tuple[Path, str]]:
        """按解释器标签升序发现 wheel 与对应 Python 版本。

        Returns:
            `(wheel 路径, Python 版本)` 列表。
        """
        found: list[tuple[Path, str]] = []
        for wheel in sorted(self._dist_dir.glob("pypmxvmd-*.whl")):
            match = _WHEEL_PATTERN.match(wheel.name)
            if match is None:
                sys.stderr.write(f"跳过无法识别的 wheel: {wheel.name}\n")
                continue
            tag = match.group("tag")
            found.append((wheel, f"{tag[0]}.{tag[1:]}"))
        return found

    def _verify_wheel(self, uv: str, wheel: Path, python_version: str) -> _WheelOutcome:
        """在一个独立虚拟环境中安装并测试单个 wheel。

        Args:
            uv: uv 可执行文件路径。
            wheel: 待验证的 wheel。
            python_version: 该 wheel 对应的 Python 版本。

        Returns:
            该 wheel 的验证结论。
        """
        work_dir = self._work_root / wheel.stem
        if work_dir.exists():
            shutil.rmtree(work_dir)
        work_dir.mkdir(parents=True)
        logs_dir = work_dir / "logs"
        logs_dir.mkdir()
        venv_dir = work_dir / "venv"
        sys.stdout.write(f"== {wheel.name} (Python {python_version}) ==\n")
        if (
            self._run_logged(
                [uv, "venv", "--python", python_version, str(venv_dir)],
                work_dir,
                logs_dir / "venv.log",
            )
            != 0
        ):
            return _WheelOutcome(
                wheel.name, python_version, "", 0, 1, logs_dir / "venv.log"
            )
        interpreter = (
            venv_dir / "Scripts" / "python.exe"
            if os.name == "nt"
            else venv_dir / "bin" / "python"
        )
        install = self._run_logged(
            [
                uv,
                "pip",
                "install",
                "--python",
                str(interpreter),
                str(wheel),
                "pytest",
                "pytest-xdist",
            ],
            work_dir,
            logs_dir / "install.log",
        )
        if install != 0:
            return _WheelOutcome(
                wheel.name, python_version, "", 0, 1, logs_dir / "install.log"
            )
        smoke_log = logs_dir / "smoke.log"
        smoke = self._run_logged(
            [str(interpreter), "-c", SMOKE_SOURCE], work_dir, smoke_log
        )
        if smoke != 0:
            return _WheelOutcome(wheel.name, python_version, "", 0, 1, smoke_log)
        installed_version = self._tail(smoke_log).split(" ")[0]
        pytest_log = logs_dir / "pytest.log"
        code = self._run_logged(
            [
                str(interpreter),
                "-m",
                "pytest",
                *(str(path) for path in TARGET_TESTS),
                "-m",
                TEST_MARKER_EXPRESSION,
                "-p",
                "no:cacheprovider",
            ],
            work_dir,
            pytest_log,
        )
        passed_match = _PASSED_PATTERN.search(self._tail(pytest_log, lines=2))
        passed = int(passed_match.group("count")) if passed_match else 0
        return _WheelOutcome(
            wheel.name, python_version, installed_version, passed, code, pytest_log
        )

    @staticmethod
    def _run_logged(command: list[str], cwd: Path, log_path: Path) -> int:
        """执行命令并把合并输出写入日志文件。

        Args:
            command: 命令与参数列表。
            cwd: 子进程工作目录。
            log_path: 输出日志路径。

        Returns:
            子进程退出码。
        """
        process = subprocess.run(
            command,
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            check=False,
        )
        log_path.write_text(
            f"$ {' '.join(command)}\n\n{process.stdout}\n{process.stderr}",
            encoding="utf-8",
        )
        return process.returncode

    @staticmethod
    def _tail(log_path: Path, lines: int = 1) -> str:
        """读取日志末尾若干行。

        Args:
            log_path: 日志路径。
            lines: 需要读取的行数。

        Returns:
            末尾行文本; 日志缺失时返回空串。
        """
        if not log_path.is_file():
            return ""
        content = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        return "\n".join(content[-lines:])

    @staticmethod
    def _report(outcomes: list[_WheelOutcome]) -> int:
        """打印逐 wheel 结论并返回总退出码。

        Args:
            outcomes: 各 wheel 验证结论。

        Returns:
            全部通过返回 0, 否则 1。
        """
        failures = 0
        for outcome in outcomes:
            status = "通过" if outcome.returncode == 0 else "失败"
            if outcome.returncode != 0:
                failures += 1
            sys.stdout.write(
                f"[{status}] {outcome.wheel} | Python {outcome.python_version} | "
                f"version={outcome.installed_version or '未安装'} | "
                f"passed={outcome.passed} | log={outcome.log_path}\n"
            )
        sys.stdout.write(
            f"合计 {len(outcomes)} 个 wheel, 通过 {len(outcomes) - failures} 个\n"
        )
        return 0 if failures == 0 else 1


def main() -> int:
    """脚本入口。"""
    return TestWheels().run()


if __name__ == "__main__":
    raise SystemExit(main())
