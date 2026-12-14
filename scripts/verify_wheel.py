#!/usr/bin/env python3
"""校验发布包中包含所需的原生扩展和集成资源。"""

import sys
import tarfile
import tomllib
from pathlib import Path
from zipfile import ZipFile

from build_wheels import PYTHON_VERSIONS

from pypmxvmd import __version__

EXPECTED_EXTENSIONS = (
    "pypmxvmd/common/io/_fast_binary",
    "pypmxvmd/common/parsers/_fast_vmd",
    "pypmxvmd/common/parsers/_fast_pmx",
    "pypmxvmd/common/kinematics/_fast_pmx_ik_solver",
)
EXPECTED_WHEEL_FILES = (
    "pypmxvmd/py.typed",
    "pypmxvmd/common/pmx/legacy_patch.py",
    "pypmxvmd/common/kinematics/_fast_pmx_ik_solver.pyi",
)
EXPECTED_SDIST_SUFFIXES = (
    "/README.md",
    "/CHANGELOG.md",
    "/docs/API.md",
    "/docs/API_CN.md",
    "/pypmxvmd/common/kinematics/_fast_pmx_ik_solver.pyx",
    "/pypmxvmd/common/kinematics/_fast_pmx_ik_solver.pyi",
    "/pypmxvmd/common/pmx/legacy_patch.py",
    "/tests/test_pmx_legacy_patch.py",
)
EXPECTED_PUBLIC_EXPORTS = (
    "verify_legacy_patch_engines",
    "write_legacy_patches",
)
PROJECT_METADATA_PATH = Path(__file__).resolve().parents[1] / "pyproject.toml"


def _python_specifiers(metadata: str) -> tuple[str, ...]:
    """提取并规范化分发元数据中的 Python 版本范围。"""
    value = next(
        (
            line.partition(":")[2].strip()
            for line in metadata.splitlines()
            if line.startswith("Requires-Python:")
        ),
        "",
    )
    return tuple(
        sorted(specifier.strip() for specifier in value.split(",") if specifier)
    )


def verify_distributions(dist_dir: Path) -> int:
    """校验全部 Python wheel、源码包与当前版本说明。"""
    project_metadata = tomllib.loads(PROJECT_METADATA_PATH.read_text(encoding="utf-8"))
    expected_python_versions = tuple(
        sorted(project_metadata["project"]["requires-python"].split(","))
    )
    wheels = sorted(dist_dir.glob("*.whl"))
    if not wheels:
        sys.stdout.write(f"No wheel found in {dist_dir}\n")
        return 1
    sdists = sorted(dist_dir.glob("*.tar.gz"))
    expected_wheel_names = {
        f"pypmxvmd-{__version__}-cp{version.replace('.', '')}-"
        f"cp{version.replace('.', '')}-win_amd64.whl"
        for version in PYTHON_VERSIONS
    }
    actual_wheel_names = {wheel.name for wheel in wheels}
    expected_sdist_name = f"pypmxvmd-{__version__}.tar.gz"
    notes = dist_dir / f"release-notes-v{__version__}.md"
    if actual_wheel_names != expected_wheel_names:
        sys.stdout.write(
            "Wheel matrix mismatch; "
            f"missing={sorted(expected_wheel_names - actual_wheel_names)}, "
            f"unexpected={sorted(actual_wheel_names - expected_wheel_names)}\n"
        )
        return 1
    if [sdist.name for sdist in sdists] != [expected_sdist_name]:
        sys.stdout.write(
            f"Expected only {expected_sdist_name}, found "
            f"{[sdist.name for sdist in sdists]}\n"
        )
        return 1
    if not notes.is_file():
        sys.stdout.write(f"Missing English release notes: {notes}\n")
        return 1
    if notes.read_text(encoding="utf-8").splitlines()[:1] != [
        f"# PyPMXVMD {__version__}"
    ]:
        sys.stdout.write(f"Invalid release notes title or version: {notes.name}\n")
        return 1

    for wheel in wheels:
        with ZipFile(wheel) as archive:
            names = archive.namelist()
            init_source = archive.read("pypmxvmd/__init__.py").decode("utf-8")
            metadata_names = [
                name for name in names if name.endswith(".dist-info/METADATA")
            ]
            metadata = (
                archive.read(metadata_names[0]).decode("utf-8")
                if len(metadata_names) == 1
                else ""
            )

        missing = [
            module
            for module in EXPECTED_EXTENSIONS
            if not any(
                name.startswith(module) and name.endswith((".pyd", ".so"))
                for name in names
            )
        ]
        missing.extend(name for name in EXPECTED_WHEEL_FILES if name not in names)
        missing.extend(
            f"public export {name}"
            for name in EXPECTED_PUBLIC_EXPORTS
            if name not in init_source
        )
        if (
            "Name: pypmxvmd" not in metadata
            or f"Version: {__version__}" not in metadata
        ):
            missing.append(f"wheel METADATA version {__version__}")
        wheel_python_versions = _python_specifiers(metadata)
        if wheel_python_versions != expected_python_versions:
            missing.append("wheel METADATA Requires-Python mismatch")

        if missing:
            sys.stdout.write(
                f"Distribution verification failed for {wheel.name}: {missing}\n"
            )
            return 1
        sys.stdout.write(f"Verified wheel: {wheel.name}\n")

    sdist = sdists[0]
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_names = archive.getnames()
    missing.extend(
        f"sdist:{suffix}"
        for suffix in EXPECTED_SDIST_SUFFIXES
        if not any(name.endswith(suffix) for name in sdist_names)
    )
    root_pkg_info = f"pypmxvmd-{__version__}/PKG-INFO"
    if root_pkg_info not in sdist_names:
        missing.append(f"sdist:{root_pkg_info}")
    else:
        with tarfile.open(sdist, "r:gz") as archive:
            pkg_info = archive.extractfile(root_pkg_info)
            metadata = "" if pkg_info is None else pkg_info.read().decode("utf-8")
        if f"Version: {__version__}" not in metadata:
            missing.append(f"sdist:Version {__version__}")
        sdist_python_versions = _python_specifiers(metadata)
        if sdist_python_versions != expected_python_versions:
            missing.append("sdist:Requires-Python mismatch")

    if missing:
        sys.stdout.write(
            f"Distribution verification failed for {sdist.name}: {missing}\n"
        )
        return 1

    sys.stdout.write(
        f"Verified release distributions: {len(wheels)} wheels, "
        f"{sdist.name}, {notes.name}\n"
    )
    return 0


def verify_wheel(dist_dir: Path) -> int:
    """通过兼容入口校验分发产物。"""
    return verify_distributions(dist_dir)


if __name__ == "__main__":
    directory = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    raise SystemExit(verify_wheel(directory))
