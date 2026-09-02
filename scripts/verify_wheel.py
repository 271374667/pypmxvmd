#!/usr/bin/env python3
"""Verify release distributions contain native and W10 integration assets."""

import sys
import tarfile
from pathlib import Path
from zipfile import ZipFile

EXPECTED_EXTENSIONS = (
    "pypmxvmd/common/io/_fast_binary",
    "pypmxvmd/common/parsers/_fast_vmd",
    "pypmxvmd/common/parsers/_fast_pmx",
)
EXPECTED_WHEEL_FILES = (
    "pypmxvmd/py.typed",
    "pypmxvmd/common/pmx/legacy_patch.py",
)
EXPECTED_SDIST_SUFFIXES = (
    "/README.md",
    "/docs/API.md",
    "/docs/API_CN.md",
    "/pypmxvmd/common/pmx/legacy_patch.py",
    "/tests/test_pmx_legacy_patch.py",
)
EXPECTED_PUBLIC_EXPORTS = (
    "verify_legacy_patch_engines",
    "write_legacy_patches",
)


def verify_distributions(dist_dir: Path) -> int:
    wheels = sorted(dist_dir.glob("*.whl"))
    if not wheels:
        print(f"No wheel found in {dist_dir}")
        return 1
    sdists = sorted(dist_dir.glob("*.tar.gz"))
    if not sdists:
        print(f"No source distribution found in {dist_dir}")
        return 1

    wheel = wheels[-1]
    with ZipFile(wheel) as archive:
        names = archive.namelist()
        init_source = archive.read("pypmxvmd/__init__.py").decode("utf-8")
        metadata_name = next(
            (name for name in names if name.endswith(".dist-info/METADATA")), None
        )
        metadata = (
            archive.read(metadata_name).decode("utf-8")
            if metadata_name is not None
            else ""
        )

    missing = [
        module
        for module in EXPECTED_EXTENSIONS
        if not any(
            name.startswith(module) and name.endswith((".pyd", ".so")) for name in names
        )
    ]
    missing.extend(name for name in EXPECTED_WHEEL_FILES if name not in names)
    missing.extend(
        f"public export {name}"
        for name in EXPECTED_PUBLIC_EXPORTS
        if name not in init_source
    )
    if "Name: pypmxvmd" not in metadata or "Version: " not in metadata:
        missing.append("valid wheel METADATA")

    sdist = sdists[-1]
    with tarfile.open(sdist, "r:gz") as archive:
        sdist_names = archive.getnames()
    missing.extend(
        f"sdist:{suffix}"
        for suffix in EXPECTED_SDIST_SUFFIXES
        if not any(name.endswith(suffix) for name in sdist_names)
    )

    if missing:
        print(
            f"Distribution verification failed for {wheel.name} / "
            f"{sdist.name}: {missing}"
        )
        return 1

    print(f"Verified release distributions: {wheel.name}, {sdist.name}")
    return 0


def verify_wheel(dist_dir: Path) -> int:
    """Backward-compatible wrapper for the historical script entry point."""
    return verify_distributions(dist_dir)


if __name__ == "__main__":
    directory = Path(sys.argv[1] if len(sys.argv) > 1 else "dist")
    raise SystemExit(verify_wheel(directory))
