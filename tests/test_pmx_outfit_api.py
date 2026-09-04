from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest

import pypmxvmd
import pypmxvmd.common.pmx.outfit as outfit_module
from pypmxvmd.common.models.pmx import (
    PmxBone,
    PmxFrame,
    PmxFrameItem,
    PmxMaterial,
    PmxModel,
    PmxMorph,
    PmxMorphItemMaterial,
    PmxMorphItemVertex,
    PmxSoftBody,
    PmxSoftBodyAnchor,
    PmxVertex,
)
from pypmxvmd.common.pmx.outfit import (
    PmxPartSelection,
    PmxPlanError,
    PmxSurfaceFitConfig,
    PmxWorkspace,
    PmxWorkspaceError,
    analyze_part,
    apply_plan,
    find_pmx_resources,
    fit_part_to_surface,
    inspect_pmx,
    plan_pmx_operation,
    weighted_bone_rest_pose,
    who_references,
)
from pypmxvmd.common.pmx.types import MorphMaterialOperation, MorphType, WeightMode
from tests.fixtures.pmx_builder import build_pmx21_fixture
from tests.fixtures.pmx_outfit_builder import build_outfit_fixture


def _model() -> PmxModel:
    model = PmxModel()
    model.header.version = 2.0
    model.vertices = [
        PmxVertex(position=[0.0, 0.0, 0.0], weight=[[0, 1.0]]),
        PmxVertex(position=[1.0, 0.0, 0.0], weight=[[0, 1.0]]),
        PmxVertex(position=[0.0, 1.0, 0.0], weight=[[0, 1.0]]),
    ]
    model.faces = [[0, 1, 2]]
    model.materials = [PmxMaterial(name_jp="上衣", name_en="Top", face_count=3)]
    model.bones = [PmxBone(name_jp="センター", name_en="center")]
    model.morphs = [
        PmxMorph(
            name_jp="上着P2",
            name_en="TopP2",
            morph_type=MorphType.VERTEX,
            items=[PmxMorphItemVertex(0, [0.1, 0.0, 0.0])],
        ),
        PmxMorph(
            name_jp="Alpha",
            morph_type=MorphType.MATERIAL,
            items=[
                PmxMorphItemMaterial(
                    0,
                    MorphMaterialOperation.ADD,
                    diffuse_color=[0.0, 0.0, 0.0, -0.5],
                )
            ],
        ),
    ]
    return model


def test_inspection_and_search_are_read_only_and_stable():
    model = _model()
    before = model.to_list()
    report = inspect_pmx(model, profile="ai")
    assert report.ready
    assert report.counts["material"] == 1
    assert report.identity.source_id == inspect_pmx(model).identity.source_id
    result = find_pmx_resources(model, query="P2", kinds=("morph",))
    assert result.candidates[0].ref.stable_key == "morph:0"
    assert model.to_list() == before


@pytest.mark.parametrize(
    "mutate",
    [
        lambda model: model.vertices[0].position.__setitem__(0, 0.25),
        lambda model: model.faces[0].__setitem__(0, 1),
        lambda model: model.vertices[0].weight.__setitem__(0, [0, 0.5]),
        lambda model: model.morphs[0].items[0].offset.__setitem__(0, 0.25),
    ],
)
def test_in_memory_snapshot_digest_tracks_geometry_topology_weights_and_morphs(
    mutate,
):
    before = inspect_pmx(_model()).identity.sha256
    changed = _model()
    mutate(changed)

    assert inspect_pmx(changed).identity.sha256 != before


def test_duplicate_names_fail_closed():
    model = _model()
    model.morphs.append(PmxMorph(name_jp="上着P2", morph_type=MorphType.VERTEX))
    with pytest.raises(pypmxvmd.PmxQueryError):
        pypmxvmd.PmxMorphState.from_names(model, {"上着P2": 1.0})


def test_dependency_closure_reverse_refs_and_part_extraction():
    model = _model()
    graph = analyze_part(model, selection=PmxPartSelection(material_names=("上衣",)))
    assert graph.selected["face"] == (0,)
    assert graph.selected["vertex"] == (0, 1, 2)
    refs = who_references(
        model, pypmxvmd.PmxResourceRef("material", 0), kinds=("morph",)
    )
    assert refs and refs[0].kind == "morph"
    extracted = pypmxvmd.extract_part(model, analysis=graph)
    assert len(extracted.model.faces) == 1
    assert extracted.model.materials[0].face_count == 3


def test_morph_preview_reports_vertex_and_material_changes():
    model = _model()
    state = pypmxvmd.PmxMorphState.from_names(model, {"上着P2": 1.0, "Alpha": 1.0})
    preview = pypmxvmd.preview_morph_state(model, state)
    assert preview["vertex_count"] == 1
    assert preview["materials"][0]["index"] == 0


def test_workspace_and_plan_require_explicit_confirmation(tmp_path: Path):
    workspace = PmxWorkspace(tmp_path / "研究")
    with pytest.raises(PmxWorkspaceError):
        workspace.path("../outside.json")
    report_path = workspace.write_report("docs/report.json", {"ok": True})
    assert report_path.is_file()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    pypmxvmd.save_pmx(_model(), source_path)
    pypmxvmd.save_pmx(_model(), target_path)
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source_path, "target": target_path},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "p1"},),
        workspace=workspace,
    )
    with pytest.raises(PmxPlanError):
        apply_plan(plan)
    approval = plan.approve(plan.required_confirmations)
    result = apply_plan(plan, approval=approval)
    assert result["plan_id"] == plan.plan_id


def _operation_candidate_plan(
    source: PmxModel,
    target: PmxModel,
    *,
    workspace: PmxWorkspace | None = None,
    resource_policy: pypmxvmd.PmxResourcePolicy | None = None,
) -> pypmxvmd.PmxOperationPlan:
    return plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=(
            {"name": "p1", "mode": "static"},
            {"name": "p2", "mode": "preserve_controls"},
        ),
        workspace=workspace,
        resource_policy=resource_policy,
    )


def _one_proposed_candidate_per_group(
    plan: pypmxvmd.PmxOperationPlan,
) -> tuple[pypmxvmd.PmxOperationCandidate, ...]:
    by_id = {item.candidate_id: item for item in plan.candidates}
    return tuple(
        next(
            by_id[candidate_id]
            for candidate_id in requirement.candidate_ids
            if by_id[candidate_id].status == "proposed"
        )
        for requirement in plan.choice_requirements
    )


def test_operation_plan_proposes_deterministic_independent_candidates():
    source = _model()
    target = _model()
    target.bones.append(PmxBone(name_jp="センター", name_en="center-copy"))

    first = _operation_candidate_plan(source, target)
    second = _operation_candidate_plan(source, target)

    assert first.plan_id == second.plan_id
    assert json.dumps(
        first.to_dict(), ensure_ascii=False, sort_keys=True
    ) == json.dumps(second.to_dict(), ensure_ascii=False, sort_keys=True)
    assert {item.category for item in first.candidates} == {
        "control_mode",
        "bone_binding",
        "weight_transfer",
        "target_cleanup",
        "physics_policy",
        "resource_assets",
        "geometry_fit",
    }
    control_requirements = [
        item
        for item in first.choice_requirements
        if item.choice_group.startswith("control_mode:")
    ]
    assert len(control_requirements) == 2
    assert all((item.minimum, item.maximum) == (1, 1) for item in control_requirements)
    bone_candidates = [
        item
        for item in first.candidates
        if item.choice_group == "bone_binding:bone:0" and item.status == "proposed"
    ]
    assert {item.edits[0].after for item in bone_candidates} == {0, 1, "append"}
    assert not first.planned_outputs
    cleanup = {
        item.edits[0].after: item.status
        for item in first.candidates
        if item.category == "target_cleanup"
    }
    assert cleanup == {
        "preserve_target": "proposed",
        "remove_target_dedicated": "blocked",
    }
    for public_name in (
        "PmxOperationCandidate",
        "PmxOperationChoiceRequirement",
        "PmxOperationSelectionRequest",
        "PmxOperationSelection",
        "edit_pmx_operation_candidate",
        "select_pmx_operation_candidates",
    ):
        assert public_name in pypmxvmd.__all__


def test_operation_plan_and_preflight_share_dependency_policy():
    source = _model()
    target = _model()

    closed = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "closed"},),
        dependency_policy="closed",
    )
    projected = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "projected"},),
        dependency_policy="project",
    )

    assert any(item.category == "bone_binding" for item in closed.candidates)
    assert not any(item.category == "bone_binding" for item in projected.candidates)


def test_operation_candidate_edit_and_selection_are_read_only(tmp_path: Path):
    source = _model()
    target = _model()
    target.bones[0].name_jp = "移動親"
    target.bones[0].name_en = "move"
    workspace = PmxWorkspace(tmp_path / "候选")
    plan = _operation_candidate_plan(source, target, workspace=workspace)
    blocked = next(
        item
        for item in plan.candidates
        if item.candidate_id == "bone-binding:bone:0:explicit"
    )
    edited = pypmxvmd.edit_pmx_operation_candidate(
        blocked,
        (
            pypmxvmd.PmxOperationCandidateEditOverride(
                blocked.edits[0].field_path,
                0,
            ),
        ),
    )
    selected = list(_one_proposed_candidate_per_group(plan))
    selected = [
        edited if item.choice_group == blocked.choice_group else item
        for item in selected
    ]
    request = pypmxvmd.PmxOperationSelectionRequest(
        plan.plan_id,
        tuple(reversed(selected)),
    )

    result = pypmxvmd.select_pmx_operation_candidates(
        plan,
        request,
        inputs={"source": source, "target": target},
    )

    assert blocked.edits[0].after is None
    resolved = next(
        item
        for item in result.selected_candidates
        if item.candidate_id == blocked.candidate_id
    )
    assert resolved.status == "proposed"
    assert resolved.edits[0].after == 0
    assert result.candidate_ids == tuple(
        item.candidate_id
        for item in plan.candidates
        if item.candidate_id in {requested.candidate_id for requested in selected}
    )
    assert all(not Path(item["path"]).exists() for item in plan.planned_outputs)
    assert not tuple(workspace.root.rglob("*.pmx"))


def test_operation_selection_rejects_choice_and_candidate_tampering():
    source = _model()
    target = _model()
    plan = _operation_candidate_plan(source, target)
    selected = _one_proposed_candidate_per_group(plan)
    request = pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, selected[:-1])
    with pytest.raises(PmxPlanError, match="choice group"):
        pypmxvmd.select_pmx_operation_candidates(
            plan,
            request,
            inputs={"source": source, "target": target},
        )

    changed_candidate = replace(selected[0], confidence="low")
    tampered_request = pypmxvmd.PmxOperationSelectionRequest(
        plan.plan_id,
        (changed_candidate, *selected[1:]),
    )
    with pytest.raises(PmxPlanError, match="protected metadata"):
        pypmxvmd.select_pmx_operation_candidates(
            plan,
            tampered_request,
            inputs={"source": source, "target": target},
        )

    changed_plan = replace(
        plan,
        candidates=(
            replace(plan.candidates[0], confidence="low"),
            *plan.candidates[1:],
        ),
    )
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="plan content"):
        pypmxvmd.select_pmx_operation_candidates(
            changed_plan,
            pypmxvmd.PmxOperationSelectionRequest(changed_plan.plan_id, selected),
            inputs={"source": source, "target": target},
        )


def test_operation_selection_checks_dependencies_and_conflicts():
    source = _model()
    target = _model()
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "p1", "mode": "static"},),
        surface_fit={"clearance": 0.025},
    )
    selected = list(_one_proposed_candidate_per_group(plan))
    surface = next(
        item
        for item in plan.candidates
        if item.candidate_id == "geometry-fit:part:surface-envelope"
    )
    preserve_controls = next(
        item
        for item in plan.candidates
        if item.category == "control_mode"
        and item.edits[0].after == "preserve_controls"
    )
    selected = [
        surface if item.category == "geometry_fit" else item for item in selected
    ]
    conflicting = tuple(
        preserve_controls if item.category == "control_mode" else item
        for item in selected
    )
    with pytest.raises(PmxPlanError, match="conflicts with"):
        pypmxvmd.select_pmx_operation_candidates(
            plan,
            pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, conflicting),
            inputs={"source": source, "target": target},
        )

    weighted = next(
        item
        for item in plan.candidates
        if item.candidate_id == "weight-transfer:part:weighted-bone-rest-pose"
    )
    weighted_selection = tuple(
        weighted if item.category == "weight_transfer" else item for item in selected
    )
    resolved = pypmxvmd.select_pmx_operation_candidates(
        plan,
        pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, weighted_selection),
        inputs={"source": source, "target": target},
    )
    assert weighted.candidate_id in resolved.candidate_ids


def test_operation_selection_rejects_stale_in_memory_source():
    source = _model()
    target = _model()
    plan = _operation_candidate_plan(source, target)
    selected = _one_proposed_candidate_per_group(plan)
    source.vertices[0].position[0] = 0.25

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="hash changed"):
        pypmxvmd.select_pmx_operation_candidates(
            plan,
            pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, selected),
            inputs={"source": source, "target": target},
        )


def test_operation_selection_rechecks_path_source_hashes(tmp_path: Path):
    source = _model()
    target = _model()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source_path, "target": target_path},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "p1", "mode": "static"},),
    )
    request = pypmxvmd.PmxOperationSelectionRequest(
        plan.plan_id,
        _one_proposed_candidate_per_group(plan),
    )

    result = pypmxvmd.select_pmx_operation_candidates(plan, request)

    assert result.plan_id == plan.plan_id
    source.vertices[0].position[0] = 0.25
    pypmxvmd.save_pmx(source, source_path)
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="hash changed"):
        pypmxvmd.select_pmx_operation_candidates(plan, request)


def _selected_operation(
    plan: pypmxvmd.PmxOperationPlan,
    source: PmxModel,
    target: PmxModel,
    *,
    second_mode: str = "preserve_controls",
) -> pypmxvmd.PmxOperationSelection:
    selected = list(_one_proposed_candidate_per_group(plan))
    if len([item for item in plan.candidates if item.category == "control_mode"]) > 2:
        replacement = next(
            item
            for item in plan.candidates
            if item.category == "control_mode"
            and item.edits[0].field_path == "variants[1].mode"
            and item.edits[0].after == second_mode
        )
        selected = [
            replacement if item.choice_group == replacement.choice_group else item
            for item in selected
        ]
    return pypmxvmd.select_pmx_operation_candidates(
        plan,
        pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, tuple(selected)),
        inputs={"source": source, "target": target},
    )


def test_operation_preflight_uses_selected_pipeline_without_writing(tmp_path: Path):
    source = _model()
    target = _model()
    workspace = PmxWorkspace(tmp_path / "preflight")
    plan = _operation_candidate_plan(
        source,
        target,
        workspace=workspace,
        resource_policy=pypmxvmd.PmxResourcePolicy(textures="append"),
    )
    selection = _selected_operation(plan, source, target)
    source_before = source.to_list()
    target_before = target.to_list()

    first = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )
    second = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )

    assert first.ready
    assert [item.mode for item in first.variants] == [
        "static",
        "preserve_controls",
    ]
    assert first.predicted_counts == {
        item.variant_key: item.predicted_counts for item in first.variants
    }
    assert all(item.predicted_counts["vertex"] == 6 for item in first.variants)
    assert all(item.count_deltas["vertex"] == 3 for item in first.variants)
    assert any(
        action["action"] == "reuse"
        and action["source_index"] == 0
        and action["target_index"] == 0
        for action in first.mapping_actions
    )
    assert first.resource_actions[-1]["action"] == "report_paths_only"
    assert any(
        action["kind"] == "textures" and action["action"] == "append"
        for action in first.resource_actions
    )
    assert first.steps[-1] == {"name": "write", "status": "not_started"}
    assert first.dry_run_fingerprint == second.dry_run_fingerprint
    assert first.to_dict() == second.to_dict()
    json.dumps(first.to_dict(), ensure_ascii=False, sort_keys=True)
    assert source.to_list() == source_before
    assert target.to_list() == target_before
    assert not tuple(workspace.root.rglob("*.pmx"))


def test_operation_preflight_executes_selected_weighted_rest_pose_independently():
    source = _model()
    target = _model()
    target.bones[0].position = [2.0, 0.0, 0.0]
    plan = _operation_candidate_plan(source, target)
    selected = list(_one_proposed_candidate_per_group(plan))
    weighted = next(
        item
        for item in plan.candidates
        if item.candidate_id == "weight-transfer:part:weighted-bone-rest-pose"
    )
    selected = [
        weighted if item.choice_group == weighted.choice_group else item
        for item in selected
    ]
    second_controls = next(
        item
        for item in plan.candidates
        if item.category == "control_mode"
        and item.edits[0].field_path == "variants[1].mode"
        and item.edits[0].after == "preserve_controls"
    )
    selected = [
        second_controls if item.choice_group == second_controls.choice_group else item
        for item in selected
    ]
    selection = pypmxvmd.select_pmx_operation_candidates(
        plan,
        pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, tuple(selected)),
        inputs={"source": source, "target": target},
    )

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )

    assert result.ready
    assert result.weight_transfer_actions[0]["mode"] == "weighted_bone_rest_pose"
    assert result.weight_transfer_actions[0]["bone_deltas"] == {"0": [2.0, 0.0, 0.0]}
    assert all(
        item.weight_transfer_report["mode"] == "weighted_bone_rest_pose"
        for item in result.variants
    )
    assert result.variants[0].model.vertices[3].position[0] == pytest.approx(2.0)
    assert [item.mode for item in result.variants] == ["static", "preserve_controls"]
    assert (
        next(
            item
            for item in selection.selected_candidates
            if item.category == "physics_policy"
        )
        .edits[0]
        .after
        == "keep_source_and_target"
    )
    assert (
        next(
            item
            for item in selection.selected_candidates
            if item.category == "resource_assets"
        )
        .edits[0]
        .after
        == "report_paths_only"
    )
    assert (
        next(
            item
            for item in selection.selected_candidates
            if item.category == "geometry_fit"
        )
        .edits[0]
        .after
        == "none"
    )
    assert result.schema_version == "pypmxvmd-operation-preflight/v2"
    assert result.steps[4] == {"name": "weight_transfer", "status": "completed"}
    assert set(result.to_dict()["weight_transfer_actions"][0]) >= {
        "source_to_target",
        "bone_deltas",
        "weight_mode_counts",
        "weight_sums",
    }
    assert any(
        item.get("stage") == "target_cleanup"
        and item.get("action") == "preserve_target"
        for item in result.resource_actions
    )
    for public_name in (
        "PmxOperationVariantPreflight",
        "PmxOperationPreflight",
        "preflight_pmx_operation",
        "weighted_bone_rest_pose",
    ):
        assert public_name in pypmxvmd.__all__


def test_operation_preflight_blocks_only_selected_invalid_weight_strategy():
    source = _model()
    target = _model()
    source.vertices[0].weight_mode = WeightMode.BDEF4
    source.vertices[0].weight = [[0, 0.2]] * 4
    plan = _operation_candidate_plan(source, target)

    preserve_selection = _selected_operation(plan, source, target)
    preserve = pypmxvmd.preflight_pmx_operation(
        plan,
        preserve_selection,
        inputs={"source": source, "target": target},
    )
    selected = list(_one_proposed_candidate_per_group(plan))
    weighted = next(
        item
        for item in plan.candidates
        if item.candidate_id == "weight-transfer:part:weighted-bone-rest-pose"
    )
    selected = [
        weighted if item.choice_group == weighted.choice_group else item
        for item in selected
    ]
    weighted_selection = pypmxvmd.select_pmx_operation_candidates(
        plan,
        pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, tuple(selected)),
        inputs={"source": source, "target": target},
    )
    blocked = pypmxvmd.preflight_pmx_operation(
        plan,
        weighted_selection,
        inputs={"source": source, "target": target},
    )

    assert preserve.ready
    assert not blocked.ready
    assert blocked.blocking_errors[-1].code == "operation_preflight_failed"
    assert "influences must sum to 1" in blocked.blocking_errors[-1].message
    assert not blocked.variants


def test_operation_preflight_reports_existing_output_without_replacing_it(
    tmp_path: Path,
):
    source = _model()
    target = _model()
    workspace = PmxWorkspace(tmp_path / "existing-output")
    plan = _operation_candidate_plan(source, target, workspace=workspace)
    selection = _selected_operation(plan, source, target)
    output = Path(plan.planned_outputs[0]["path"])
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(b"existing output sentinel")

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )

    assert not result.ready
    assert any(item.code == "output_exists" for item in result.blocking_errors)
    assert len(result.variants) == 2
    assert output.read_bytes() == b"existing output sentinel"


def test_operation_preflight_translates_source_bone_indexes_after_extraction():
    source = _model()
    source.bones = [
        PmxBone(name_jp="未选中"),
        PmxBone(name_jp="中心"),
        PmxBone(name_jp="Chest_L", parent_index=1),
    ]
    for vertex in source.vertices:
        vertex.weight = [[2, 1.0]]
    target = _model()
    target.bones = [PmxBone(name_jp="中心"), PmxBone(name_jp="左胸上2")]
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "mapped", "mode": "static"},),
        bone_binding={1: 0, 2: 1},
    )
    selection = _selected_operation(plan, source, target)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )

    assert result.ready
    chest = next(
        action for action in result.mapping_actions if action["source_index"] == 2
    )
    assert chest == {
        "stage": "bind",
        "kind": "bone",
        "action": "reuse",
        "source_index": 2,
        "part_index": 1,
        "target_index": 1,
    }
    assert result.variants[0].mapping["bone_binding"] == {0: 0, 1: 1}


def test_operation_preflight_executes_selected_target_cleanup_and_rejects_stale_input():
    source = _model()
    target = _model()
    target.materials[0].name_jp = "旧服装"
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "p1", "mode": "static"},),
        removal_policy=pypmxvmd.PmxRemovalPolicy(
            target_materials=("旧服装",), morph_references="drop"
        ),
    )
    selection = _selected_operation(plan, source, target)
    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source, "target": target},
    )

    assert result.ready
    assert result.variants
    assert any(
        item.get("stage") == "target_cleanup"
        and item.get("action") == "remove_target_dedicated"
        for item in result.resource_actions
    )

    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="selection content"):
        pypmxvmd.preflight_pmx_operation(
            plan,
            replace(selection, selection_id="changed"),
            inputs={"source": source, "target": target},
        )

    source.vertices[0].position[0] = 0.25
    with pytest.raises(pypmxvmd.PmxPlanStaleError, match="hash changed"):
        pypmxvmd.preflight_pmx_operation(
            plan,
            selection,
            inputs={"source": source, "target": target},
        )


def _asset_models(
    source_path: Path,
    target_path: Path,
    *,
    source_texture: str = "cloth.png",
    target_texture: str | None = None,
) -> tuple[PmxModel, PmxModel]:
    source = _model()
    target = _model()
    source.textures = [source_texture]
    source.materials[0].texture_index = 0
    source.materials[0].texture_path = source_texture
    if target_texture is not None:
        target.textures = [target_texture]
        target.materials[0].texture_index = 0
        target.materials[0].texture_path = target_texture
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    return source, target


def _asset_selection(
    plan: pypmxvmd.PmxOperationPlan,
    source_path: Path,
    target_path: Path,
) -> pypmxvmd.PmxOperationSelection:
    selected = list(_one_proposed_candidate_per_group(plan))
    asset = next(
        item
        for item in plan.candidates
        if item.category == "resource_assets"
        and item.edits[0].after == "copy_referenced"
    )
    selected = [
        asset if item.choice_group == asset.choice_group else item for item in selected
    ]
    return pypmxvmd.select_pmx_operation_candidates(
        plan,
        pypmxvmd.PmxOperationSelectionRequest(plan.plan_id, tuple(selected)),
        inputs={"source": source_path, "target": target_path},
    )


def _asset_plan(
    source_path: Path,
    target_path: Path,
    workspace: PmxWorkspace,
    *,
    resource_policy: pypmxvmd.PmxResourcePolicy | None = None,
) -> pypmxvmd.PmxOperationPlan:
    return plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source_path, "target": target_path},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "asset-variant", "mode": "static"},),
        workspace=workspace,
        resource_assets="copy_referenced",
        resource_policy=resource_policy,
    )


def test_operation_preflight_plans_external_texture_copy_without_writing(
    tmp_path: Path,
):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    (source_dir / "cloth.png").write_bytes(b"cloth")
    workspace = PmxWorkspace(tmp_path / "workspace")
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert result.ready
    assets = [
        item
        for item in result.resource_actions
        if item.get("stage") == "assets" and "texture_index" in item
    ]
    assert len(assets) == 1
    assert assets[0]["decision"] == "copy"
    assert assets[0]["source_role"] == "source"
    assert assets[0]["source_sha256"]
    assert not (workspace.root / "data/outputs/cloth.png").exists()


def test_operation_preflight_texture_missing_and_boundary_fail_closed(
    tmp_path: Path,
):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path, source_texture="missing.png")
    workspace = PmxWorkspace(tmp_path / "missing-workspace")
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)
    missing = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )
    assert not missing.ready
    assert any(item.code == "missing_texture_asset" for item in missing.blocking_errors)

    boundary_source = _model()
    boundary_target = _model()
    boundary_source.textures = ["../escape.png"]
    boundary_source.materials[0].texture_index = 0
    boundary_source.materials[0].texture_path = "../escape.png"
    boundary_source_path = source_dir / "boundary-source.pmx"
    boundary_target_path = target_dir / "boundary-target.pmx"
    pypmxvmd.save_pmx(boundary_source, boundary_source_path)
    pypmxvmd.save_pmx(boundary_target, boundary_target_path)
    boundary_plan = _asset_plan(boundary_source_path, boundary_target_path, workspace)
    boundary_selection = _asset_selection(
        boundary_plan, boundary_source_path, boundary_target_path
    )
    boundary = pypmxvmd.preflight_pmx_operation(
        boundary_plan,
        boundary_selection,
        inputs={"source": boundary_source_path, "target": boundary_target_path},
    )
    assert not boundary.ready
    assert any(
        item.code == "texture_asset_boundary" for item in boundary.blocking_errors
    )


@pytest.mark.parametrize(
    ("conflict_policy", "ready", "decision"),
    [
        ("error", False, "conflict"),
        ("rename_and_report", True, "renamed"),
    ],
)
def test_operation_preflight_texture_destination_conflict_policy(
    tmp_path: Path,
    conflict_policy: str,
    ready: bool,
    decision: str,
):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    (source_dir / "cloth.png").write_bytes(b"source")
    workspace = PmxWorkspace(tmp_path / "workspace")
    (workspace.root / "data/outputs/cloth.png").write_bytes(b"different")
    plan = _asset_plan(
        source_path,
        target_path,
        workspace,
        resource_policy=pypmxvmd.PmxResourcePolicy(
            texture_path_conflict=conflict_policy
        ),
    )
    selection = _asset_selection(plan, source_path, target_path)
    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )
    assert result.ready is ready
    assets = [
        item
        for item in result.resource_actions
        if item.get("stage") == "assets" and "texture_index" in item
    ]
    assert assets[0]["decision"] == decision
    if not ready:
        assert any(
            item.code == "texture_destination_conflict"
            for item in result.blocking_errors
        )
    else:
        assert result.variants[0].model.textures == ["cloth~41cf6794.png"]


def test_operation_preflight_rejects_different_source_target_texture_content(
    tmp_path: Path,
):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    _asset_models(
        source_path,
        target_path,
        source_texture="shared.png",
        target_texture="shared.png",
    )
    (source_dir / "shared.png").write_bytes(b"source")
    (target_dir / "shared.png").write_bytes(b"target")
    # Keep PMX parents distinct from the explicit asset roots to exercise the
    # real external-assets layout without copying any source files.
    workspace = PmxWorkspace(tmp_path / "workspace")
    plan = _asset_plan(
        source_path,
        target_path,
        workspace,
    )
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source_path, "target": target_path},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=({"name": "asset-variant", "mode": "static"},),
        workspace=workspace,
        resource_assets="copy_referenced",
        asset_roots={"source": str(source_dir), "target": str(target_dir)},
    )
    selection = _asset_selection(plan, source_path, target_path)
    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )
    assert not result.ready
    assert any(
        item.code == "texture_source_conflict" for item in result.blocking_errors
    )


def test_operation_preflight_rejects_absolute_texture_path(tmp_path: Path):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path, source_texture="C:/escape.png")
    workspace = PmxWorkspace(tmp_path / "workspace")
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert not result.ready
    assert any(item.code == "texture_asset_boundary" for item in result.blocking_errors)


def test_operation_preflight_rejects_output_inside_input_asset_root(tmp_path: Path):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    (source_dir / "cloth.png").write_bytes(b"source")
    workspace = PmxWorkspace(source_dir / "workspace")
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert not result.ready
    assert any(
        item.code == "texture_copy_output_inside_asset_root"
        for item in result.blocking_errors
    )


def test_operation_preflight_reports_directory_destination_conflict(tmp_path: Path):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    (source_dir / "cloth.png").write_bytes(b"source")
    workspace = PmxWorkspace(tmp_path / "workspace")
    (workspace.root / "data/outputs/cloth.png").mkdir()
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert not result.ready
    assert any(
        item.code == "texture_destination_conflict" for item in result.blocking_errors
    )
    action = next(
        item
        for item in result.resource_actions
        if item.get("stage") == "assets" and "texture_index" in item
    )
    assert action["decision"] == "conflict"


def test_operation_preflight_reuses_hash_named_destination(tmp_path: Path):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    source_asset = source_dir / "cloth.png"
    source_asset.write_bytes(b"source")
    workspace = PmxWorkspace(tmp_path / "workspace")
    (workspace.root / "data/outputs/cloth.png").write_bytes(b"different")
    (workspace.root / "data/outputs/cloth~41cf6794.png").write_bytes(b"source")
    plan = _asset_plan(source_path, target_path, workspace)
    selection = _asset_selection(plan, source_path, target_path)

    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert result.ready
    action = next(
        item
        for item in result.resource_actions
        if item.get("stage") == "assets" and "texture_index" in item
    )
    assert action["decision"] == "already_present"
    assert action["destination_path"].endswith("cloth~41cf6794.png")
    assert result.variants[0].model.textures == ["cloth~41cf6794.png"]


def test_operation_preflight_hashes_reused_texture_once(tmp_path: Path, monkeypatch):
    source_dir = tmp_path / "source"
    target_dir = tmp_path / "target"
    source_dir.mkdir()
    target_dir.mkdir()
    source_path = source_dir / "source.pmx"
    target_path = target_dir / "target.pmx"
    _asset_models(source_path, target_path)
    source_asset = source_dir / "cloth.png"
    source_asset.write_bytes(b"source")
    workspace = PmxWorkspace(tmp_path / "workspace")
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source_path, "target": target_path},
        selection=PmxPartSelection(material_names=("上衣",)),
        variants=(
            {"name": "asset-variant-1", "mode": "static"},
            {"name": "asset-variant-2", "mode": "static"},
        ),
        workspace=workspace,
        resource_assets="copy_referenced",
    )
    selection = _asset_selection(plan, source_path, target_path)
    original_open = Path.open
    open_count = 0

    def counted_open(self: Path, *args, **kwargs):
        nonlocal open_count
        if self.resolve() == source_asset.resolve():
            open_count += 1
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", counted_open)
    result = pypmxvmd.preflight_pmx_operation(
        plan,
        selection,
        inputs={"source": source_path, "target": target_path},
    )

    assert result.ready
    assert open_count == 1


def test_face_selection_reorders_material_ranges_and_reports_face_mapping():
    model = _model()
    model.vertices.extend(
        [
            PmxVertex(position=[2.0, 0.0, 0.0], weight=[[0, 1.0]]),
            PmxVertex(position=[3.0, 0.0, 0.0], weight=[[0, 1.0]]),
            PmxVertex(position=[2.0, 1.0, 0.0], weight=[[0, 1.0]]),
        ]
    )
    model.faces.append([3, 4, 5])
    model.materials[0].face_count = 3
    model.materials.append(PmxMaterial(name_jp="下装", face_count=3))
    graph = analyze_part(
        model,
        selection=PmxPartSelection(face_indices=(1,)),
    )
    result = pypmxvmd.extract_part(model, analysis=graph)
    assert result.mapping["face"] == {1: 0}
    assert result.model.faces == [[0, 1, 2]]
    assert [material.face_count for material in result.model.materials] == [3]
    assert result.report["strict_roundtrip"] is True


def test_binding_alias_append_drop_and_transform_order():
    source = _model()
    source.bones[0].name_jp = "服装センター"
    target = _model()
    target.bones[0].name_jp = "センター"
    bound = pypmxvmd.bind_part_to_target(
        source,
        target,
        bone_binding=pypmxvmd.PmxBoneBinding(
            aliases={"服装センター": "センター"},
            unmatched_source="append",
        ),
        transform=pypmxvmd.PmxCoordinateTransform(
            scale=2.0,
            rotation=(0.0, 0.0, 0.0, 1.0),
            translation=(1.0, 0.0, 0.0),
        ),
    )
    assert bound.report["reused_bones"] == {0: 0}
    assert bound.model.vertices[1].position == [3.0, 0.0, 0.0]


def test_weighted_bone_rest_pose_covers_layouts_without_changing_physics():
    source = build_outfit_fixture(include_morphs=False, index_size=4)
    target = build_outfit_fixture(include_morphs=False, index_size=4)
    source.header.version = target.header.version = 2.1
    source.vertices[0].weight_mode = WeightMode.BDEF1
    source.vertices[0].weight = [[0, 1.0]]
    source.vertices[1].weight_mode = WeightMode.BDEF2
    source.vertices[1].weight = [[0, 0.5], [1, 0.5]]
    source.vertices[2].weight_mode = WeightMode.BDEF4
    source.vertices[2].weight = [[0, 0.25], [1, 0.25], [2, 0.25], [0, 0.25]]
    source.vertices[3].weight_mode = WeightMode.SDEF
    source.vertices[3].weight = [[1, 0.5], [2, 0.5]]
    source.vertices[3].sdef_c = [0.0, 0.0, 0.0]
    source.vertices[3].sdef_r0 = [0.1, 0.0, 0.0]
    source.vertices[3].sdef_r1 = [0.0, 0.1, 0.0]
    source.vertices[4].weight_mode = WeightMode.QDEF
    source.vertices[4].weight = [[2, 0.25], [1, 0.25], [0, 0.25], [2, 0.25]]
    target.bones[0].position = [0.0, 0.0, 0.0]
    target.bones[1].position = [3.0, 0.0, 0.0]
    target.bones[2].position = [6.0, 0.0, 0.0]
    before = inspect_pmx(source).identity.sha256
    target_before = inspect_pmx(target).identity.sha256
    rigid_body_positions = [list(item.position) for item in source.rigidbodies]
    joint_positions = [list(item.position) for item in source.joints]
    result = weighted_bone_rest_pose(source, target, bone_mapping={0: 0, 1: 1, 2: 2})

    assert result.report["mode"] == "weighted_bone_rest_pose"
    assert result.report["source"]["sha256"] == before
    assert result.report["weight_mode_counts"] == {
        "bdef1": 3,
        "bdef2": 3,
        "bdef4": 1,
        "qdef": 1,
        "sdef": 1,
    }
    assert result.model.vertices[1].position[0] == pytest.approx(1.5)
    assert result.model.vertices[2].position[0] == pytest.approx(0.75)
    assert result.model.vertices[3].position[0] == pytest.approx(3.5)
    assert result.model.vertices[3].sdef_c == pytest.approx([1.5, 0.0, 0.0])
    assert result.model.vertices[3].sdef_r0 == pytest.approx([1.6, 0.0, 0.0])
    assert result.model.vertices[3].sdef_r1 == pytest.approx([1.5, 0.1, 0.0])
    assert result.model.vertices[4].position[0] == pytest.approx(4.25)
    assert [item.position for item in result.model.rigidbodies] == rigid_body_positions
    assert [item.position for item in result.model.joints] == joint_positions
    assert result.report["retargeted_sdef_vertex_count"] == 1
    assert result.report["retargeted_rigid_body_count"] == 0
    assert result.report["retargeted_joint_count"] == 0
    assert result.report["unchanged_sections"] == ["rigid_body", "joint"]
    assert inspect_pmx(source).identity.sha256 == before
    assert inspect_pmx(target).identity.sha256 == target_before


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda model: model.vertices[0].weight.pop(), "requires 1"),
        (
            lambda model: model.vertices[0].weight.__setitem__(0, [0, float("nan")]),
            "finite",
        ),
        (
            lambda model: model.vertices[0].weight.__setitem__(0, [99, 1.0]),
            "out of range",
        ),
    ],
)
def test_weighted_bone_rest_pose_rejects_invalid_weight_layouts(mutate, message):
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    mutate(source)
    with pytest.raises(pypmxvmd.PmxCapabilityError, match=message):
        weighted_bone_rest_pose(source, target, bone_mapping={0: 0, 1: 1, 2: 2})


def test_weighted_bone_rest_pose_rejects_qdef_in_pmx20_and_parent_cycles():
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    source.vertices[0].weight_mode = WeightMode.QDEF
    source.vertices[0].weight = [[0, 0.25]] * 4
    with pytest.raises(pypmxvmd.PmxCapabilityError, match=r"QDEF requires PMX 2\.1"):
        weighted_bone_rest_pose(source, target, bone_mapping={0: 0, 1: 1, 2: 2})

    source = build_outfit_fixture(include_morphs=False)
    source.bones[0].parent_index = 1
    source.bones[1].parent_index = 0
    with pytest.raises(pypmxvmd.PmxCapabilityError, match="parent cycle"):
        weighted_bone_rest_pose(source, target, bone_mapping={0: 0, 1: 1, 2: 2})


def test_weighted_bone_rest_pose_inherits_mapped_parent_delta():
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    target.bones[0].position = [2.0, 0.0, 0.0]
    source.vertices[2].weight = [[0, 1.0], [-1, 0.0], [-1, 0.0], [-1, 0.0]]

    result = weighted_bone_rest_pose(source, target, bone_mapping={0: 0})

    assert result.report["bone_deltas"] == {
        "0": [2.0, 0.0, 0.0],
        "1": [2.0, 0.0, 0.0],
        "2": [2.0, 0.0, 0.0],
    }
    assert result.model.vertices[3].position[0] == pytest.approx(4.0)
    assert result.model.vertices[2].position[0] == pytest.approx(2.0)


@pytest.mark.parametrize(
    ("mapping", "message"),
    [
        ({True: 0}, "must be integers"),
        ({3: 0}, "local Bone index out of range"),
        ({0: 3}, "target Bone index out of range"),
        ({0: 0, 1: 0}, "multiple part Bones"),
    ],
)
def test_weighted_bone_rest_pose_rejects_invalid_mapping(mapping, message):
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    with pytest.raises(pypmxvmd.PmxCapabilityError, match=message):
        weighted_bone_rest_pose(source, target, bone_mapping=mapping)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda source, _target: source.bones[0].position.__setitem__(
                0, float("nan")
            ),
            r"bones\[0\]\.position",
        ),
        (
            lambda _source, target: target.bones[0].position.__setitem__(
                0, float("inf")
            ),
            r"target\.bones\[0\]\.position",
        ),
        (
            lambda source, _target: setattr(source.vertices[3], "sdef_r0", None),
            r"vertices\[3\]\.sdef_r0",
        ),
    ],
)
def test_weighted_bone_rest_pose_rejects_invalid_rest_pose_data(mutate, message):
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    mutate(source, target)

    with pytest.raises(pypmxvmd.PmxCapabilityError, match=message):
        weighted_bone_rest_pose(source, target, bone_mapping={0: 0, 1: 1, 2: 2})


def test_weighted_bone_rest_pose_preserves_existing_part_mappings():
    source = build_outfit_fixture(include_morphs=False)
    target = build_outfit_fixture(include_morphs=False)
    part = pypmxvmd.PmxPartResult(
        source,
        {"vertex": {7: 0}},
        {"stage": "synthetic_extract"},
    )

    result = weighted_bone_rest_pose(part, target, bone_mapping={0: 0, 1: 1, 2: 2})

    assert result.mapping == {
        "vertex": {7: 0},
        "bone": {0: 0, 1: 1, 2: 2},
    }
    assert result.report["stage"] == "synthetic_extract"


def test_binding_transform_updates_vertex_normals():
    source = _model()
    for vertex in source.vertices:
        vertex.normal = [1.0, 0.0, 0.0]
    bound = pypmxvmd.bind_part_to_target(
        source,
        _model(),
        transform=pypmxvmd.PmxCoordinateTransform(
            rotation=(0.0, 0.0, 1.0, 0.0),
        ),
    )
    assert bound.model.vertices[0].normal == [-1.0, 0.0, 0.0]


def test_binding_transform_updates_sdef_and_morph_vectors():
    source = _model()
    source.vertices[0].weight_mode = WeightMode.SDEF
    source.vertices[0].weight = [[0, 0.5], [0, 0.5]]
    source.vertices[0].sdef_c = [1.0, 0.0, 0.0]
    source.vertices[0].sdef_r0 = [0.0, 1.0, 0.0]
    source.vertices[0].sdef_r1 = [0.0, 0.0, 1.0]
    source.morphs[0].items[0].offset = [1.0, 0.0, 0.0]
    bound = pypmxvmd.bind_part_to_target(
        source,
        _model(),
        transform=pypmxvmd.PmxCoordinateTransform(
            scale=2.0,
            translation=(1.0, 0.0, 0.0),
        ),
    )

    assert bound.model.vertices[0].sdef_c == [3.0, 0.0, 0.0]
    assert bound.model.vertices[0].sdef_r0 == [1.0, 2.0, 0.0]
    assert bound.model.morphs[0].items[0].offset == [2.0, 0.0, 0.0]


def test_part_extraction_remaps_tuple_weight_rows():
    source = _model()
    source.vertices[0].weight = [(0, 1.0)]
    target = _model()
    part = pypmxvmd.extract_part(
        source,
        selection=PmxPartSelection(material_names=("上衣",)),
    )
    assert part.model.vertices[0].weight == [[0, 1.0]]
    bound = pypmxvmd.bind_part_to_target(part, target)
    assert bound.model.vertices[0].weight == [[0, 1.0]]


def test_named_binding_targets_dynamic_bone_after_part_reindex():
    source = _model()
    source.bones = [
        PmxBone(name_jp="未选中"),
        PmxBone(name_jp="中心"),
        PmxBone(name_jp="Chest_L", parent_index=1, position=[0.5, 1.0, 0.0]),
    ]
    for vertex in source.vertices:
        vertex.weight = [[2, 1.0]]

    target = _model()
    target.bones = [PmxBone(name_jp="中心")]
    target.bones.append(
        PmxBone(name_jp="左胸上2", parent_index=0, position=[0.6, 1.1, 0.0])
    )
    graph = analyze_part(
        source,
        selection=PmxPartSelection(material_names=("上衣",)),
    )
    part = pypmxvmd.extract_part(source, analysis=graph)
    assert part.mapping["bone"][2] == 1

    bound = pypmxvmd.bind_part_to_target(
        part,
        target,
        bone_binding=pypmxvmd.PmxBoneBinding(
            explicit={"Chest_L": "左胸上2"},
            unmatched_source="append",
            missing="error",
        ),
    )
    assert bound.report["reused_bones"][1] == 1
    assert 2 not in bound.report["reused_bones"]


def test_surface_fit_pushes_inward_vertices_and_preserves_target():
    target = PmxModel()
    target.vertices = [
        PmxVertex(position=[-1.0, 0.0, -1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[1.0, 0.0, -1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[1.0, 0.0, 1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[-1.0, 0.0, 1.0], normal=[0.0, 1.0, 0.0]),
    ]
    target.faces = [[0, 1, 2], [0, 2, 3]]
    target.materials = [PmxMaterial(name_jp="Body", face_count=6)]
    target.bones = [PmxBone(name_jp="センター")]
    source = PmxModel()
    source.vertices = [
        PmxVertex(
            position=[-0.4, -0.25, -0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
        PmxVertex(
            position=[0.4, -0.25, -0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
        PmxVertex(
            position=[0.0, -0.25, 0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
    ]
    source.faces = [[0, 1, 2]]
    source.materials = [PmxMaterial(name_jp="上衣", face_count=3)]
    source.bones = [PmxBone(name_jp="服装")]
    before = target.to_list()
    result = fit_part_to_surface(
        source,
        target,
        config=PmxSurfaceFitConfig(
            target_material_names=("Body",),
            clearance=0.1,
            iterations=2,
            smoothing=0.0,
        ),
    )
    assert all(vertex.position[1] >= 0.099 for vertex in result.model.vertices)
    assert result.report["surface_fit"]["inside_surface_before"] == 3
    assert result.report["surface_fit"]["inside_surface_after"] == 0
    assert result.report["surface_fit"]["penetrating_before"] == 3
    assert result.report["surface_fit"]["penetrating_after"] == 0
    assert target.to_list() == before


@pytest.mark.parametrize(
    "kwargs",
    [
        {"target_material_indices": (True,)},
        {"target_material_indices": (-1,)},
        {"target_material_names": ("",)},
        {"clearance": "0.1"},
    ],
)
def test_surface_fit_config_rejects_invalid_material_selectors(kwargs):
    with pytest.raises(ValueError):
        PmxSurfaceFitConfig(**kwargs)


def test_surface_fit_rejects_empty_part():
    target = build_outfit_fixture(include_morphs=False, include_physics=False)
    with pytest.raises(pypmxvmd.PmxCapabilityError, match="at least one part vertex"):
        fit_part_to_surface(
            PmxModel(),
            target,
            config=PmxSurfaceFitConfig(target_material_names=("Body",)),
        )


def test_surface_fit_rejects_non_static_variant_mode(tmp_path: Path):
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    target = build_outfit_fixture(include_morphs=False, include_physics=False)
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    builder = pypmxvmd.PmxVariantBuilder(
        target=target_path,
        source=source_path,
        selection=PmxPartSelection(material_names=("服装",)),
        surface_fit=PmxSurfaceFitConfig(target_material_names=("Body",)),
    )
    builder.add_variant("controls", mode="preserve_controls")
    with pytest.raises(pypmxvmd.PmxCapabilityError, match="mode='static'"):
        builder.build()


def test_variant_builder_rolls_back_replaced_outputs(tmp_path: Path, monkeypatch):
    source = _model()
    target = _model()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    first = tmp_path / "first.pmx"
    second = tmp_path / "second.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    first.write_bytes(b"original first output")
    builder = pypmxvmd.PmxVariantBuilder(
        target=target_path,
        source=source_path,
        selection=PmxPartSelection(material_names=("上衣",)),
        output_policy="overwrite",
    )
    builder.add_variant("first", output_path=first)
    builder.add_variant("second", output_path=second)
    original_replace = outfit_module.os.replace
    calls = 0

    def fail_on_second_replace(source_path, target_path):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("simulated replacement failure")
        return original_replace(source_path, target_path)

    monkeypatch.setattr(outfit_module.os, "replace", fail_on_second_replace)
    with pytest.raises(OSError, match="simulated replacement failure"):
        builder.build()
    assert first.read_bytes() == b"original first output"
    assert not second.exists()


def test_variant_builder_cleans_staging_file_when_output_write_fails(
    tmp_path: Path, monkeypatch
):
    source = _model()
    target = _model()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    output = tmp_path / "failed.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    builder = pypmxvmd.PmxVariantBuilder(
        target=target_path,
        source=source_path,
        selection=PmxPartSelection(material_names=("上衣",)),
    )
    builder.add_variant("failed", output_path=output)

    original_fdopen = outfit_module.os.fdopen

    def fail_binary_open(fd, mode="r", *args, **kwargs):
        if mode == "wb":
            raise OSError("simulated staging open failure")
        return original_fdopen(fd, mode, *args, **kwargs)

    monkeypatch.setattr(outfit_module.os, "fdopen", fail_binary_open)
    with pytest.raises(OSError, match="simulated staging open failure"):
        builder.build()

    assert not output.exists()
    assert not tuple(tmp_path.glob(f".{output.name}.*.tmp"))


def test_variant_builder_applies_surface_fit_after_each_bake(tmp_path: Path):
    target = PmxModel()
    target.vertices = [
        PmxVertex(position=[-1.0, 0.0, -1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[1.0, 0.0, -1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[1.0, 0.0, 1.0], normal=[0.0, 1.0, 0.0]),
        PmxVertex(position=[-1.0, 0.0, 1.0], normal=[0.0, 1.0, 0.0]),
    ]
    target.faces = [[0, 1, 2], [0, 2, 3]]
    target.materials = [PmxMaterial(name_jp="Body", face_count=6)]
    target.bones = [PmxBone(name_jp="中心")]
    source = PmxModel()
    source.vertices = [
        PmxVertex(
            position=[-0.4, -0.25, -0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
        PmxVertex(
            position=[0.4, -0.25, -0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
        PmxVertex(
            position=[0.0, -0.25, 0.4],
            normal=[0.0, 1.0, 0.0],
            weight=[[0, 1.0]],
        ),
    ]
    source.faces = [[0, 1, 2]]
    source.materials = [PmxMaterial(name_jp="Top", face_count=3)]
    source.bones = [PmxBone(name_jp="服装")]
    target_path = tmp_path / "target.pmx"
    source_path = tmp_path / "source.pmx"
    output_path = tmp_path / "fitted.pmx"
    pypmxvmd.save_pmx(target, target_path)
    pypmxvmd.save_pmx(source, source_path)
    before = target.to_list()
    result = (
        pypmxvmd.PmxVariantBuilder(
            target=target_path,
            source=source_path,
            selection=PmxPartSelection(material_names=("Top",)),
            surface_fit=PmxSurfaceFitConfig(
                target_material_names=("Body",),
                clearance=0.1,
                smoothing=0.0,
            ),
        )
        .add_variant("fitted", output_path=output_path)
        .build()
    )
    variant = result.variants[0]
    assert variant.report["surface_fit"]["inside_surface_before"] == 3
    assert variant.report["surface_fit"]["inside_surface_after"] == 0
    assert all(vertex.position[1] >= 0.099 for vertex in variant.model.vertices[-3:])
    assert output_path.is_file()
    assert target.to_list() == before


def test_variant_builder_isolates_variants_and_protects_inputs(tmp_path: Path):
    source = _model()
    target = _model()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    output_a = tmp_path / "a.pmx"
    output_b = tmp_path / "b.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)
    builder = pypmxvmd.PmxVariantBuilder(
        source=source_path,
        target=target_path,
        selection=PmxPartSelection(
            material_names=("上衣",), include_morph_names=("上着P2",)
        ),
    )
    builder.add_variant("a", morph_state={"上着P2": 0.0}, output_path=output_a)
    builder.add_variant("b", morph_state={"上着P2": 1.0}, output_path=output_b)
    result = builder.build()
    assert [item.name for item in result.variants] == ["a", "b"]
    assert output_a.is_file() and output_b.is_file()
    assert result.models[0].vertices != result.models[1].vertices
    with pytest.raises(PmxPlanError, match="cannot overwrite an input"):
        pypmxvmd.PmxVariantBuilder(
            source=source_path,
            target=target_path,
            selection=PmxPartSelection(material_names=("上衣",)),
        ).add_variant("bad", output_path=source_path).build()


@pytest.mark.parametrize("index_size", [1, 2, 4])
def test_outfit_fixture_covers_all_pmx20_morphs_and_cross_section_remapping(
    index_size: int,
):
    model = build_outfit_fixture(index_size=index_size)
    analysis = analyze_part(
        model,
        selection=PmxPartSelection(
            material_names=("配件", "服装"),
            morph_indices=tuple(range(len(model.morphs))),
            rigid_body_indices=(0, 1),
            joint_indices=(0, 1),
            include_display_frames=True,
        ),
    )
    assert analysis.ready
    extracted = pypmxvmd.extract_part(model, analysis=analysis)
    assert extracted.report["strict_roundtrip"] is True
    assert [m.morph_type for m in extracted.model.morphs] == [
        MorphType.VERTEX,
        MorphType.UV,
        MorphType.EXTENDED_UV1,
        MorphType.EXTENDED_UV2,
        MorphType.EXTENDED_UV3,
        MorphType.EXTENDED_UV4,
        MorphType.MATERIAL,
        MorphType.BONE,
        MorphType.GROUP,
    ]
    assert [material.face_count for material in extracted.model.materials] == [3, 3]
    assert extracted.model.faces == [[0, 1, 2], [3, 4, 5]]
    assert len(extracted.model.frames) == 1
    assert len(extracted.model.rigidbodies) == 2
    assert len(extracted.model.joints) == 2
    assert all(
        0 <= int(weight[0]) < len(extracted.model.bones)
        for vertex in extracted.model.vertices
        for weight in vertex.weight
        if weight and int(weight[0]) >= 0
    )


@pytest.mark.parametrize("index_size", [1, 2, 4])
def test_outfit_api_fails_closed_for_pmx21_flip_impulse_and_soft_body(
    tmp_path: Path, index_size: int
):
    payload, _ = build_pmx21_fixture(index_size=index_size)
    path = tmp_path / f"pmx21-{index_size}.pmx"
    path.write_bytes(payload)
    model = pypmxvmd.load_pmx(path)
    flip = analyze_part(model, selection=PmxPartSelection(morph_indices=(1,)))
    assert any(item.code == "unsupported_high_level_pmx21" for item in flip.unresolved)
    with pytest.raises(pypmxvmd.PmxQueryError, match="unresolved"):
        pypmxvmd.extract_part(model, analysis=flip)
    soft = analyze_part(model, selection=PmxPartSelection(soft_body_indices=(0,)))
    assert any(
        item.code == "unsupported_soft_body_extraction" for item in soft.unresolved
    )
    with pytest.raises(pypmxvmd.PmxQueryError, match="unresolved"):
        pypmxvmd.extract_part(model, analysis=soft)


def test_safe_removal_keeps_shared_bones_rigid_bodies_and_joints():
    target = build_outfit_fixture(include_morphs=False, cloth_name="原服装")
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    part = pypmxvmd.extract_part(
        source,
        selection=PmxPartSelection(material_names=("服装",)),
    )
    result = pypmxvmd.assemble_part(
        target,
        part,
        removal_policy=pypmxvmd.PmxRemovalPolicy(
            target_materials=("原服装",),
            orphan_vertices="compact_if_safe",
        ),
    )
    assert result.report["removal_report"]["removed_bones"] == (1,)
    assert result.report["removal_report"]["removed_rigid_bodies"] == (0,)
    assert result.report["removal_report"]["removed_joints"] == (0,)
    # The replacement part legitimately reintroduces its clothing bone; the
    # removal report proves the target's exclusive bone was deleted first.
    assert [bone.name_jp for bone in result.model.bones] == ["中心", "共享骨", "服装骨"]
    assert [body.name_jp for body in result.model.rigidbodies] == ["共享刚体"]
    assert [joint.name_jp for joint in result.model.joints] == ["共享关节"]
    assert (
        result.model.joints[0].rigidbody1_index,
        result.model.joints[0].rigidbody2_index,
    ) == (0, 0)
    assert len(result.model.vertices) == 9


def test_target_cleanup_drops_material_morph_and_exclusive_physics_with_orphans():
    target = build_outfit_fixture(cloth_name="原服装")
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    part = pypmxvmd.extract_part(
        source,
        selection=PmxPartSelection(material_names=("服装",)),
    )

    result = pypmxvmd.assemble_part(
        target,
        part,
        removal_policy=pypmxvmd.PmxRemovalPolicy(
            target_materials=("原服装",),
            bones="keep",
            rigid_bodies="dependency_only",
            joints="dependency_only",
            orphan_vertices="keep",
            morph_references="drop",
        ),
    )

    report = result.report["removal_report"]
    assert report["removed_material_indices"] == (1,)
    assert report["removed_face_indices"] == (1,)
    assert report["removed_vertex_indices"] == ()
    assert report["removed_bones"] == ()
    assert report["removed_rigid_bodies"] == (0,)
    assert report["removed_joints"] == (0,)
    assert report["dropped_morph_items"] == ({"morph": 6, "item": 0, "material": 1},)
    assert [body.name_jp for body in result.model.rigidbodies] == ["共享刚体"]
    assert [joint.name_jp for joint in result.model.joints] == ["共享关节"]
    assert [bone.name_jp for bone in result.model.bones[:3]] == [
        "中心",
        "服装骨",
        "共享骨",
    ]
    assert target.materials[1].name_jp == "原服装"


def test_target_cleanup_candidate_requires_explicit_target_materials():
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    target = build_outfit_fixture(include_morphs=False, include_physics=False)
    plan = plan_pmx_operation(
        operation="assemble_variants",
        inputs={"source": source, "target": target},
        selection=PmxPartSelection(material_names=("服装",)),
        variants=({"name": "p1"},),
        removal_policy=pypmxvmd.PmxRemovalPolicy(
            target_materials=("服装",), morph_references="drop"
        ),
    )
    cleanup = {
        item.edits[0].after: item.status
        for item in plan.candidates
        if item.category == "target_cleanup"
    }
    assert cleanup == {
        "preserve_target": "blocked",
        "remove_target_dedicated": "proposed",
    }


def test_safe_removal_rejects_active_morph_and_display_frame_references():
    target = build_outfit_fixture(cloth_name="原服装")
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    part = pypmxvmd.extract_part(
        source,
        selection=PmxPartSelection(material_names=("服装",)),
    )
    with pytest.raises(pypmxvmd.PmxTransactionError, match="Material referenced"):
        pypmxvmd.assemble_part(
            target,
            part,
            removal_policy=pypmxvmd.PmxRemovalPolicy(
                target_materials=("原服装",),
                orphan_vertices="compact_if_safe",
            ),
        )

    target = build_outfit_fixture(include_morphs=False, cloth_name="原服装")
    target.frames = [PmxFrame(items=[PmxFrameItem(False, 1)])]
    target.validate()
    with pytest.raises(
        pypmxvmd.PmxAssemblyError, match="Bones referenced by a Display Frame"
    ):
        pypmxvmd.assemble_part(
            target,
            part,
            removal_policy=pypmxvmd.PmxRemovalPolicy(
                target_materials=("原服装",),
                orphan_vertices="compact_if_safe",
            ),
        )


def test_safe_removal_rejects_soft_body_references():
    target = build_outfit_fixture(include_morphs=False, cloth_name="原服装")
    target.header.version = 2.1
    target.softbodies = [
        PmxSoftBody(
            name_jp="服装软体",
            name_en="Cloth soft body",
            material_index=1,
            anchors=[PmxSoftBodyAnchor(0, 3)],
            pin_vertex_indices=[3],
        )
    ]
    target.validate()
    source = build_outfit_fixture(include_morphs=False, include_physics=False)
    part = pypmxvmd.extract_part(
        source,
        selection=PmxPartSelection(material_names=("服装",)),
    )
    with pytest.raises(pypmxvmd.PmxTransactionError, match="softbodies"):
        pypmxvmd.assemble_part(
            target,
            part,
            removal_policy=pypmxvmd.PmxRemovalPolicy(
                target_materials=("原服装",),
                orphan_vertices="compact_if_safe",
            ),
        )


def test_variant_builder_failure_matrix_is_atomic(tmp_path: Path):
    source = _model()
    target = _model()
    source_path = tmp_path / "source.pmx"
    target_path = tmp_path / "target.pmx"
    pypmxvmd.save_pmx(source, source_path)
    pypmxvmd.save_pmx(target, target_path)

    duplicate = tmp_path / "duplicate.pmx"
    builder = pypmxvmd.PmxVariantBuilder(
        source=source_path,
        target=target_path,
        selection=PmxPartSelection(material_names=("上衣",)),
    )
    builder.add_variant("a", output_path=duplicate)
    builder.add_variant("b", output_path=duplicate)
    with pytest.raises(pypmxvmd.PmxPlanError, match="duplicate variant output path"):
        builder.build()
    assert not duplicate.exists()

    existing = tmp_path / "existing.pmx"
    existing.write_bytes(b"keep me")
    with pytest.raises(pypmxvmd.PmxPlanError, match="already exists"):
        pypmxvmd.PmxVariantBuilder(
            source=source_path,
            target=target_path,
            selection=PmxPartSelection(material_names=("上衣",)),
        ).add_variant("existing", output_path=existing).build()
    assert existing.read_bytes() == b"keep me"

    first = tmp_path / "first.pmx"
    failed = tmp_path / "failed.pmx"
    builder = pypmxvmd.PmxVariantBuilder(
        source=source_path,
        target=target_path,
        selection=PmxPartSelection(material_names=("上衣",)),
    )
    builder.add_variant("first", output_path=first)
    builder.add_variant(
        "failed", morph_state={"does-not-exist": 1.0}, output_path=failed
    )
    with pytest.raises(pypmxvmd.PmxQueryError, match="unknown morph"):
        builder.build()
    assert not first.exists()
    assert not failed.exists()
