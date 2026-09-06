"""Material-local vertex limit detection and repair contracts."""

from __future__ import annotations

import hashlib
from copy import copy
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

import pypmxvmd
from pypmxvmd.common.models.pmx import (
    PmxHeader,
    PmxMaterial,
    PmxModel,
    PmxMorph,
    PmxMorphItemMaterial,
    PmxSoftBody,
    PmxVertex,
)
from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.pmx.material_compatibility import (
    _protected_semantic_fingerprint,
)
from pypmxvmd.common.pmx.types import MorphType
from pypmxvmd.common.pmx.writer import PmxWriter


def _boundary_model(unique_vertex_count: int) -> PmxModel:
    model = PmxModel()
    model.vertices = [PmxVertex()] * unique_vertex_count
    indices = list(range(unique_vertex_count))
    while len(indices) % 3:
        indices.append(0)
    model.faces = [indices[index : index + 3] for index in range(0, len(indices), 3)]
    model.materials = [
        PmxMaterial(
            name_jp="Body",
            name_en="Body",
            face_count=len(indices),
        )
    ]
    return model


def _repair_model() -> PmxModel:
    model = PmxModel()
    model.header = PmxHeader(version=2.1, name_jp="材質分割", name_en="Split")
    model.vertices = [
        PmxVertex(position=[float(index), 0.0, 0.0]) for index in range(15)
    ]
    model.faces = [
        [0, 1, 2],
        [3, 4, 5],
        [6, 7, 8],
        [9, 10, 11],
        [12, 13, 14],
    ]
    model.materials = [
        PmxMaterial(name_jp="Body", name_en="Body", face_count=6),
        PmxMaterial(name_jp="服", name_en="Outfit", face_count=3),
        PmxMaterial(name_jp="Body_2", name_en="Body_2", face_count=6),
    ]
    model.morphs = [
        PmxMorph(
            name_jp="材質モーフ",
            morph_type=MorphType.MATERIAL,
            items=[
                PmxMorphItemMaterial(0),
                PmxMorphItemMaterial(-1),
                PmxMorphItemMaterial(1),
                PmxMorphItemMaterial(2),
            ],
        )
    ]
    model.softbodies = [
        PmxSoftBody(name_jp="服ソフト", material_index=1),
        PmxSoftBody(name_jp="後続ソフト", material_index=2),
    ]
    return model


def test_detect_material_vertex_limit_exact_boundary_and_overflow() -> None:
    exact = pypmxvmd.detect_material_vertex_limit_issues(_boundary_model(65_535))
    overflow = pypmxvmd.detect_material_vertex_limit_issues(_boundary_model(65_536))

    assert exact.has_issues is False
    assert exact.maximum_unique_vertex_count == 65_535
    assert overflow.has_issues is True
    assert overflow.issues[0].material_index == 0
    assert overflow.issues[0].overflow_count == 1
    assert overflow.to_dict()["issues"][0]["name_jp"] == "Body"


def test_repair_splits_multiple_materials_and_remaps_references(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source.pmx"
    output = tmp_path / "repaired.pmx"
    pypmxvmd.save_pmx(_repair_model(), source)
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()

    result = pypmxvmd.repair_material_vertex_limits(
        source,
        output,
        vertex_limit=5,
        batch_target=5,
    )
    repaired = pypmxvmd.load_pmx(output)

    assert result.before.has_issues is True
    assert result.after.has_issues is False
    assert len(result.splits) == 2
    assert [batch.unique_vertex_count for batch in result.splits[0].batches] == [
        3,
        3,
    ]
    assert [material.face_count for material in repaired.materials] == [3, 3, 3, 3, 3]
    assert [material.name_jp for material in repaired.materials] == [
        "Body",
        "Body_2_2",
        "服",
        "Body_2",
        "Body_2_2_2",
    ]
    assert [item.material_index for item in repaired.morphs[0].items] == [
        0,
        1,
        -1,
        2,
        3,
        4,
    ]
    assert [item.material_index for item in repaired.softbodies] == [2, 3]
    assert result.material_morph_items_duplicated == 2
    assert result.material_morph_items_remapped == 2
    assert result.soft_body_material_indices_remapped == 2
    assert result.strict_reparse is True
    assert result.geometry_preserved is True
    assert hashlib.sha256(source.read_bytes()).hexdigest() == source_hash
    assert result.output_sha256 == hashlib.sha256(output.read_bytes()).hexdigest()
    with pytest.raises(FrozenInstanceError):
        result.output_path = "changed.pmx"  # type: ignore[misc]


def test_repair_preserves_shared_vertices_and_face_order(tmp_path: Path) -> None:
    model = PmxModel()
    model.vertices = [PmxVertex() for _ in range(6)]
    model.faces = [[0, 1, 2], [2, 3, 4], [0, 4, 5]]
    model.materials = [PmxMaterial(name_jp="Shared", face_count=9)]
    source = tmp_path / "shared.pmx"
    output = tmp_path / "shared-repaired.pmx"
    pypmxvmd.save_pmx(model, source)

    result = pypmxvmd.repair_material_vertex_limits(
        source,
        output,
        vertex_limit=5,
        batch_target=5,
    )
    repaired = pypmxvmd.load_pmx(output)

    assert repaired.faces == model.faces
    assert [batch.unique_vertex_count for batch in result.splits[0].batches] == [5, 3]
    assert [material.face_count for material in repaired.materials] == [6, 3]


def test_repair_checks_expected_issues_during_its_source_parse(tmp_path: Path) -> None:
    source = tmp_path / "source.pmx"
    accepted_output = tmp_path / "accepted.pmx"
    rejected_output = tmp_path / "rejected.pmx"
    pypmxvmd.save_pmx(_repair_model(), source)
    report = pypmxvmd.detect_material_vertex_limit_issues(source, vertex_limit=5)

    accepted = pypmxvmd.repair_material_vertex_limits(
        source,
        accepted_output,
        vertex_limit=5,
        batch_target=5,
        expected_issues=report.issues,
    )

    stale_issue = pypmxvmd.MaterialVertexUsage(
        material_index=report.issues[0].material_index,
        name_jp=report.issues[0].name_jp,
        name_en=report.issues[0].name_en,
        face_vertex_count=report.issues[0].face_vertex_count,
        triangle_count=report.issues[0].triangle_count,
        unique_vertex_count=report.issues[0].unique_vertex_count + 1,
        vertex_limit=report.issues[0].vertex_limit,
    )
    with pytest.raises(
        pypmxvmd.MaterialVertexPreconditionError,
        match="expected repair precondition",
    ):
        pypmxvmd.repair_material_vertex_limits(
            source,
            rejected_output,
            vertex_limit=5,
            batch_target=5,
            expected_issues=(stale_issue, *report.issues[1:]),
        )

    assert accepted.strict_reparse is True
    assert not rejected_output.exists()


def test_protected_semantic_fingerprint_covers_vertex_payload_and_faces() -> None:
    model = _repair_model()
    material_only_change = copy(model)
    material_only_change.materials = list(model.materials)
    material_only_change.materials[0] = copy(model.materials[0])
    material_only_change.materials[0].name_jp = "Changed"
    vertex_change = copy(model)
    vertex_change.vertices = list(model.vertices)
    vertex_change.vertices[0] = copy(model.vertices[0])
    vertex_change.vertices[0].uv = [0.25, 0.75]
    face_change = copy(model)
    face_change.faces = [*model.faces[:-1], list(reversed(model.faces[-1]))]

    original = _protected_semantic_fingerprint(model)

    assert _protected_semantic_fingerprint(material_only_change) == original
    assert _protected_semantic_fingerprint(vertex_change) != original
    assert _protected_semantic_fingerprint(face_change) != original


def test_repair_copy_on_write_only_clones_changed_records(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "source.pmx"
    output = tmp_path / "repaired.pmx"
    pypmxvmd.save_pmx(_repair_model(), source)
    source_model = pypmxvmd.load_pmx(source)
    parsed_source = False
    written_models: list[PmxModel] = []
    original_parse_file = PmxParser.parse_file
    original_write_file = PmxWriter.write_file

    def parse_file(
        parser: PmxParser,
        file_path: str | Path,
        *args: object,
        **kwargs: object,
    ) -> PmxModel:
        nonlocal parsed_source
        if Path(file_path).resolve() == source.resolve() and not parsed_source:
            parsed_source = True
            return source_model
        return original_parse_file(parser, file_path, *args, **kwargs)

    def write_file(writer: PmxWriter, model: PmxModel, file_path: str | Path) -> None:
        written_models.append(model)
        original_write_file(writer, model, file_path)

    monkeypatch.setattr(PmxParser, "parse_file", parse_file)
    monkeypatch.setattr(PmxWriter, "write_file", write_file)

    pypmxvmd.repair_material_vertex_limits(
        source,
        output,
        vertex_limit=5,
        batch_target=5,
    )

    repaired = written_models[0]
    assert repaired is not source_model
    assert repaired.vertices is source_model.vertices
    assert repaired.faces is source_model.faces
    assert repaired.bones is source_model.bones
    assert repaired.materials[2] is source_model.materials[1]
    assert repaired.materials[0] is not source_model.materials[0]
    assert repaired.morphs[0] is not source_model.morphs[0]
    assert repaired.morphs[0].items[2] is source_model.morphs[0].items[1]
    assert repaired.softbodies[0] is not source_model.softbodies[0]
    assert [item.face_count for item in source_model.materials] == [6, 3, 6]
    assert [item.material_index for item in source_model.morphs[0].items] == [
        0,
        -1,
        1,
        2,
    ]
    assert [item.material_index for item in source_model.softbodies] == [1, 2]


@pytest.mark.parametrize(
    ("vertex_limit", "batch_target", "error"),
    [
        (True, 5, TypeError),
        (2, 2, ValueError),
        (5, 6, ValueError),
    ],
)
def test_repair_rejects_invalid_limits(
    tmp_path: Path,
    vertex_limit: int,
    batch_target: int,
    error: type[Exception],
) -> None:
    with pytest.raises(error):
        pypmxvmd.repair_material_vertex_limits(
            tmp_path / "source.pmx",
            tmp_path / "output.pmx",
            vertex_limit=vertex_limit,
            batch_target=batch_target,
        )


def test_repair_refuses_noop_and_existing_output(tmp_path: Path) -> None:
    source = tmp_path / "source.pmx"
    output = tmp_path / "output.pmx"
    pypmxvmd.save_pmx(_boundary_model(3), source)

    with pytest.raises(ValueError, match="no material vertex limit issues"):
        pypmxvmd.repair_material_vertex_limits(
            source,
            output,
            vertex_limit=5,
            batch_target=5,
        )
    assert not output.exists()

    output.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        pypmxvmd.repair_material_vertex_limits(
            source,
            output,
            vertex_limit=5,
            batch_target=5,
        )
    assert output.read_bytes() == b"keep"
