"""Detect and repair per-material vertex batches for 16-bit game renderers."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from copy import copy
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypmxvmd.common.models.pmx import PmxMaterial, PmxModel, PmxMorphItemMaterial
from pypmxvmd.common.parsers.pmx_parser import PmxParser
from pypmxvmd.common.pmx.writer import PmxWriter

UINT16_VERTEX_LIMIT = 65_535
DEFAULT_MATERIAL_BATCH_TARGET = 60_000


class MaterialVertexPreconditionError(ValueError):
    """The current PMX material usage no longer matches an approved repair."""


@dataclass(frozen=True, slots=True)
class MaterialVertexUsage:
    """Unique vertex usage for one contiguous PMX Material face range."""

    material_index: int
    name_jp: str
    name_en: str
    face_vertex_count: int
    triangle_count: int
    unique_vertex_count: int
    vertex_limit: int

    @property
    def exceeds_limit(self) -> bool:
        return self.unique_vertex_count > self.vertex_limit

    @property
    def overflow_count(self) -> int:
        return max(0, self.unique_vertex_count - self.vertex_limit)

    def to_dict(self) -> dict[str, Any]:
        return {
            "material_index": self.material_index,
            "name_jp": self.name_jp,
            "name_en": self.name_en,
            "face_vertex_count": self.face_vertex_count,
            "triangle_count": self.triangle_count,
            "unique_vertex_count": self.unique_vertex_count,
            "vertex_limit": self.vertex_limit,
            "exceeds_limit": self.exceeds_limit,
            "overflow_count": self.overflow_count,
        }


@dataclass(frozen=True, slots=True)
class MaterialVertexLimitReport:
    """Read-only material batch compatibility report."""

    vertex_limit: int
    materials: tuple[MaterialVertexUsage, ...]

    @property
    def issues(self) -> tuple[MaterialVertexUsage, ...]:
        return tuple(item for item in self.materials if item.exceeds_limit)

    @property
    def has_issues(self) -> bool:
        return bool(self.issues)

    @property
    def maximum_unique_vertex_count(self) -> int:
        return max((item.unique_vertex_count for item in self.materials), default=0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "vertex_limit": self.vertex_limit,
            "has_issues": self.has_issues,
            "maximum_unique_vertex_count": self.maximum_unique_vertex_count,
            "materials": [item.to_dict() for item in self.materials],
            "issues": [item.to_dict() for item in self.issues],
        }


@dataclass(frozen=True, slots=True)
class MaterialVertexBatch:
    """One output batch created from an oversized source Material."""

    material_index: int
    name_jp: str
    name_en: str
    face_vertex_count: int
    triangle_count: int
    unique_vertex_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "material_index": self.material_index,
            "name_jp": self.name_jp,
            "name_en": self.name_en,
            "face_vertex_count": self.face_vertex_count,
            "triangle_count": self.triangle_count,
            "unique_vertex_count": self.unique_vertex_count,
        }


@dataclass(frozen=True, slots=True)
class MaterialVertexSplit:
    """Mapping from one oversized source Material to safe output batches."""

    source_material_index: int
    source_name_jp: str
    source_name_en: str
    source_unique_vertex_count: int
    batches: tuple[MaterialVertexBatch, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_material_index": self.source_material_index,
            "source_name_jp": self.source_name_jp,
            "source_name_en": self.source_name_en,
            "source_unique_vertex_count": self.source_unique_vertex_count,
            "batches": [item.to_dict() for item in self.batches],
        }


@dataclass(frozen=True, slots=True)
class MaterialVertexLimitRepairResult:
    """Verified result of a protected material batch repair."""

    source_path: str
    output_path: str
    source_sha256: str
    output_sha256: str
    vertex_limit: int
    batch_target: int
    before: MaterialVertexLimitReport
    after: MaterialVertexLimitReport
    splits: tuple[MaterialVertexSplit, ...]
    material_morph_items_duplicated: int
    material_morph_items_remapped: int
    soft_body_material_indices_remapped: int
    source_unchanged: bool = True
    geometry_preserved: bool = True
    strict_reparse: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_path": self.source_path,
            "output_path": self.output_path,
            "source_sha256": self.source_sha256,
            "output_sha256": self.output_sha256,
            "vertex_limit": self.vertex_limit,
            "batch_target": self.batch_target,
            "before": self.before.to_dict(),
            "after": self.after.to_dict(),
            "splits": [item.to_dict() for item in self.splits],
            "material_morph_items_duplicated": (self.material_morph_items_duplicated),
            "material_morph_items_remapped": self.material_morph_items_remapped,
            "soft_body_material_indices_remapped": (
                self.soft_body_material_indices_remapped
            ),
            "source_unchanged": self.source_unchanged,
            "geometry_preserved": self.geometry_preserved,
            "strict_reparse": self.strict_reparse,
        }


def _validated_vertex_limit(value: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")
    if not 3 <= value <= UINT16_VERTEX_LIMIT:
        raise ValueError(f"{name} must be between 3 and {UINT16_VERTEX_LIMIT}")
    return value


def _load_model(model_or_path: PmxModel | str | Path) -> PmxModel:
    if isinstance(model_or_path, PmxModel):
        return model_or_path
    if not isinstance(model_or_path, (str, Path)):
        raise TypeError("model_or_path must be a PmxModel or path")
    return PmxParser().parse_file(
        Path(model_or_path).expanduser().resolve(), strict_eof=True
    )


def _material_face_ranges(model: PmxModel) -> tuple[tuple[int, int], ...]:
    ranges: list[tuple[int, int]] = []
    face_start = 0
    for index, material in enumerate(model.materials):
        if (
            isinstance(material.face_count, bool)
            or not isinstance(material.face_count, int)
            or material.face_count < 0
            or material.face_count % 3
        ):
            raise ValueError(
                f"materials[{index}].face_count must be a non-negative multiple of 3"
            )
        triangle_count = material.face_count // 3
        face_end = face_start + triangle_count
        if face_end > len(model.faces):
            raise ValueError("Material face ranges exceed the PMX face table")
        ranges.append((face_start, face_end))
        face_start = face_end
    if face_start != len(model.faces):
        raise ValueError(
            "Material face ranges do not cover the complete PMX face table"
        )
    return tuple(ranges)


def detect_material_vertex_limit_issues(
    model_or_path: PmxModel | str | Path,
    *,
    vertex_limit: int = UINT16_VERTEX_LIMIT,
) -> MaterialVertexLimitReport:
    """Report Materials whose face ranges exceed a local vertex index limit."""
    selected_limit = _validated_vertex_limit(vertex_limit, "vertex_limit")
    model = _load_model(model_or_path)
    usages: list[MaterialVertexUsage] = []
    for material_index, (face_start, face_end) in enumerate(
        _material_face_ranges(model)
    ):
        material = model.materials[material_index]
        unique_vertices = {
            vertex_index
            for face in model.faces[face_start:face_end]
            for vertex_index in face
        }
        usages.append(
            MaterialVertexUsage(
                material_index=material_index,
                name_jp=material.name_jp,
                name_en=material.name_en,
                face_vertex_count=material.face_count,
                triangle_count=face_end - face_start,
                unique_vertex_count=len(unique_vertices),
                vertex_limit=selected_limit,
            )
        )
    return MaterialVertexLimitReport(selected_limit, tuple(usages))


def _split_faces(
    faces: list[list[int]], batch_target: int
) -> tuple[tuple[list[list[int]], int], ...]:
    batches: list[tuple[list[list[int]], int]] = []
    batch_faces: list[list[int]] = []
    batch_vertices: set[int] = set()
    for face in faces:
        face_vertices = set(face)
        if len(face_vertices) > batch_target:
            raise ValueError("One PMX face exceeds the material batch target")
        new_vertex_count = sum(
            vertex_index not in batch_vertices for vertex_index in face_vertices
        )
        if batch_faces and len(batch_vertices) + new_vertex_count > batch_target:
            batches.append((batch_faces, len(batch_vertices)))
            batch_faces = []
            batch_vertices = set()
        batch_faces.append(face)
        batch_vertices.update(face_vertices)
    if batch_faces:
        batches.append((batch_faces, len(batch_vertices)))
    return tuple(batches)


def _unique_split_name(base: str, part: int, used: set[str]) -> str:
    stem = base or "Material"
    candidate = f"{stem}_{part}"
    suffix = 2
    while candidate in used:
        candidate = f"{stem}_{part}_{suffix}"
        suffix += 1
    used.add(candidate)
    return candidate


def _update_fingerprint(
    digest: Any, section_name: bytes, section_payload: bytes
) -> None:
    digest.update(len(section_name).to_bytes(2, "little"))
    digest.update(section_name)
    digest.update(len(section_payload).to_bytes(8, "little"))
    digest.update(section_payload)


def _protected_semantic_fingerprint(model: PmxModel) -> str:
    """Hash canonical encodings of sections a Material split cannot change."""
    writer = PmxWriter()
    layout = writer.layout_for(model)
    digest = hashlib.sha256()
    _update_fingerprint(digest, b"vertices", writer._encode_vertices(model, layout))
    _update_fingerprint(digest, b"faces", writer._encode_faces(model, layout))
    _update_fingerprint(digest, b"textures", writer._encode_textures(model))
    _update_fingerprint(digest, b"bones", writer._encode_bones(model, layout))
    _update_fingerprint(digest, b"frames", writer._encode_display_frames(model, layout))
    _update_fingerprint(
        digest, b"rigidbodies", writer._encode_rigid_bodies(model, layout)
    )
    _update_fingerprint(digest, b"joints", writer._encode_joints(model, layout))
    return digest.hexdigest()


def _verify_published_output(
    target: Path,
    source: Path,
    source_model: PmxModel,
    source_hash: str,
    source_semantic_fingerprint: str,
    vertex_limit: int,
) -> tuple[MaterialVertexLimitReport, str]:
    output_model = PmxParser().parse_file(target, strict_eof=True)
    after = detect_material_vertex_limit_issues(output_model, vertex_limit=vertex_limit)
    if after.has_issues:
        raise RuntimeError("repaired PMX still exceeds the material vertex limit")
    if _protected_semantic_fingerprint(output_model) != source_semantic_fingerprint:
        raise RuntimeError(
            "strictly reparsed output changed protected PMX section semantics"
        )
    if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("source PMX changed while publishing material repair")
    return after, hashlib.sha256(target.read_bytes()).hexdigest()


def repair_material_vertex_limits(
    source_path: str | Path,
    output_path: str | Path,
    *,
    vertex_limit: int = UINT16_VERTEX_LIMIT,
    batch_target: int = DEFAULT_MATERIAL_BATCH_TARGET,
    expected_issues: Sequence[MaterialVertexUsage] | None = None,
) -> MaterialVertexLimitRepairResult:
    """Split oversized Material face ranges and write a verified new PMX file.

    ``expected_issues`` binds an approved repair plan to the source model without
    retaining or trusting a mutable ``PmxModel`` across calls. The precondition is
    checked against the same strict parse used for the repair.
    """
    if not isinstance(source_path, (str, Path)):
        raise TypeError("source_path must be a path")
    if not isinstance(output_path, (str, Path)):
        raise TypeError("output_path must be a path")
    selected_limit = _validated_vertex_limit(vertex_limit, "vertex_limit")
    selected_target = _validated_vertex_limit(batch_target, "batch_target")
    if selected_target > selected_limit:
        raise ValueError("batch_target must not exceed vertex_limit")

    source = Path(source_path).expanduser().resolve()
    target = Path(output_path).expanduser().resolve()
    if source == target:
        raise ValueError("output_path must differ from source_path")
    if target.suffix.lower() != ".pmx":
        raise ValueError("output_path must have a .pmx suffix")
    if target.exists():
        raise FileExistsError(f"output_path already exists: {target}")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"output directory does not exist: {target.parent}")

    source_bytes = source.read_bytes()
    source_hash = hashlib.sha256(source_bytes).hexdigest()
    source_model = PmxParser().parse_file(source, strict_eof=True)
    before = detect_material_vertex_limit_issues(
        source_model, vertex_limit=selected_limit
    )
    if expected_issues is not None:
        approved_issues = tuple(expected_issues)
        if not all(isinstance(item, MaterialVertexUsage) for item in approved_issues):
            raise TypeError("expected_issues must contain MaterialVertexUsage values")
        if before.issues != approved_issues:
            raise MaterialVertexPreconditionError(
                "source PMX material vertex issues do not match the expected repair "
                "precondition"
            )
    if not before.has_issues:
        raise ValueError("source PMX has no material vertex limit issues")

    source_semantic_fingerprint = _protected_semantic_fingerprint(source_model)
    repaired = copy(source_model)
    face_ranges = _material_face_ranges(source_model)
    used_names_jp = {material.name_jp for material in source_model.materials}
    used_names_en = {material.name_en for material in source_model.materials}
    new_materials: list[PmxMaterial] = []
    material_index_map: dict[int, tuple[int, ...]] = {}
    splits: list[MaterialVertexSplit] = []

    for usage, (face_start, face_end) in zip(
        before.materials, face_ranges, strict=True
    ):
        material = source_model.materials[usage.material_index]
        if not usage.exceeds_limit:
            output_index = len(new_materials)
            new_materials.append(material)
            material_index_map[usage.material_index] = (output_index,)
            continue

        face_batches = _split_faces(
            source_model.faces[face_start:face_end], selected_target
        )
        output_indices: list[int] = []
        output_batches: list[MaterialVertexBatch] = []
        for part, (batch_faces, unique_vertex_count) in enumerate(
            face_batches, start=1
        ):
            cloned = copy(material)
            if part > 1:
                cloned.name_jp = _unique_split_name(
                    material.name_jp, part, used_names_jp
                )
                cloned.name_en = _unique_split_name(
                    material.name_en, part, used_names_en
                )
            cloned.face_count = len(batch_faces) * 3
            output_index = len(new_materials)
            new_materials.append(cloned)
            output_indices.append(output_index)
            output_batches.append(
                MaterialVertexBatch(
                    material_index=output_index,
                    name_jp=cloned.name_jp,
                    name_en=cloned.name_en,
                    face_vertex_count=cloned.face_count,
                    triangle_count=len(batch_faces),
                    unique_vertex_count=unique_vertex_count,
                )
            )
        material_index_map[usage.material_index] = tuple(output_indices)
        splits.append(
            MaterialVertexSplit(
                source_material_index=usage.material_index,
                source_name_jp=usage.name_jp,
                source_name_en=usage.name_en,
                source_unique_vertex_count=usage.unique_vertex_count,
                batches=tuple(output_batches),
            )
        )
    repaired.materials = new_materials

    duplicated_morph_items = 0
    remapped_morph_items = 0
    repaired_morphs = []
    for morph in source_model.morphs:
        remapped_items: list[Any] = []
        morph_changed = False
        for item in morph.items:
            if not isinstance(item, PmxMorphItemMaterial) or item.material_index == -1:
                remapped_items.append(item)
                continue
            mapped_indices = material_index_map[item.material_index]
            if mapped_indices == (item.material_index,):
                remapped_items.append(item)
                continue
            morph_changed = True
            for output_index in mapped_indices:
                cloned = copy(item)
                cloned.material_index = output_index
                remapped_items.append(cloned)
            duplicated_morph_items += len(mapped_indices) - 1
            remapped_morph_items += int(mapped_indices[0] != item.material_index)
        if morph_changed:
            cloned_morph = copy(morph)
            cloned_morph.items = remapped_items
            repaired_morphs.append(cloned_morph)
        else:
            repaired_morphs.append(morph)
    repaired.morphs = repaired_morphs

    remapped_soft_bodies = 0
    repaired_soft_bodies = []
    for soft_body in source_model.softbodies:
        output_index = material_index_map[soft_body.material_index][0]
        if output_index != soft_body.material_index:
            cloned_soft_body = copy(soft_body)
            cloned_soft_body.material_index = output_index
            repaired_soft_bodies.append(cloned_soft_body)
            remapped_soft_bodies += 1
        else:
            repaired_soft_bodies.append(soft_body)
    repaired.softbodies = repaired_soft_bodies

    if _protected_semantic_fingerprint(repaired) != source_semantic_fingerprint:
        raise RuntimeError(
            "material repair unexpectedly changed unrelated PMX sections"
        )

    if hashlib.sha256(source.read_bytes()).hexdigest() != source_hash:
        raise RuntimeError("source PMX changed during material repair")
    repaired.parse_report = None
    PmxWriter().write_file(repaired, target)
    try:
        after, output_hash = _verify_published_output(
            target,
            source,
            source_model,
            source_hash,
            source_semantic_fingerprint,
            selected_limit,
        )
    except BaseException:
        target.unlink(missing_ok=True)
        raise

    return MaterialVertexLimitRepairResult(
        source_path=str(source),
        output_path=str(target),
        source_sha256=source_hash,
        output_sha256=output_hash,
        vertex_limit=selected_limit,
        batch_target=selected_target,
        before=before,
        after=after,
        splits=tuple(splits),
        material_morph_items_duplicated=duplicated_morph_items,
        material_morph_items_remapped=remapped_morph_items,
        soft_body_material_indices_remapped=remapped_soft_bodies,
    )


__all__ = [
    "DEFAULT_MATERIAL_BATCH_TARGET",
    "UINT16_VERTEX_LIMIT",
    "MaterialVertexBatch",
    "MaterialVertexLimitRepairResult",
    "MaterialVertexLimitReport",
    "MaterialVertexPreconditionError",
    "MaterialVertexSplit",
    "MaterialVertexUsage",
    "detect_material_vertex_limit_issues",
    "repair_material_vertex_limits",
]
