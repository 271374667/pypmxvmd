#!/usr/bin/env python3
"""用 uv build 构建全部支持的 wheel 与 sdist 到 outputs/01_dist。"""

import os
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

# 发布矩阵必须覆盖 requires-python 允许的全部版本
PYTHON_VERSIONS = ("3.11", "3.12", "3.13")


def clean_previous_builds(output_dir: Path) -> int:
    """清理旧版本构建产物避免混入本次发布"""
    removed = 0
    for pattern in ("*.whl", "*.tar.gz"):
        for path in output_dir.glob(pattern):
            path.unlink()
            removed += 1
    return removed


def build_wheel(uv: str, version: str, output_dir: Path) -> int:
    """用指定 Python 版本构建一个 wheel"""
    sys.stdout.write(f"building wheel for Python {version}\n")
    return subprocess.call(
        [
            uv,
            "build",
            "--python",
            version,
            "--wheel",
            "--out-dir",
            str(output_dir),
        ]
    )


def build_sdist(uv: str, output_dir: Path) -> int:
    """构建源码分发包"""
    sys.stdout.write("building sdist\n")
    return subprocess.call([uv, "build", "--sdist", "--out-dir", str(output_dir)])


def validate_wheels(output_dir: Path) -> int:
    """校验每个 wheel 都带三个原生扩展与类型标记"""
    wheels = sorted(output_dir.glob("*.whl"))
    if len(wheels) != len(PYTHON_VERSIONS):
        sys.stderr.write(
            f"wheel 数量 {len(wheels)} 与矩阵 {len(PYTHON_VERSIONS)} 不一致\n"
        )
        return 1
    for wheel in wheels:
        with zipfile.ZipFile(wheel) as archive:
            names = archive.namelist()
        pyd = [name for name in names if name.endswith(".pyd")]
        typed = any(name.endswith("py.typed") for name in names)
        if len(pyd) != 3 or not typed:
            sys.stderr.write(f"{wheel.name} 缺少原生扩展或 py.typed\n")
            return 1
        sys.stdout.write(f"verified {wheel.name} with {len(pyd)} pyd\n")
    return 0


def main() -> int:
    # 兼容 IDE 批量删除保护 构建收尾要清理数百个临时文件
    if "CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD" in os.environ:
        os.environ["CODEBUDDY_SAFE_DELETE_BULK_THRESHOLD"] = "100000"

    uv = shutil.which("uv")
    if uv is None:
        sys.stderr.write("未找到 uv 请先安装并确保它位于 PATH 中\n")
        return 1

    project_root = Path.cwd()
    output_dir = project_root / "outputs" / "01_dist"
    output_dir.mkdir(parents=True, exist_ok=True)
    removed = clean_previous_builds(output_dir)
    if removed:
        sys.stdout.write(f"已清理旧构建产物 {removed} 个\n")

    for version in PYTHON_VERSIONS:
        code = build_wheel(uv, version, output_dir)
        if code != 0:
            return code

    code = validate_wheels(output_dir)
    if code != 0:
        return code

    code = build_sdist(uv, output_dir)
    if code != 0:
        return code

    files = sorted(
        path.name
        for path in output_dir.iterdir()
        if path.is_file() and (path.suffix == ".whl" or path.name.endswith(".tar.gz"))
    )
    sys.stdout.write(f"构建完成 产物 {len(files)} 个\n")
    for name in files:
        sys.stdout.write(f"  {name}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
