"""统一修改 PyPMXVMD 的版本号，并保持所有声明位置一致。

用法：
    python scripts/change_version.py 2.8.1
    python scripts/change_version.py 2.8.1 --dry-run
    python scripts/change_version.py --check
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

_VERSION_BODY = r"\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.\-]+)?"
_SEMVER = re.compile(rf"^{_VERSION_BODY}$")


class VersionChangeError(RuntimeError):
    """版本号修改过程中的可预期错误。"""


@dataclass(frozen=True, slots=True)
class VersionTarget:
    """一个版本号声明位置及其定位规则。

    Attributes:
        relative_path: 相对项目根的文件路径。
        pattern: 带 `version` 命名组的定位正则。
    """

    relative_path: str
    pattern: re.Pattern[str]

    def locate(self, text: str) -> re.Match[str]:
        """定位文件中唯一的版本号声明。

        Args:
            text: 文件文本内容。

        Returns:
            匹配到的版本号位置。

        Raises:
            VersionChangeError: 未找到版本号，或匹配到多处。
        """
        matches = list(self.pattern.finditer(text))
        if not matches:
            raise VersionChangeError(f"{self.relative_path} 中未找到版本号声明")
        if len(matches) > 1:
            raise VersionChangeError(
                f"{self.relative_path} 中匹配到 {len(matches)} 处版本号声明，"
                "需先人工收敛为一处"
            )
        return matches[0]


class ChangeVersion:
    """版本号统一修改入口。"""

    def __init__(self, root: Path) -> None:
        """初始化修改器。

        Args:
            root: 项目根目录。
        """
        self._root = root
        self._targets = self._build_targets()

    @staticmethod
    def validate(version: str) -> str:
        """校验语义化版本号。

        Args:
            version: 候选版本号。

        Returns:
            校验通过的版本号。

        Raises:
            VersionChangeError: 版本号格式不合法。
        """
        if not _SEMVER.match(version):
            raise VersionChangeError(f"版本号格式不合法：{version}")
        return version

    @staticmethod
    def _build_targets() -> tuple[VersionTarget, ...]:
        """返回全部需要同步的版本号声明位置。"""
        return (
            VersionTarget(
                "pyproject.toml",
                re.compile(r'(?m)^version = "(?P<version>[^"]+)"'),
            ),
            VersionTarget(
                "pypmxvmd/__init__.py",
                re.compile(r'(?m)^__version__ = "(?P<version>[^"]+)"'),
            ),
            VersionTarget(
                "uv.lock",
                re.compile(
                    r"(?m)^\[\[package\]\]\r?\n"
                    r'name = "pypmxvmd"\r?\n'
                    r'version = "(?P<version>[^"]+)"'
                ),
            ),
            VersionTarget(
                "AGENTS.md",
                re.compile(r"\| `pypmxvmd` (?P<version>" + _VERSION_BODY + r") \|"),
            ),
            VersionTarget(
                "README.md",
                re.compile(
                    r"badge/version-(?P<version>" + _VERSION_BODY + r")-orange\.svg"
                ),
            ),
            VersionTarget(
                "docs/API.md",
                re.compile(r"\*\*Version\*\*: (?P<version>" + _VERSION_BODY + r")"),
            ),
            VersionTarget(
                "docs/API_CN.md",
                re.compile(r"\*\*版本\*\*: (?P<version>" + _VERSION_BODY + r")"),
            ),
            VersionTarget(
                ".agents/ARCHITECTURE.md",
                re.compile(r"适用版本: `(?P<version>" + _VERSION_BODY + r")`"),
            ),
        )

    def _read(self, target: VersionTarget) -> tuple[Path, str]:
        """读取目标文件并保持原始字节内容。

        Args:
            target: 目标声明位置。

        Returns:
            文件路径与 UTF-8 文本。

        Raises:
            VersionChangeError: 文件不存在或不是合法 UTF-8。
        """
        path = self._root / target.relative_path
        if not path.is_file():
            raise VersionChangeError(f"缺少文件：{target.relative_path}")
        try:
            return path, path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise VersionChangeError(
                f"{target.relative_path} 不是合法 UTF-8：{error}"
            ) from error

    def _current(self, target: VersionTarget) -> str:
        """读取单个目标当前的版本号。

        Args:
            target: 目标声明位置。

        Returns:
            当前版本号。
        """
        _, text = self._read(target)
        match = target.locate(text)
        return text[match.start("version") : match.end("version")]

    def plan(self, version: str) -> list[tuple[str, str]]:
        """计算替换计划但不写文件。

        Args:
            version: 目标版本号。

        Returns:
            (相对路径, 当前版本号) 列表。

        Raises:
            VersionChangeError: 版本号不合法或存在无法唯一确定的位置。
        """
        self.validate(version)
        return [
            (target.relative_path, self._current(target)) for target in self._targets
        ]

    def apply(self, version: str) -> list[str]:
        """把所有声明位置改为目标版本号。

        先定位全部文件再统一写入，定位失败时不修改任何文件。

        Args:
            version: 目标版本号。

        Returns:
            实际发生变化的描述列表。

        Raises:
            VersionChangeError: 版本号不合法或存在无法唯一确定的位置。
        """
        self.validate(version)
        staged: list[tuple[Path, str, re.Match[str]]] = []
        for target in self._targets:
            path, text = self._read(target)
            staged.append((path, text, target.locate(text)))

        changed: list[str] = []
        for path, text, match in staged:
            start, end = match.start("version"), match.end("version")
            old = text[start:end]
            if old == version:
                continue
            new_text = text[:start] + version + text[end:]
            path.write_bytes(new_text.encode("utf-8"))
            changed.append(f"{path.name}: {old} -> {version}")
        return changed

    def check(self) -> tuple[str, list[str]]:
        """校验各声明位置的版本号是否一致。

        Returns:
            以 `pyproject.toml` 为基准的版本号，以及不一致项列表。
        """
        versions = [
            (target.relative_path, self._current(target)) for target in self._targets
        ]
        baseline = versions[0][1]
        mismatches = [
            f"{relative_path}: {value}"
            for relative_path, value in versions
            if value != baseline
        ]
        return baseline, mismatches

    def sync_environment(self) -> bool:
        """运行 uv sync 刷新已安装包元数据。

        Returns:
            是否成功执行同步。
        """
        uv = shutil.which("uv")
        if uv is None:
            sys.stderr.write("[change_version] 未找到 uv，跳过环境同步\n")
            return False
        result = subprocess.run([uv, "sync"], cwd=self._root, check=False)
        return result.returncode == 0

    @classmethod
    def main(cls, argv: list[str] | None = None) -> int:
        """命令行入口。

        Args:
            argv: 命令行参数，默认取 `sys.argv[1:]`。

        Returns:
            进程退出码。
        """
        parser = argparse.ArgumentParser(
            prog="change_version.py",
            description="统一修改 PyPMXVMD 的版本号并保持各声明位置一致。",
        )
        parser.add_argument("version", nargs="?", help="目标版本号，例如 2.8.1")
        parser.add_argument(
            "--check", action="store_true", help="只校验各处版本号是否一致"
        )
        parser.add_argument(
            "--dry-run", action="store_true", help="只打印计划，不写文件"
        )
        parser.add_argument(
            "--no-sync", action="store_true", help="不运行 uv sync 刷新安装元数据"
        )
        parser.add_argument("--root", default=".", help="项目根目录，默认当前目录")
        args = parser.parse_args(argv)

        tool = cls(Path(args.root).resolve())
        try:
            if args.check:
                baseline, mismatches = tool.check()
                if mismatches:
                    sys.stderr.write(f"版本号不一致，基准 {baseline}：\n")
                    for item in mismatches:
                        sys.stderr.write(f"  {item}\n")
                    return 1
                sys.stdout.write(f"版本号一致：{baseline}\n")
                return 0

            if not args.version:
                parser.error("必须提供目标版本号，或使用 --check")

            if args.dry_run:
                for relative_path, current in tool.plan(args.version):
                    sys.stdout.write(f"{relative_path}: {current} -> {args.version}\n")
                return 0

            changed = tool.apply(args.version)
            if not changed:
                sys.stdout.write(f"已是目标版本：{args.version}\n")
            for item in changed:
                sys.stdout.write(f"{item}\n")
        except VersionChangeError as error:
            sys.stderr.write(f"[change_version] {error}\n")
            return 1

        if not args.no_sync and not tool.sync_environment():
            sys.stderr.write(
                "[change_version] 环境同步失败，请手动执行 uv sync 刷新元数据\n"
            )
            return 1
        sys.stdout.write(f"版本号已更新为 {args.version}\n")
        return 0


if __name__ == "__main__":
    raise SystemExit(ChangeVersion.main())
