"""性能基准测试 - 比较标准解析、快速解析和Cython优化解析的性能差异"""

import time
from pathlib import Path

from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.parsers.vmd_parser import VmdParser

# 检查Cython模块是否可用
try:
    from pypmxvmd.common.parsers._fast_pmx import (
        parse_pmx_cython,  # noqa: F401 —— 导入即检查扩展可用性
    )
    from pypmxvmd.common.parsers._fast_vmd import (
        parse_vmd_cython,  # noqa: F401 —— 导入即检查扩展可用性
    )

    CYTHON_AVAILABLE = True
except ImportError:
    CYTHON_AVAILABLE = False
    print("注意: Cython模块未编译，将跳过Cython基准测试")
    print("运行 'python scripts/build_cython.py' 编译Cython模块\n")


def benchmark_pmx_parser(pmx_file: str, iterations: int = 5):
    """基准测试PMX解析器"""
    print(f"\n{'=' * 60}")
    print(f"PMX 解析器基准测试: {Path(pmx_file).name}")
    print(f"{'=' * 60}")

    parser = PmxParser()

    # 测试纯Python解析（基准）
    print("\n[1. 纯Python解析 _parse_file_python()]")
    times = []
    for i in range(iterations):
        start = time.perf_counter()
        result = parser._parse_file_python(pmx_file, more_info=False)
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        print(f"  迭代 {i + 1}: {elapsed:.4f}s")

    avg_python = sum(times) / len(times)
    print(f"  平均时间: {avg_python:.4f}s")
    print(
        f"  顶点: {len(result.vertices)}, 面: {len(result.faces)}, 材质: {len(result.materials)}"
    )

    # 测试快速解析
    print("\n[2. 快速解析 parse_file_fast()]")
    times = []
    for i in range(iterations):
        start = time.perf_counter()
        result = parser.parse_file_fast(pmx_file, more_info=False)
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        print(f"  迭代 {i + 1}: {elapsed:.4f}s")

    avg_fast = sum(times) / len(times)
    print(f"  平均时间: {avg_fast:.4f}s")

    # 测试Cython优化解析
    avg_cython = None
    if CYTHON_AVAILABLE:
        print("\n[3. Cython优化解析 parse_file_cython()]")
        times = []
        for i in range(iterations):
            start = time.perf_counter()
            result = parser.parse_file_cython(pmx_file, more_info=False)
            elapsed = time.perf_counter() - start
            times.append(elapsed)
            print(f"  迭代 {i + 1}: {elapsed:.4f}s")

        avg_cython = sum(times) / len(times)
        print(f"  平均时间: {avg_cython:.4f}s")
        print(
            f"  顶点: {len(result.vertices)}, 面: {len(result.faces)}, 材质: {len(result.materials)}"
        )
    else:
        print("\n[3. Cython优化解析] - 跳过（未编译）")

    # 计算加速比
    print("\n[性能对比]")
    print(f"  纯Python:     {avg_python:.4f}s (基准)")
    print(f"  快速解析:     {avg_fast:.4f}s ({avg_python / avg_fast:.2f}x)")
    if avg_cython:
        print(f"  Cython优化:   {avg_cython:.4f}s ({avg_python / avg_cython:.2f}x)")

    return avg_python, avg_fast, avg_cython


def benchmark_vmd_parser(vmd_file: str, iterations: int = 5):
    """基准测试VMD解析器"""
    print(f"\n{'=' * 60}")
    print(f"VMD 解析器基准测试: {Path(vmd_file).name}")
    print(f"{'=' * 60}")

    parser = VmdParser()

    # 测试纯Python解析（基准）
    print("\n[1. 纯Python解析 _parse_file_python()]")
    times = []
    for i in range(iterations):
        start = time.perf_counter()
        result = parser._parse_file_python(vmd_file, more_info=False)
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        print(f"  迭代 {i + 1}: {elapsed:.4f}s")

    avg_python = sum(times) / len(times)
    print(f"  平均时间: {avg_python:.4f}s")
    print(f"  骨骼帧: {len(result.bone_frames)}, 变形帧: {len(result.morph_frames)}")

    # 测试快速解析
    print("\n[2. 快速解析 parse_file_fast()]")
    times = []
    for i in range(iterations):
        start = time.perf_counter()
        result = parser.parse_file_fast(vmd_file, more_info=False)
        elapsed = time.perf_counter() - start
        times.append(elapsed)
        print(f"  迭代 {i + 1}: {elapsed:.4f}s")

    avg_fast = sum(times) / len(times)
    print(f"  平均时间: {avg_fast:.4f}s")

    # 测试Cython优化解析
    avg_cython = None
    if CYTHON_AVAILABLE:
        print("\n[3. Cython优化解析 parse_file_cython()]")
        times = []
        for i in range(iterations):
            start = time.perf_counter()
            result = parser.parse_file_cython(vmd_file, more_info=False)
            elapsed = time.perf_counter() - start
            times.append(elapsed)
            print(f"  迭代 {i + 1}: {elapsed:.4f}s")

        avg_cython = sum(times) / len(times)
        print(f"  平均时间: {avg_cython:.4f}s")
        print(
            f"  骨骼帧: {len(result.bone_frames)}, 变形帧: {len(result.morph_frames)}"
        )
    else:
        print("\n[3. Cython优化解析] - 跳过（未编译）")

    # 计算加速比
    print("\n[性能对比]")
    print(f"  纯Python:     {avg_python:.4f}s (基准)")
    print(f"  快速解析:     {avg_fast:.4f}s ({avg_python / avg_fast:.2f}x)")
    if avg_cython:
        print(f"  Cython优化:   {avg_cython:.4f}s ({avg_python / avg_cython:.2f}x)")

    return avg_python, avg_fast, avg_cython


def main():
    print("PyPMXVMD 解析器性能基准测试")
    print("=" * 60)

    # TDA Miku PMX测试
    pmx_file = (
        Path(__file__).parent / "data" / "【Vtuber】TDA Miku" / "【Vtuber】TDA Miku.pmx"
    )

    if pmx_file.exists():
        benchmark_pmx_parser(str(pmx_file))
    else:
        print(f"PMX测试文件不存在: {pmx_file}")

    # 查找VMD文件进行测试
    vmd_files = list(Path(__file__).parent.glob("data/**/*.vmd"))
    if vmd_files:
        # 选择最大的VMD文件进行测试
        vmd_file = max(vmd_files, key=lambda f: f.stat().st_size)
        benchmark_vmd_parser(str(vmd_file))
    else:
        print("\n没有找到VMD测试文件")

    # 总结
    print("\n" + "=" * 60)
    print("基准测试完成")
    print("=" * 60)


if __name__ == "__main__":
    main()
