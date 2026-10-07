import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import PmxBone, PmxHeader, PmxModel, PmxVertex
from pypmxvmd.common.pmx import RigidBodyPhysMode, RigidBodyShape, WeightMode


def _model() -> PmxModel:
    model = PmxModel()
    model.header = PmxHeader(version=2.0, encoding=1)
    model.bones = [PmxBone(name_jp="center")]
    model.vertices = [PmxVertex(weight=[[0, 1.0]])]
    return model


def _component() -> pypmxvmd.PhysicsComponentSpec:
    anchor = pypmxvmd.PhysicsBodySpec(
        name_jp="anchor",
        bone=0,
        shape=RigidBodyShape.SPHERE,
        size=(0.5, 0.5, 0.5),
        physics_mode=RigidBodyPhysMode.BONE,
        stable_id="body:anchor",
    )
    dynamic = pypmxvmd.PhysicsBodySpec(
        name_jp="dynamic",
        bone=0,
        shape=RigidBodyShape.CAPSULE,
        size=(0.25, 0.75, 0.25),
        stable_id="body:dynamic",
    )
    joint = pypmxvmd.PhysicsJointSpec(
        name_jp="spring",
        rigid_body_a="body:anchor",
        rigid_body_b="body:dynamic",
        position_min=(-0.1, -0.1, -0.1),
        position_max=(0.1, 0.1, 0.1),
        rotation_min=(-0.2, -0.2, -0.2),
        rotation_max=(0.2, 0.2, 0.2),
        stable_id="joint:spring",
    )
    return pypmxvmd.PhysicsComponentSpec(
        anchor_bodies=(anchor,), dynamic_bodies=(dynamic,), joints=(joint,)
    )


def test_component_appends_two_bodies_and_joint_with_stable_index_map(tmp_path):
    output = tmp_path / "physics.pmx"
    with pypmxvmd.edit_pmx(_model(), output_path=output) as transaction:
        component = transaction.add_physics_component(
            _component(),
            stable_id="component:leg",
            region="leg",
            side="left",
            confidence="confirmed",
        )
        assert component.anchor_bodies[0].final_index is None
        assert component.joints[0].final_index is None

    result = transaction.result
    assert result is not None
    assert len(result.model.rigidbodies) == 2
    assert len(result.model.joints) == 1
    assert component.anchor_bodies[0].final_index == 0
    assert component.dynamic_bodies[0].final_index == 1
    assert component.joints[0].final_index == 0
    assert result.index_map.index_for("body:anchor") == 0
    assert result.index_map.index_for("body:dynamic") == 1
    assert result.index_map.index_for("joint:spring") == 0
    assert result.model.joints[0].rigidbody1_index == 0
    assert result.model.joints[0].rigidbody2_index == 1
    assert pypmxvmd.load_pmx(output).header.version == pytest.approx(2.0)
    assert pypmxvmd.validate_physics_component(result.model, component) == ()


def test_caught_component_failure_restores_all_transaction_state():
    invalid = pypmxvmd.PhysicsComponentSpec(
        dynamic_bodies=(
            pypmxvmd.PhysicsBodySpec(
                name_jp="invalid", size=(0.0, 1.0, 1.0), stable_id="body:invalid"
            ),
        ),
        joints=(),
    )

    with pypmxvmd.edit_pmx(_model()) as transaction:
        with pytest.raises(pypmxvmd.PmxTransactionError, match="positive"):
            transaction.add_physics_component(
                invalid,
                stable_id="component:invalid",
                region="leg",
                side="left",
                confidence="low",
            )
        assert transaction.model.rigidbodies == []
        assert transaction.model.joints == []
        body = transaction.add_rigid_body(
            size=(0.5, 0.5, 0.5), stable_id="body:invalid"
        )
        assert body.stable_id == "body:invalid"


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("collision_group", 16, "0..15"),
        ("collision_mask", 65536, "0..65535"),
        ("mass", float("nan"), "finite"),
        ("size", (-1.0, 1.0, 1.0), "positive"),
    ],
)
def test_add_rigid_body_rejects_invalid_fields_without_mutation(field, value, message):
    with pypmxvmd.edit_pmx(_model()) as transaction:
        with pytest.raises(pypmxvmd.PmxTransactionError, match=message):
            transaction.add_rigid_body(**{field: value})
        assert transaction.model.rigidbodies == []


def test_joint_rejects_inverted_limit_and_unknown_reference_without_mutation():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        body = transaction.add_rigid_body(size=(1.0, 1.0, 1.0), stable_id="body:a")
        with pytest.raises(pypmxvmd.PmxTransactionError, match="minimum"):
            transaction.add_spring6dof_joint(
                rigid_body_a=body,
                rigid_body_b=body,
                position_min=(1.0, 0.0, 0.0),
                position_max=(0.0, 0.0, 0.0),
            )
        with pytest.raises(pypmxvmd.PmxTransactionError, match="unknown stable_id"):
            transaction.add_spring6dof_joint(rigid_body_a="missing", rigid_body_b=body)
        assert transaction.model.joints == []


def test_unified_update_entrypoints_validate_and_roundtrip():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        first = transaction.add_rigid_body(size=(1.0, 1.0, 1.0), stable_id="body:first")
        second = transaction.add_rigid_body(
            size=(1.0, 1.0, 1.0), stable_id="body:second"
        )
        joint = transaction.add_spring6dof_joint(
            rigid_body_a=first,
            rigid_body_b=second,
            stable_id="joint:first",
        )
        transaction.update_rigid_body(first, mass=2.0, collision_group=4)
        transaction.update_joint(
            joint,
            position_min=(-1.0, -1.0, -1.0),
            position_max=(1.0, 1.0, 1.0),
        )
        transaction.update_bone(0, parent_index=-1)

    assert transaction.result.model.rigidbodies[0].mass == pytest.approx(2.0)
    assert transaction.result.model.rigidbodies[0].collision_group == 4


def test_explicit_joint_free_axes_roundtrip_and_default_rollback(tmp_path):
    original = _model()
    with pypmxvmd.edit_pmx(original) as transaction:
        body = transaction.add_rigid_body(size=(1.0, 1.0, 1.0))
        transaction.add_spring6dof_joint(rigid_body_a=body, rigid_body_b=body)
    assert transaction.result is not None
    original = transaction.result.model
    output = tmp_path / "free-axes.pmx"
    with pypmxvmd.edit_pmx(original, output_path=output) as transaction:
        with pytest.raises(pypmxvmd.PmxTransactionError, match="minimum"):
            transaction.update_joint(
                0, position_min=(0.0, 0.0, 1.0), position_max=(0.0, 0.0, 0.0)
            )
        assert transaction.model.joints[0].position_min == [0.0, 0.0, 0.0]
        transaction.update_joint(
            0,
            allow_free_axes=True,
            position_min=(-0.25, 0.0, 1.0),
            position_max=(0.25, 0.0, 0.0),
            rotation_min=(1.0, 0.0, -0.5),
            rotation_max=(0.0, 0.0, 0.5),
        )
    parsed = pypmxvmd.load_pmx(output)
    assert parsed.joints[0].position_min == [-0.25, 0.0, 1.0]
    assert parsed.joints[0].position_max == [0.25, 0.0, 0.0]
    assert parsed.joints[0].rotation_min == [1.0, 0.0, -0.5]
    assert parsed.joints[0].rotation_max == [0.0, 0.0, 0.5]
    assert original.joints[0].position_min == [0.0, 0.0, 0.0]


@pytest.mark.parametrize("option", [1, "true", None])
def test_joint_free_axis_option_rejects_non_bool(option):
    with (
        pypmxvmd.edit_pmx(_model()) as transaction,
        pytest.raises(pypmxvmd.PmxTransactionError, match="must be bool"),
    ):
        transaction.update_joint(0, allow_free_axes=option)


def test_joint_free_axes_still_reject_nonfinite_and_restore_atomic_batch():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        body = transaction.add_rigid_body(size=(1.0, 1.0, 1.0))
        joint = transaction.add_spring6dof_joint(rigid_body_a=body, rigid_body_b=body)

        def fail_batch():
            with transaction.atomic_batch():
                transaction.update_joint(
                    joint,
                    allow_free_axes=True,
                    position_min=(0.0, 0.0, 1.0),
                    position_max=(0.0, 0.0, 0.0),
                )
                transaction.update_joint(
                    joint, allow_free_axes=True, rotation_min=(float("nan"), 0.0, 0.0)
                )

        with pytest.raises(pypmxvmd.PmxTransactionError, match="finite"):
            fail_batch()
        assert transaction.model.joints[0].position_min == [0.0, 0.0, 0.0]


@pytest.mark.parametrize(
    ("shape", "size"),
    [
        (RigidBodyShape.SPHERE, (0.5, 0.0, 0.0)),
        (RigidBodyShape.CAPSULE, (0.5, 1.0, 0.0)),
        (RigidBodyShape.BOX, (0.5, 1.0, 0.25)),
    ],
)
def test_rigid_body_shape_uses_only_its_defined_size_dimensions(shape, size):
    with pypmxvmd.edit_pmx(_model()) as transaction:
        body = transaction.add_rigid_body(shape=shape, size=size)
        transaction.update_rigid_body(body, mass=2.0)

    updated = transaction.result.model.rigidbodies[0]
    assert updated.shape is shape
    assert updated.size == list(size)
    assert updated.mass == pytest.approx(2.0)


def test_capsule_requires_positive_radius_and_height():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        with pytest.raises(pypmxvmd.PmxTransactionError, match="positive"):
            transaction.add_rigid_body(
                shape=RigidBodyShape.CAPSULE,
                size=(0.5, 0.0, 0.0),
            )
        assert transaction.model.rigidbodies == []


def test_existing_index_wrapper_is_accepted_for_cross_project_references():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        body = transaction.add_rigid_body(
            bone=pypmxvmd.ExistingIndex(0),
            size=(1.0, 1.0, 1.0),
            stable_id="body:explicit",
        )

    assert transaction.result.model.rigidbodies[0].bone_index == 0
    assert body.final_index == 0


def test_component_can_add_stable_bone_and_apply_weight_atomically():
    component = pypmxvmd.PhysicsComponentSpec(
        bone_requests=(
            pypmxvmd.PhysicsBoneRequest(
                bone=PmxBone(name_jp="physics", parent_index=0),
                stable_id="bone:physics",
            ),
        ),
        weight_operations=(
            pypmxvmd.PhysicsWeightOperation(
                vertex_ref=0,
                weight_mode=WeightMode.BDEF1,
                weights=(("bone:physics", 1.0),),
            ),
        ),
    )

    with pypmxvmd.edit_pmx(_model()) as transaction:
        result = transaction.add_physics_component(
            component,
            stable_id="component:weights",
            region="leg",
            side="left",
            confidence="confirmed",
        )

    assert result.bones[0].final_index == 1
    assert transaction.result.index_map.index_for("bone:physics") == 1
    assert transaction.result.model.vertices[0].weight == [[1, 1.0]]


def test_physics_extension_api_fails_closed_for_pmx21():
    model = _model()
    model.header.version = 2.1

    with pypmxvmd.edit_pmx(model) as transaction:
        with pytest.raises(pypmxvmd.PmxTransactionError, match="require PMX 2.0"):
            transaction.add_rigid_body(size=(1.0, 1.0, 1.0))
        assert transaction.model.rigidbodies == []


def test_component_duplicate_stable_id_rolls_back_without_retaining_result():
    with pypmxvmd.edit_pmx(_model()) as transaction:
        transaction.add_physics_component(
            _component(),
            stable_id="component:one",
            region="leg",
            side="left",
            confidence="confirmed",
        )
        with pytest.raises(pypmxvmd.PmxTransactionError, match="Duplicate"):
            transaction.add_physics_component(
                _component(),
                stable_id="component:one",
                region="leg",
                side="right",
                confidence="confirmed",
            )
        assert len(transaction.model.rigidbodies) == 2
        assert len(transaction.model.joints) == 1
        assert (
            transaction.add_physics_component(
                pypmxvmd.PhysicsComponentSpec(),
                stable_id="component:two",
                region="leg",
                side="right",
                confidence="confirmed",
            ).stable_id
            == "component:two"
        )


def test_validate_physics_component_checks_declarative_joints_and_policy():
    component = pypmxvmd.PhysicsComponentSpec(
        anchor_bodies=(
            pypmxvmd.PhysicsBodySpec(
                stable_id="body:a", size=(1.0, 1.0, 1.0), collision_group=3
            ),
        ),
        dynamic_bodies=(
            pypmxvmd.PhysicsBodySpec(
                stable_id="body:b", size=(1.0, 1.0, 1.0), collision_group=4
            ),
        ),
        joints=(
            pypmxvmd.PhysicsJointSpec(
                stable_id="joint:bad",
                rigid_body_a="body:a",
                rigid_body_b="missing",
                position_min=(1.0, 0.0, 0.0),
                position_max=(0.0, 0.0, 0.0),
            ),
        ),
        collision_policy={"allowed_groups": (3,)},
    )

    diagnostics = pypmxvmd.validate_physics_component(_model(), component)
    codes = {diagnostic.code for diagnostic in diagnostics}

    assert {"unresolved_reference", "inverted_limit", "collision_policy"} <= codes


def test_validate_physics_component_does_not_treat_new_body_positions_as_existing_indexes():
    component = pypmxvmd.PhysicsComponentSpec(
        dynamic_bodies=(
            pypmxvmd.PhysicsBodySpec(size=(1.0, 1.0, 1.0), stable_id="body:new"),
        ),
        joints=(pypmxvmd.PhysicsJointSpec(rigid_body_a=0, rigid_body_b=-1),),
    )

    diagnostics = pypmxvmd.validate_physics_component(_model(), component)

    assert any(diagnostic.code == "rigid_body_reference" for diagnostic in diagnostics)
