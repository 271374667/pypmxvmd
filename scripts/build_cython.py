#!/usr/bin/env python3
"""就地构建并校验 PyPMXVMD 的所有 Cython 扩展。"""

import importlib
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
MODULES = (
    ("pypmxvmd.common.io._fast_binary", "FastBinaryReader"),
    ("pypmxvmd.common.parsers._fast_vmd", "parse_vmd_cython"),
    ("pypmxvmd.common.parsers._fast_pmx", "parse_pmx_cython"),
    ("pypmxvmd.common.kinematics._fast_pmx_ik_solver", "PmxIkSolver"),
)


def verify_compilation() -> bool:
    """校验每个预期符号都来自原生扩展。"""
    importlib.invalidate_caches()
    success = True

    for module_name, symbol in MODULES:
        try:
            module = importlib.import_module(module_name)
        except (ImportError, OSError, RuntimeError) as exc:
            sys.stdout.write(f"[FAIL] {module_name}: {exc}\n")
            success = False
            continue

        module_path = Path(module.__file__ or "")
        native_module = module_path.suffix.lower() in {".pyd", ".so"}
        symbol_available = hasattr(module, symbol)
        if native_module and symbol_available:
            sys.stdout.write(f"[OK] {module_name}: {module_path.name}\n")
        else:
            sys.stdout.write(
                f"[FAIL] {module_name}: expected native module with symbol "
                f"{symbol}, got {module_path}\n"
            )
            success = False

    return success


def build_cython_modules() -> int:
    """运行共享的 setuptools 构建并校验其产物。"""
    command = [
        sys.executable,
        "setup.py",
        "build_ext",
        "--inplace",
        "--force",
    ]
    sys.stdout.write("Building PyPMXVMD Cython extensions...\n")
    completed = subprocess.run(command, cwd=ROOT_DIR, check=False)
    if completed.returncode:
        return completed.returncode

    if str(ROOT_DIR) not in sys.path:
        sys.path.insert(0, str(ROOT_DIR))
    return 0 if verify_compilation() else 1


if __name__ == "__main__":
    raise SystemExit(build_cython_modules())
