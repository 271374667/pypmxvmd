"""验证 IK 求值器的 Cython 加速路径与自动回退。"""

from math import pi
from time import perf_counter

import pytest

from pypmxvmd import (
    PmxPoseEvaluator,
    PmxPoseInput,
    PmxPoseOptions,
    PmxSkeleton,
    PmxTransform,
)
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


def _realistic_humanoid_model() -> tuple[PmxModel, dict[int, bool]]:
    """构造约 160 骨的合成人形模型, 含双腿 IK、脚趾旁支、普通/局部付与与固定轴。"""
    bones: list[PmxBone] = []

    def add(bone: PmxBone) -> int:
        bones.append(bone)
        return len(bones) - 1

    root = add(PmxBone("全ての親", position=[0.0, 0.0, 0.0]))
    center = add(PmxBone("センター", parent_index=root, position=[0.0, 10.0, 0.0]))
    waist = add(PmxBone("腰", parent_index=center, position=[0.0, 10.2, 0.0]))
    lower_body = add(PmxBone("下半身", parent_index=waist, position=[0.0, 10.0, 0.0]))
    upper_body = add(PmxBone("上半身", parent_index=waist, position=[0.0, 11.0, 0.0]))
    upper_body2 = add(
        PmxBone("上半身2", parent_index=upper_body, position=[0.0, 12.5, 0.0])
    )
    neck = add(PmxBone("首", parent_index=upper_body2, position=[0.0, 14.5, 0.0]))
    head = add(PmxBone("頭", parent_index=neck, position=[0.0, 15.5, 0.0]))

    # 双臂、固定轴手腕扭转与手指骨架
    for side, sign in (("左", 1.0), ("右", -1.0)):
        shoulder = add(
            PmxBone(
                f"{side}肩",
                parent_index=upper_body2,
                position=[sign * 1.2, 14.0, 0.0],
            )
        )
        arm = add(
            PmxBone(
                f"{side}腕",
                parent_index=shoulder,
                position=[sign * 2.0, 13.8, 0.0],
            )
        )
        elbow = add(
            PmxBone(
                f"{side}ひじ",
                parent_index=arm,
                position=[sign * 4.5, 13.8, 0.0],
            )
        )
        twist = add(
            PmxBone(
                f"{side}手捩",
                parent_index=elbow,
                position=[sign * 5.8, 13.8, 0.0],
                bone_flags=BoneFlags(has_fixedaxis=True),
                fixed_axis=[sign, 0.0, 0.0],
            )
        )
        wrist = add(
            PmxBone(
                f"{side}手首",
                parent_index=twist,
                position=[sign * 7.0, 13.8, 0.0],
            )
        )
        # 每只手 5 根手指 x 3 节 = 15 骨
        for finger_idx in range(5):
            parent_idx = wrist
            for seg in range(3):
                parent_idx = add(
                    PmxBone(
                        f"{side}指{finger_idx}_{seg}",
                        parent_index=parent_idx,
                        position=[
                            sign * (7.4 + seg * 0.3),
                            13.8 - finger_idx * 0.1,
                            0.2 - finger_idx * 0.1,
                        ],
                    )
                )

    # 双腿 IK 链 + 脚踝付与骨 + 脚趾/靴饰旁支
    ik_enabled: dict[int, bool] = {}
    for side, sign in (("左", 1.0), ("右", -1.0)):
        leg = add(
            PmxBone(
                f"{side}足",
                parent_index=lower_body,
                position=[sign * 1.0, 9.5, 0.0],
            )
        )
        knee = add(
            PmxBone(
                f"{side}ひざ",
                parent_index=leg,
                position=[sign * 1.0, 5.0, 0.0],
            )
        )
        ankle = add(
            PmxBone(
                f"{side}足首",
                parent_index=knee,
                position=[sign * 1.0, 0.8, 0.0],
            )
        )
        toe = add(
            PmxBone(
                f"{side}つま先",
                parent_index=ankle,
                position=[sign * 1.0, 0.2, -1.2],
            )
        )
        # 挂载在腿/膝/踝上的普通付与与局部付与辅助骨(属于 IK 下游)
        add(
            PmxBone(
                f"{side}足D付与",
                parent_index=leg,
                position=[sign * 1.05, 7.2, 0.1],
                bone_flags=BoneFlags(inherit_rot=True),
                inherit_parent_index=knee,
                inherit_ratio=0.5,
            )
        )
        add(
            PmxBone(
                f"{side}足首局部付与",
                parent_index=ankle,
                position=[sign * 1.0, 0.6, -0.3],
                bone_flags=BoneFlags(inherit_rot=True, inherit_local=True),
                inherit_parent_index=knee,
                inherit_ratio=0.3,
            )
        )
        # 脚趾与靴子饰品旁支(多级子孙)
        for branch in range(4):
            parent_idx = ankle if branch < 2 else toe
            for depth in range(3):
                parent_idx = add(
                    PmxBone(
                        f"{side}靴飾{branch}_{depth}",
                        parent_index=parent_idx,
                        position=[
                            sign * (1.1 + branch * 0.05),
                            0.7 - depth * 0.15,
                            -0.2 - depth * 0.2,
                        ],
                    )
                )
        leg_ik = add(
            PmxBone(
                f"{side}足ＩＫ",
                parent_index=root,
                position=[sign * 1.2, 2.2, -1.5],
                bone_flags=BoneFlags(ik=True),
                ik_target_index=ankle,
                ik_loop_count=40,
                ik_angle_limit=0.5,
                ik_links=[
                    PmxBoneIkLink(knee, [-pi, 0.0, 0.0], [-0.008726646, 0.0, 0.0]),
                    PmxBoneIkLink(leg),
                ],
            )
        )
        toe_ik = add(
            PmxBone(
                f"{side}つま先ＩＫ",
                parent_index=leg_ik,
                position=[sign * 1.2, 1.5, -2.5],
                bone_flags=BoneFlags(ik=True),
                ik_target_index=toe,
                ik_loop_count=10,
                ik_angle_limit=0.8,
                ik_links=[PmxBoneIkLink(ankle)],
            )
        )
        ik_enabled[leg_ik] = True
        ik_enabled[toe_ik] = True

    # 头发与裙摆饰品链, 使总骨数达到约 160 骨
    for strand in range(12):
        parent_idx = head if strand < 6 else lower_body
        base_y = 15.2 if strand < 6 else 9.6
        for seg in range(6):
            parent_idx = add(
                PmxBone(
                    f"飾_{strand}_{seg}",
                    parent_index=parent_idx,
                    position=[
                        (strand - 5.5) * 0.25,
                        base_y - seg * 0.5,
                        0.4 + seg * 0.05,
                    ],
                )
            )

    model = PmxModel()
    model.bones = bones
    return model, ik_enabled


def _model_with_unrelated_special_bones() -> tuple[PmxModel, dict[int, bool]]:
    """在合成人形上追加不在目标依赖闭包内的特殊骨骼。"""
    model, ik_enabled = _realistic_humanoid_model()
    root = next(
        index for index, bone in enumerate(model.bones) if bone.name_jp == "全ての親"
    )
    model.bones.append(
        PmxBone(
            "无效固定轴",
            parent_index=root,
            position=[0.0, 14.0, 0.0],
            bone_flags=BoneFlags(has_fixedaxis=True),
            fixed_axis=[0.0, 0.0, 0.0],
        )
    )
    model.bones.append(
        PmxBone(
            "物理后骨",
            parent_index=root,
            position=[0.0, 14.5, 0.0],
            bone_flags=BoneFlags(deform_after_phys=True),
        )
    )
    return model, ik_enabled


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


def test_missing_native_symbols_fall_back_to_python(monkeypatch) -> None:
    """原生符号全部缺失时求值仍走纯 Python 且结果与参考一致。"""
    skeleton = PmxSkeleton.compile(_folding_model())
    pose = PmxPoseInput(ik_enabled={3: True})

    # 参考结果只禁用 5 参数兼容入口, 此时常驻通道也随之失效
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    reference = _evaluate(skeleton)

    # 模拟扩展整体导入失败: 模块级三个原生符号同时为 None
    monkeypatch.setattr(pmx_pose_evaluator, "_NativeIkWorkspace", None)
    monkeypatch.setattr(pmx_pose_evaluator, "_NativeSkeletonPlan", None)
    evaluator = PmxPoseEvaluator(skeleton)
    assert evaluator._get_native_workspace() is None

    actual = evaluator.evaluate(pose)

    assert len(actual.ik_results) == 1
    assert actual.ik_results[0].iterations > 0
    assert actual.ik_results[0].stop_reason != "disabled"
    _assert_pose_equivalent(actual, reference)
    _assert_pose_equivalent(evaluator.evaluate(pose), actual)


def test_native_ik_workspace_failure_restores_state_and_uses_python(
    monkeypatch,
) -> None:
    """原生扁平求解器异常时恢复 local_ik 与骨骼姿态并透明回退纯 Python。"""
    skeleton = PmxSkeleton.compile(_folding_model())
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = _evaluate(skeleton)
    monkeypatch.undo()

    calls = 0

    class FailingWorkspace:
        def solve_chain(
            self,
            controller_index,
            affected,
            source,
            tolerance,
            local_trans,
            local_rot,
            model_trans,
            model_rot,
            base_map,
            local_ik,
        ):
            nonlocal calls
            calls += 1
            local_ik[1] = (0.0, 0.0, 1.0, 0.0)
            raise RuntimeError("模拟原生 IK 通道中断")

    evaluator = PmxPoseEvaluator(skeleton)
    monkeypatch.setattr(evaluator, "_get_native_workspace", FailingWorkspace)

    actual = evaluator.evaluate(PmxPoseInput(ik_enabled={3: True}))

    assert calls == 1
    _assert_pose_equivalent(actual, expected)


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
    """实际 Cython 5 参数兼容求解路径与纯 Python 求解结果一致。"""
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
@pytest.mark.parametrize(
    "case_name",
    ["folding-chain", "two-axis-limits", "humanoid-160-bones"],
)
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_native_ik_workspace_matches_python_result(monkeypatch, case_name) -> None:
    """生产默认原生 Cython 扁平通道与纯 Python 路径在复杂拓扑下保持 1e-12 等价。"""
    if case_name == "folding-chain":
        model, ik_enabled = _folding_model(), {3: True}
    elif case_name == "two-axis-limits":
        model, ik_enabled = _two_axis_model(), {2: True}
    else:
        model, ik_enabled = _realistic_humanoid_model()

    skeleton = PmxSkeleton.compile(model)
    pose = PmxPoseInput(ik_enabled=ik_enabled)

    # 先测生产默认原生通道
    native_evaluator = PmxPoseEvaluator(skeleton)
    assert native_evaluator._get_native_workspace() is not None
    actual = native_evaluator.evaluate(pose)

    # 再切换纯 Python 对照
    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = PmxPoseEvaluator(skeleton).evaluate(pose)

    assert len(actual.ik_results) == len(expected.ik_results)
    for actual_ik, expected_ik in zip(
        actual.ik_results, expected.ik_results, strict=True
    ):
        assert type(actual_ik) is type(expected_ik)
    _assert_pose_equivalent(actual, expected)


@pytest.mark.cython
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_native_resident_partial_query_and_scene_root_parity(monkeypatch) -> None:
    """常驻 C 缓冲在部分查询与 scene_root 组合下与纯 Python 保持 1e-12 等价。"""
    model, ik_enabled = _realistic_humanoid_model()
    skeleton = PmxSkeleton.compile(model)
    pose = PmxPoseInput(
        bone_deltas={
            0: PmxTransform((0.25, -0.1, 0.4), (0.0, 0.1, 0.0, 0.99498743710662)),
        },
        ik_enabled=ik_enabled,
    )
    options = PmxPoseOptions(
        scene_root=PmxTransform(
            (1.5, -2.0, 0.75), (0.0, 0.3826834323650898, 0.0, 0.9238795325112867)
        )
    )
    partial_indices = tuple(
        b.index
        for b in skeleton.bones
        if b.name_jp
        in ("全ての親", "左つま先", "右つま先", "左靴飾0_2", "右足首局部付与")
    )

    native_eval = PmxPoseEvaluator(skeleton)
    actual_full = native_eval.evaluate(pose, options=options)
    actual_partial = native_eval.evaluate(
        pose, bone_indices=partial_indices, options=options
    )

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    py_eval = PmxPoseEvaluator(skeleton)
    expected_full = py_eval.evaluate(pose, options=options)
    expected_partial = py_eval.evaluate(
        pose, bone_indices=partial_indices, options=options
    )

    _assert_pose_equivalent(actual_full, expected_full)
    _assert_pose_equivalent(actual_partial, expected_partial)
    assert tuple(actual_partial.bones.keys()) == partial_indices
    for bone_pose in actual_partial.bones.values():
        assert bone_pose.scene_transform is not None


@pytest.mark.cython
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_native_resident_fk_allows_unrelated_special_bones(monkeypatch) -> None:
    """依赖闭包不含特殊骨骼时仍启用原生常驻 FK, 并与纯 Python 结果一致。"""
    model, ik_enabled = _model_with_unrelated_special_bones()
    skeleton = PmxSkeleton.compile(model)
    partial_indices = tuple(
        bone.index
        for bone in skeleton.bones
        if bone.name_jp in ("左つま先", "右つま先", "左靴飾0_2", "右靴飾0_2")
    )
    pose = PmxPoseInput(ik_enabled=ik_enabled)
    evaluator = PmxPoseEvaluator(skeleton)
    real_ws = evaluator._get_native_workspace()
    assert real_ws is not None
    assert real_ws.supports_full_fk
    calls = 0

    class WatchingWorkspace:
        supports_full_fk = True

        def begin_frame_fk(self, order_tuple, base_map):
            nonlocal calls
            calls += 1
            return real_ws.begin_frame_fk(order_tuple, base_map)

        def solve_chain_in_place(self, *args, **kwargs):
            return real_ws.solve_chain_in_place(*args, **kwargs)

        def export_to_lists(self, *args, **kwargs):
            return real_ws.export_to_lists(*args, **kwargs)

        def materialize_bones(self, *args, **kwargs):
            return real_ws.materialize_bones(*args, **kwargs)

    monkeypatch.setattr(evaluator, "_get_native_workspace", WatchingWorkspace)
    actual = evaluator.evaluate(pose, bone_indices=partial_indices)
    assert calls == 1

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = PmxPoseEvaluator(skeleton).evaluate(pose, bone_indices=partial_indices)
    _assert_pose_equivalent(actual, expected)


@pytest.mark.cython
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_native_resident_fk_falls_back_when_special_bone_in_closure(
    monkeypatch,
) -> None:
    """请求特殊骨骼或其下游时回退 Python 路径并保留原诊断。"""
    model, ik_enabled = _model_with_unrelated_special_bones()
    skeleton = PmxSkeleton.compile(model)
    special_indices = tuple(
        bone.index
        for bone in skeleton.bones
        if bone.name_jp in ("无效固定轴", "物理后骨")
    )
    pose = PmxPoseInput(ik_enabled=ik_enabled)
    evaluator = PmxPoseEvaluator(skeleton)
    real_ws = evaluator._get_native_workspace()
    assert real_ws is not None
    calls = 0

    class WatchingWorkspace:
        supports_full_fk = True

        def begin_frame_fk(self, order_tuple, base_map):
            nonlocal calls
            calls += 1
            return real_ws.begin_frame_fk(order_tuple, base_map)

        def solve_chain_in_place(self, *args, **kwargs):
            return real_ws.solve_chain_in_place(*args, **kwargs)

        def export_to_lists(self, *args, **kwargs):
            return real_ws.export_to_lists(*args, **kwargs)

        def materialize_bones(self, *args, **kwargs):
            return real_ws.materialize_bones(*args, **kwargs)

    monkeypatch.setattr(evaluator, "_get_native_workspace", WatchingWorkspace)
    actual = evaluator.evaluate(pose, bone_indices=special_indices)
    assert calls == 0
    codes = {
        diagnostic.code
        for index in special_indices
        for diagnostic in actual.bones[index].diagnostics
    }
    assert codes == {"invalid_fixed_axis", "after_physics_bone_deferred"}

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = PmxPoseEvaluator(skeleton).evaluate(pose, bone_indices=special_indices)
    _assert_pose_equivalent(actual, expected)


@pytest.mark.cython
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_native_resident_failure_exports_and_falls_back_to_python(
    monkeypatch,
) -> None:
    """常驻模式 solve_chain_in_place 异常时导出缓冲并透明回退纯 Python。"""
    model, ik_enabled = _realistic_humanoid_model()
    skeleton = PmxSkeleton.compile(model)
    pose = PmxPoseInput(ik_enabled=ik_enabled)

    monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
    expected = PmxPoseEvaluator(skeleton).evaluate(pose)
    monkeypatch.undo()

    evaluator = PmxPoseEvaluator(skeleton)
    real_ws = evaluator._get_native_workspace()
    assert real_ws is not None
    calls = 0

    class FailingResidentWorkspace:
        supports_full_fk = True

        def begin_frame_fk(self, order_tuple, base_map):
            return real_ws.begin_frame_fk(order_tuple, base_map)

        def solve_chain_in_place(self, *args, **kwargs):
            nonlocal calls
            calls += 1
            raise RuntimeError("模拟常驻求解中断")

        def export_to_lists(self, *args, **kwargs):
            return real_ws.export_to_lists(*args, **kwargs)

    monkeypatch.setattr(evaluator, "_get_native_workspace", FailingResidentWorkspace)
    actual = evaluator.evaluate(pose)
    assert calls == 1
    _assert_pose_equivalent(actual, expected)


@pytest.mark.cython
@pytest.mark.benchmark
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_ik_cython_benchmark_trend(monkeypatch) -> None:
    """串行比较相同 IK 姿态在 Python 与 Cython 5 参数兼容路径的耗时趋势。"""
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


def _measure_end_to_end_and_ik(
    skeleton: PmxSkeleton,
    pose: PmxPoseInput,
    *,
    repeats: int,
    bone_indices: tuple[int, ...] | None = None,
) -> tuple[float, float, object]:
    """分别测量端到端求值耗时与 IK 求解内核累计耗时。"""
    evaluator = PmxPoseEvaluator(skeleton)
    # 预热一次, 确保静态计划与工作缓冲已就绪
    result = evaluator.evaluate(pose, bone_indices=bone_indices)

    start = perf_counter()
    for _ in range(repeats):
        result = evaluator.evaluate(pose, bone_indices=bone_indices)
    total_time = perf_counter() - start

    # 通过包装 _PoseFrame._solve 统计 IK 内核耗时(不影响默认原生分支选择)
    ik_time = 0.0
    orig_solve = pmx_pose_evaluator._PoseFrame._solve

    def timed_solve(
        frame: pmx_pose_evaluator._PoseFrame, index: int
    ) -> pmx_pose_evaluator.PmxIkResult:
        nonlocal ik_time
        t0 = perf_counter()
        res = orig_solve(frame, index)
        ik_time += perf_counter() - t0
        return res

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pmx_pose_evaluator._PoseFrame, "_solve", timed_solve)
        for _ in range(repeats):
            evaluator.evaluate(pose, bone_indices=bone_indices)

    return total_time, ik_time, result


@pytest.mark.cython
@pytest.mark.benchmark
@pytest.mark.skipif(
    _CompiledPmxIkSolver is None,
    reason="Cython IK 扩展未编译 请先运行 python scripts/build_cython.py",
)
def test_ik_native_benchmark_trend(monkeypatch) -> None:
    """串行测量原生 Cython 通道在两节链与 160 骨模型上的端到端与 IK 耗时。"""
    cases = (
        ("folding-chain(80x)", _folding_model(), {3: True}, 80, None),
        ("humanoid-160-all(80x)", *_realistic_humanoid_model(), 80, None),
        (
            "humanoid-160-4ikbones(80x)",
            *_realistic_humanoid_model(),
            80,
            "ik_end_bones",
        ),
    )
    for label, model, ik_enabled, repeats, bone_spec in cases:
        skeleton = PmxSkeleton.compile(model)
        if bone_spec == "ik_end_bones":
            bone_indices: tuple[int, ...] | None = tuple(
                b.index
                for b in skeleton.bones
                if b.name_jp in ("左つま先", "右つま先", "左靴飾0_2", "右靴飾0_2")
            )
        else:
            bone_indices = bone_spec
        pose = PmxPoseInput(ik_enabled=ik_enabled)

        native_total, native_ik, native_res = _measure_end_to_end_and_ik(
            skeleton, pose, repeats=repeats, bone_indices=bone_indices
        )

        monkeypatch.setattr(pmx_pose_evaluator, "_CythonPmxIkSolver", None)
        py_total, py_ik, py_res = _measure_end_to_end_and_ik(
            skeleton, pose, repeats=repeats, bone_indices=bone_indices
        )
        monkeypatch.undo()

        _assert_pose_equivalent(native_res, py_res)
        e2e_speedup = py_total / native_total if native_total > 0 else 0.0
        ik_speedup = py_ik / native_ik if native_ik > 0 else 0.0
        py_ik_ratio = (py_ik / py_total * 100.0) if py_total > 0 else 0.0
        native_ik_ratio = (
            (native_ik / native_total * 100.0) if native_total > 0 else 0.0
        )
        print(  # noqa: T201  # 性能趋势需直接输出到 pytest 控制台
            f"[{label}] bones={len(skeleton.bones)} | "
            f"Python e2e={py_total:.4f}s (IK={py_ik:.4f}s, {py_ik_ratio:.1f}%) | "
            f"Native Cython e2e={native_total:.4f}s "
            f"(IK={native_ik:.4f}s, {native_ik_ratio:.1f}%) | "
            f"speedup e2e={e2e_speedup:.2f}x IK={ik_speedup:.2f}x"
        )
