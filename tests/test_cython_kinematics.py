"""验证 IK 求值器的 Cython 加速路径与自动回退。"""

from math import pi
from time import perf_counter

import pytest

from pypmxvmd import PmxPoseEvaluator, PmxPoseInput, PmxSkeleton
from pypmxvmd.common.kinematics import pmx_pose_evaluator
from pypmxvmd.common.models.pmx import BoneFlags, PmxBone, PmxBoneIkLink, PmxModel

try:
    from pypmxvmd.common.kinematics._fast_pmx_ik_solver import (
        PmxIkSolver as _CompiledPmxIkSolver,
    )
except (ImportError, OSError):
    _CompiledPmxIkSolver = None


def _folding_model() -> PmxModel:
    """构造需要多轮求解的两节 IK 链。"""
    model = PmxModel()
    model.bones = [
        PmxBone("支点"),
        PmxBone("铰链", parent_index=0, position=[1, 0, 0]),
        PmxBone("末端", parent_index=1, position=[2, 0, 0]),
        PmxBone(
            "控制",
            position=[1.5, 0, 0],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=2,
            ik_loop_count=150,
            ik_angle_limit=0.3,
            ik_links=[
                PmxBoneIkLink(1, [0, 0, -pi], [0, 0, 0]),
                PmxBoneIkLink(0),
            ],
        ),
    ]
    return model


def _two_axis_model() -> PmxModel:
    """构造带双活动轴角度限制的 IK 链。"""
    model = PmxModel()
    model.bones = [
        PmxBone("支点"),
        PmxBone("末端", parent_index=0, position=[0, 1, 0]),
        PmxBone(
            "控制",
            position=[0.2, 0.9, 0.3],
            bone_flags=BoneFlags(ik=True),
            ik_target_index=1,
            ik_loop_count=80,
            ik_angle_limit=0.2,
            ik_links=[PmxBoneIkLink(0, [-1, -1, 0.4], [1, 1, 0.4])],
        ),
    ]
    return model


def _evaluate(skeleton: PmxSkeleton, controller_index: int = 3):
    """以相同输入执行一次求值。"""
    return PmxPoseEvaluator(skeleton).evaluate(
        PmxPoseInput(ik_enabled={controller_index: True})
    )


def _assert_pose_equivalent(actual, expected) -> None:
    """逐项比较求值结果并为浮点变换保留窄容差。"""
    assert actual.skeleton_fingerprint == expected.skeleton_fingerprint
    assert actual.phase == expected.phase
    assert actual.dependencies == expected.dependencies
    assert actual.display_enabled == expected.display_enabled
    assert actual.bones.keys() == expected.bones.keys()
    for index, expected_bone in expected.bones.items():
        actual_bone = actual.bones[index]
        assert actual_bone.index == expected_bone.index
        assert actual_bone.rest_offset == expected_bone.rest_offset
        assert actual_bone.animation_delta == expected_bone.animation_delta
        assert actual_bone.status == expected_bone.status
        assert actual_bone.diagnostics == expected_bone.diagnostics
        for actual_transform, expected_transform in (
            (actual_bone.local_transform, expected_bone.local_transform),
            (actual_bone.model_transform, expected_bone.model_transform),
            (actual_bone.scene_transform, expected_bone.scene_transform),
        ):
            assert (actual_transform is None) is (expected_transform is None)
            if actual_transform is not None and expected_transform is not None:
                assert actual_transform.translation == pytest.approx(
                    expected_transform.translation, abs=1e-12
                )
                assert actual_transform.rotation == pytest.approx(
                    expected_transform.rotation, abs=1e-12
                )
    assert len(actual.ik_results) == len(expected.ik_results)
    for actual_ik, expected_ik in zip(
        actual.ik_results, expected.ik_results, strict=True
    ):
        assert actual_ik.controller_index == expected_ik.controller_index
        assert actual_ik.target_index == expected_ik.target_index
        assert actual_ik.enabled == expected_ik.enabled
        assert actual_ik.enable_source == expected_ik.enable_source
        assert actual_ik.iterations == expected_ik.iterations
        assert actual_ik.stop_reason == expected_ik.stop_reason
        assert actual_ik.affected_bones == expected_ik.affected_bones
        for actual_residual, expected_residual in (
            (actual_ik.initial_residual, expected_ik.initial_residual),
            (actual_ik.final_residual, expected_ik.final_residual),
            (actual_ik.best_residual, expected_ik.best_residual),
        ):
            assert (actual_residual is None) is (expected_residual is None)
            if actual_residual is not None and expected_residual is not None:
                assert actual_residual == pytest.approx(expected_residual, abs=1e-12)


def test_cython_runtime_failure_restores_state_and_uses_python(monkeypatch) -> None:
    """求解失败后恢复已变更姿态并由 Python 路径继续完成求值。"""
    skeleton = PmxSkeleton.compile(_folding_model())
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = _evaluate(skeleton)

    class FailingSolver:
        def __init__(
            self, rotations, position, local_rotation, parent_rotation, update
        ):
            self._rotations = rotations
            self._update = update

        def solve(self, chain, affected, source, tolerance):
            link_index = chain.ik_links[0].bone_index
            self._rotations[link_index] = (0.0, 0.0, 1.0, 0.0)
            self._update(link_index)
            raise RuntimeError("模拟 Cython 求解中断")

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", FailingSolver)

    actual = _evaluate(skeleton)

    assert actual == expected


@pytest.mark.cython
@pytest.mark.parametrize(
    ("model_factory", "controller_index"),
    [(_folding_model, 3), (_two_axis_model, 2)],
    ids=("folding-chain", "two-axis-limits"),
)
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_compiled_ik_solver_matches_python_result(
    monkeypatch, model_factory, controller_index
) -> None:
    """实际 Cython 求解路径与纯 Python 求解结果一致。"""
    skeleton = PmxSkeleton.compile(model_factory())
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = _evaluate(skeleton, controller_index)
    compiled_solver = _CompiledPmxIkSolver
    assert compiled_solver is not None
    calls = 0
    native_errors: list[Exception] = []

    class TrackingSolver:
        def __init__(
            self, rotations, position, local_rotation, parent_rotation, update
        ):
            self._solver = compiled_solver(
                rotations, position, local_rotation, parent_rotation, update
            )

        def solve(self, chain, affected, source, tolerance):
            nonlocal calls
            calls += 1
            try:
                return self._solver.solve(chain, affected, source, tolerance)
            except Exception as exc:
                native_errors.append(exc)
                raise

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", TrackingSolver)

    actual = _evaluate(skeleton, controller_index)

    assert calls == 1
    assert not native_errors
    assert type(actual.ik_results[0]) is type(expected.ik_results[0])
    _assert_pose_equivalent(actual, expected)


@pytest.mark.cython
@pytest.mark.benchmark
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_ik_cython_benchmark_trend(monkeypatch) -> None:
    """串行比较相同 IK 姿态在 Python 与 Cython 路径的耗时趋势。"""
    skeleton = PmxSkeleton.compile(_folding_model())
    pose = PmxPoseInput(ik_enabled={3: True})
    python_evaluator = PmxPoseEvaluator(skeleton)
    compiled_solver = _CompiledPmxIkSolver
    assert compiled_solver is not None
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    start = perf_counter()
    python_result = None
    for _ in range(80):
        python_result = python_evaluator.evaluate(pose)
    python_time = perf_counter() - start

    native_calls = 0
    native_errors: list[Exception] = []

    class TrackingSolver:
        def __init__(
            self, rotations, position, local_rotation, parent_rotation, update
        ):
            self._solver = compiled_solver(
                rotations, position, local_rotation, parent_rotation, update
            )

        def solve(self, chain, affected, source, tolerance):
            nonlocal native_calls
            native_calls += 1
            try:
                return self._solver.solve(chain, affected, source, tolerance)
            except Exception as exc:
                native_errors.append(exc)
                raise

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", TrackingSolver)
    cython_evaluator = PmxPoseEvaluator(skeleton)
    start = perf_counter()
    cython_result = None
    for _ in range(80):
        cython_result = cython_evaluator.evaluate(pose)
    cython_time = perf_counter() - start

    assert native_calls == 80
    assert not native_errors
    assert cython_result is not None
    assert python_result is not None
    _assert_pose_equivalent(cython_result, python_result)
    assert python_time >= 0.0
    assert cython_time >= 0.0
    print(  # noqa: T201  # 性能趋势需直接输出到 pytest 控制台
        f"IK trend: Python={python_time:.4f}s Cython={cython_time:.4f}s"
    )
