#!/usr/bin/env python3
import os
import subprocess
import sys
from pathlib import Path

# 发布矩阵与 pyproject.toml 的 requires-python >= 3.11 保持一致
WHEEL_TARGETS = "cp311-win_amd64 cp312-win_amd64 cp313-win_amd64"


def main() -> int:
    project_root = Path.cwd()
    output_dir = project_root / "outputs" / "01_dist"
    output_dir.mkdir(parents=True, exist_ok=True)
    cache_dir = project_root / ".cache" / "pip"
    cache_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("CIBW_PIP_CACHE_DIR", str(cache_dir))
    pip_cache_env = f'PIP_CACHE_DIR="{cache_dir}"'
    existing_cibw_env = os.environ.get("CIBW_ENVIRONMENT", "").strip()
    if pip_cache_env not in existing_cibw_env:
        os.environ["CIBW_ENVIRONMENT"] = f"{existing_cibw_env} {pip_cache_env}".strip()

    os.environ["CIBW_PLATFORM"] = "windows"
    os.environ["CIBW_BUILD"] = WHEEL_TARGETS

    cmd = [
        sys.executable,
        "-m",
        "cibuildwheel",
        "--platform",
        "windows",
        "--output-dir",
        str(output_dir),
    ]
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
