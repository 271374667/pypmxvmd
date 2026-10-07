"""Model-level PMX transactions for safe composition of editing operations.

The existing record editors intentionally operate on one source-backed document at
a time.  This module provides the higher-level operation needed by applications:
one isolated model copy can combine a part, add bones, paint weights, and add
morphs before one final validation and canonical write.
"""

from __future__ import annotations

import math
import tempfile
import uuid
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Literal, Mapping, Self, Sequence, cast

from pypmxvmd.common.models.pmx import (
    BoneFlags,
    PmxBone,
    PmxBoneIkLink,
    PmxFrame,
    PmxFrameItem,
    PmxJoint,
    PmxModel,
    PmxMorph,
    PmxMorphItemBone,
    PmxMorphItemFlip,
    PmxMorphItemGroup,
    PmxMorphItemImpulse,
    PmxMorphItemMaterial,
    PmxMorphItemUv,
    PmxMorphItemVertex,
    PmxRigidBody,
    PmxVertex,
)
from pypmxvmd.common.pmx.document import PmxDocument
from pypmxvmd.common.pmx.errors import PmxTransactionError, PmxValidationError
from pypmxvmd.common.pmx.limits import DEFAULT_PMX_LIMITS
from pypmxvmd.common.pmx.types import (
    JointType,
    MorphPanel,
    MorphType,
    RigidBodyPhysMode,
    RigidBodyShape,
    SphMode,
    WeightMode,
)
from pypmxvmd.common.pmx.validator import validate_pmx_model


@dataclass(frozen=True, slots=True)
class TemporaryRef:
    """A transaction-local reference that is resolved at commit time."""

    kind: str
    token: str

    def __post_init__(self) -> None:
        if not self.kind or not self.token:
            raise ValueError("TemporaryRef kind and token cannot be empty")

    def __str__(self) -> str:
        return f"{self.kind}:{self.token}"


@dataclass(frozen=True, slots=True)
class ExistingIndex:
    """Explicit wrapper for an index that already exists in the model."""

    index: int

    def __post_init__(self) -> None:
        if isinstance(self.index, bool) or not isinstance(self.index, int):
            raise TypeError("ExistingIndex.index must be an integer")
        if self.index < 0:
            raise ValueError("ExistingIndex.index cannot be negative")

    def __int__(self) -> int:
        return self.index


# PMX-prefixed spelling keeps the type discoverable beside ``PmxTemporaryRef``.
PmxExistingIndex = ExistingIndex


# The longer spelling is useful to callers that want an explicitly PMX-named type.
PmxTemporaryRef = TemporaryRef


@dataclass(frozen=True, slots=True)
class PmxWeightEdit:
    """One complete vertex weight replacement in a batch transaction.

    The caller supplies every influence, including zero-weight PMX slots. SDEF
    geometry is explicit so a batch cannot silently discard its deformation data.
    """

    vertex_index: int
    weight_mode: WeightMode | int
    weights: Sequence[Sequence[int | float]]
    sdef_c: Sequence[float] | None = None
    sdef_r0: Sequence[float] | None = None
    sdef_r1: Sequence[float] | None = None


@dataclass
class AddedRigidBodyRef:
    """Reference returned by :meth:`PmxEditTransaction.add_rigid_body`."""

    temporary_ref: TemporaryRef
    final_index: int | None
    stable_id: str
    metadata: Mapping[str, object] | None = None
    source: str = "transaction"


@dataclass
class AddedBoneRef:
    """Reference to a bone added as part of a physics component."""

    temporary_ref: TemporaryRef
    final_index: int | None
    stable_id: str
    metadata: Mapping[str, object] | None = None
    source: str = "transaction"


@dataclass
class AddedJointRef:
    """Reference returned by :meth:`PmxEditTransaction.add_spring6dof_joint`."""

    temporary_ref: TemporaryRef
    final_index: int | None
    stable_id: str
    metadata: Mapping[str, object] | None = None
    source: str = "transaction"


@dataclass(frozen=True, slots=True)
class PmxIndexMap:
    """Old-to-new collection indexes produced by a model transaction."""

    vertices: Mapping[int, int]
    materials: Mapping[int, int]
    bones: Mapping[int, int]
    morphs: Mapping[int, int]
    display_frames: Mapping[int, int]
    rigid_bodies: Mapping[int, int]
    joints: Mapping[int, int]
    soft_bodies: Mapping[int, int]
    stable_ids: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # Make mappings immutable-by-convention and prevent accidental mutation of
        # a result after commit.  ``dict`` remains convenient for JSON adapters.
        for name in (
            "vertices",
            "materials",
            "bones",
            "morphs",
            "display_frames",
            "rigid_bodies",
            "joints",
            "soft_bodies",
            "stable_ids",
        ):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise TypeError(f"{name} must be a mapping")

    @property
    def display_frames_map(self) -> Mapping[int, int]:
        """Compatibility alias for consumers using the PMX section name."""
        return self.display_frames

    def index_for(self, stable_id: str) -> int:
        try:
            return self.stable_ids[stable_id]
        except KeyError as exc:
            raise KeyError(f"Unknown transaction stable_id {stable_id!r}") from exc


@dataclass(frozen=True, slots=True)
class PhysicsBodySpec:
    """Declarative body description accepted by ``PhysicsComponentSpec``."""

    body: PmxRigidBody | None = None
    name_jp: str = ""
    name_en: str = ""
    bone: object = -1
    collision_group: int = 0
    collision_mask: int = 0xFFFF
    shape: RigidBodyShape | int = RigidBodyShape.SPHERE
    size: Sequence[float] = (0.05, 0.05, 0.05)
    position: Sequence[float] = (0.0, 0.0, 0.0)
    rotation: Sequence[float] = (0.0, 0.0, 0.0)
    physics_mode: RigidBodyPhysMode | int = RigidBodyPhysMode.PHYSICS
    mass: float = 1.0
    move_damping: float = 0.5
    rotation_damping: float = 0.5
    repulsion: float = 0.0
    friction: float = 0.5
    stable_id: str | None = None
    metadata: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class PhysicsJointSpec:
    """Declarative Spring 6DOF Joint description."""

    joint: PmxJoint | None = None
    name_jp: str = ""
    name_en: str = ""
    rigid_body_a: object = -1
    rigid_body_b: object = -1
    position: Sequence[float] = (0.0, 0.0, 0.0)
    rotation: Sequence[float] = (0.0, 0.0, 0.0)
    position_min: Sequence[float] = (0.0, 0.0, 0.0)
    position_max: Sequence[float] = (0.0, 0.0, 0.0)
    rotation_min: Sequence[float] = (0.0, 0.0, 0.0)
    rotation_max: Sequence[float] = (0.0, 0.0, 0.0)
    position_spring: Sequence[float] = (0.0, 0.0, 0.0)
    rotation_spring: Sequence[float] = (0.0, 0.0, 0.0)
    stable_id: str | None = None
    metadata: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class PhysicsBoneRequest:
    """Optional bone request used by a component before its physics records."""

    bone: PmxBone | None = None
    stable_id: str | None = None
    metadata: Mapping[str, object] | None = None
    fields: Mapping[str, object] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class PhysicsWeightOperation:
    """Declarative vertex-weight operation for a physics component."""

    vertex_ref: object
    weight_mode: WeightMode | int
    weights: Sequence[Sequence[object]]
    sdef_c: Sequence[float] | None = None
    sdef_r0: Sequence[float] | None = None
    sdef_r1: Sequence[float] | None = None


@dataclass(frozen=True, slots=True)
class PhysicsComponentSpec:
    """A complete, auditable physics component recipe."""

    anchor_bodies: Sequence[object] = ()
    dynamic_bodies: Sequence[object] = ()
    joints: Sequence[object] = ()
    bone_requests: Sequence[object] = ()
    weight_operations: Sequence[object] = ()
    collision_policy: Mapping[str, object] | None = None
    validation_policy: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class PhysicsComponentResult:
    """Audited references and metadata returned for a committed component."""

    stable_id: str
    region: str
    side: str
    confidence: str
    source_template: str | None
    anchor_bodies: tuple[AddedRigidBodyRef, ...]
    dynamic_bodies: tuple[AddedRigidBodyRef, ...]
    joints: tuple[AddedJointRef, ...]
    bones: tuple[AddedBoneRef, ...] = ()
    weight_operations: tuple[dict[str, object], ...] = ()
    changes: tuple[dict[str, object], ...] = ()
    metadata: Mapping[str, object] | None = None


@dataclass(frozen=True, slots=True)
class PmxTransactionResult:
    """The verified model and bytes produced by a committed transaction."""

    output_bytes: bytes
    model: PmxModel
    output_path: Path | None = None
    index_map: PmxIndexMap = field(
        default_factory=lambda: PmxIndexMap({}, {}, {}, {}, {}, {}, {}, {})
    )
    components: tuple[PhysicsComponentResult, ...] = ()


def _require_index(value: int, count: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PmxTransactionError(f"{field} must be an integer", field_path=field)
    if not 0 <= value < count:
        raise PmxTransactionError(
            f"{field} {value} is outside 0..{count - 1}", field_path=field
        )
    return value


def _require_weight(value: float, field: str = "weight") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PmxTransactionError(f"{field} must be a number", field_path=field)
    result = float(value)
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise PmxTransactionError(
            f"{field} must be finite and in 0..1", field_path=field
        )
    return result


def _require_number(
    value: object,
    field: str,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PmxTransactionError(f"{field} must be a number", field_path=field)
    result = float(value)
    if not math.isfinite(result):
        raise PmxTransactionError(f"{field} must be finite", field_path=field)
    if minimum is not None and result < minimum:
        raise PmxTransactionError(
            f"{field} must be at least {minimum}", field_path=field
        )
    if maximum is not None and result > maximum:
        raise PmxTransactionError(
            f"{field} must be at most {maximum}", field_path=field
        )
    return result


def _require_int_range(value: object, field: str, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise PmxTransactionError(f"{field} must be an integer", field_path=field)
    if not minimum <= value <= maximum:
        raise PmxTransactionError(
            f"{field} must be in {minimum}..{maximum}", field_path=field
        )
    return value


def _require_vec3(value: object, field: str) -> list[float]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes))
        or len(value) != 3
    ):
        raise PmxTransactionError(f"{field} must be a finite vec3", field_path=field)
    return [
        _require_number(component, f"{field}[{index}]")
        for index, component in enumerate(value)
    ]


def _require_rigid_body_size(
    value: object,
    shape: RigidBodyShape,
    field: str = "rigid_body.size",
) -> list[float]:
    """Validate only the PMX dimensions consumed by the selected body shape."""
    result = _require_vec3(value, field)
    required_axes = {
        RigidBodyShape.SPHERE: (0,),
        RigidBodyShape.BOX: (0, 1, 2),
        RigidBodyShape.CAPSULE: (0, 1),
    }[shape]
    if any(result[axis] <= 0.0 for axis in required_axes):
        raise PmxTransactionError(
            f"{field} must have positive dimensions required by {shape.name}",
            field_path=field,
        )
    return result


def _require_limit_order(
    minimum: Sequence[float], maximum: Sequence[float], field: str
) -> None:
    for axis, (lower, upper) in enumerate(zip(minimum, maximum)):
        if lower > upper:
            raise PmxTransactionError(
                f"{field}[{axis}] minimum must not exceed maximum",
                field_path=f"{field}[{axis}]",
            )


def _require_enum(value: object, enum_type: type[Any], field: str) -> Any:
    if isinstance(value, bool):
        raise PmxTransactionError(
            f"{field} must be a valid enum value", field_path=field
        )
    try:
        return enum_type(value)
    except (TypeError, ValueError) as exc:
        raise PmxTransactionError(
            f"{field} must be a valid {enum_type.__name__} value", field_path=field
        ) from exc


def _spec_values(value: object, spec_type: type[Any], field: str) -> dict[str, object]:
    if isinstance(value, spec_type):
        return {name: getattr(value, name) for name in value.__dataclass_fields__}
    if isinstance(value, Mapping):
        return dict(value)
    raise PmxTransactionError(
        f"{field} must be a {spec_type.__name__} or mapping", field_path=field
    )


def _part_model(value: PmxModel | PmxDocument | str | Path) -> PmxModel:
    if isinstance(value, PmxDocument):
        return deepcopy(value.model)
    if isinstance(value, PmxModel):
        return deepcopy(value)
    if isinstance(value, (str, Path)):
        return PmxDocument.from_file(value).model
    raise TypeError("PMX part must be a PmxModel, PmxDocument, or .pmx path")


def _transaction_mismatch(
    actual: Any, expected: Any, path: str = "model"
) -> str | None:
    """Compare canonical output while allowing list/tuple and int/float aliases."""
    from enum import Enum

    if isinstance(expected, Enum):
        return (
            None
            if type(actual) is type(expected) and actual == expected
            else f"{path}: {actual!r} != {expected!r}"
        )
    if isinstance(expected, bool):
        return None if actual is expected else f"{path}: {actual!r} != {expected!r}"
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        if not isinstance(actual, (int, float)) or isinstance(actual, bool):
            return f"{path}: {actual!r} != {expected!r}"
        if not math.isclose(float(actual), float(expected), rel_tol=0.0, abs_tol=1e-6):
            return f"{path}: {actual!r} != {expected!r}"
        return None
    if isinstance(expected, (str, bytes, type(None))):
        return None if actual == expected else f"{path}: {actual!r} != {expected!r}"
    if isinstance(expected, (list, tuple)):
        if not isinstance(actual, (list, tuple)) or len(actual) != len(expected):
            return f"{path}: sequence type/length differs"
        for index, (actual_item, expected_item) in enumerate(zip(actual, expected)):
            mismatch = _transaction_mismatch(
                actual_item, expected_item, f"{path}[{index}]"
            )
            if mismatch is not None:
                return mismatch
        return None
    if hasattr(expected, "__dict__"):
        if type(actual) is not type(expected):
            return f"{path}: {type(actual).__name__} != {type(expected).__name__}"
        ignored = {"_validated", "parse_report"}
        actual_fields = {k: v for k, v in vars(actual).items() if k not in ignored}
        expected_fields = {k: v for k, v in vars(expected).items() if k not in ignored}
        if actual_fields.keys() != expected_fields.keys():
            return f"{path}: object fields differ"
        for name in expected_fields:
            mismatch = _transaction_mismatch(
                actual_fields[name], expected_fields[name], f"{path}.{name}"
            )
            if mismatch is not None:
                return mismatch
        return None
    return None if actual == expected else f"{path}: {actual!r} != {expected!r}"


def _name_match(targets: Sequence[Any], item: Any) -> int | None:
    """Match a record by a non-empty Japanese or English name."""
    for name_field in ("name_jp", "name_en"):
        name = getattr(item, name_field, "")
        if not name:
            continue
        for index, target in enumerate(targets):
            if getattr(target, name_field, "") == name:
                return index
    return None


def _remap_index(value: int, mapping: Mapping[int, int]) -> int:
    return mapping.get(value, value) if value != -1 else -1


def _remap_bone_record(bone: PmxBone, mapping: Mapping[int, int]) -> None:
    bone.parent_index = _remap_index(bone.parent_index, mapping)
    if bone.bone_flags.tail_usebonelink:
        bone.tail = _remap_index(cast(int, bone.tail), mapping)
    if bone.bone_flags.inherit_rot or bone.bone_flags.inherit_trans:
        bone.inherit_parent_index = _remap_index(
            cast(int, bone.inherit_parent_index), mapping
        )
    if bone.bone_flags.has_external_parent:
        bone.external_parent_index = _remap_index(
            cast(int, bone.external_parent_index), mapping
        )
    if bone.bone_flags.ik:
        bone.ik_target_index = _remap_index(cast(int, bone.ik_target_index), mapping)
        for link in bone.ik_links:
            link.bone_index = _remap_index(link.bone_index, mapping)


def _remap_vertex_record(vertex: PmxVertex, mapping: Mapping[int, int]) -> None:
    vertex.weight = [
        (
            [mapping.get(int(item[0]), int(item[0])), item[1]]
            if isinstance(item, list)
            else (mapping.get(int(item[0]), int(item[0])), item[1])
        )
        for item in vertex.weight
    ]


def _remap_morph_record(
    morph: PmxMorph,
    *,
    vertex_map: Mapping[int, int],
    bone_map: Mapping[int, int],
    material_map: Mapping[int, int],
    morph_map: Mapping[int, int],
    rigid_map: Mapping[int, int],
) -> None:
    for item in morph.items:
        if isinstance(item, (PmxMorphItemVertex, PmxMorphItemUv)):
            item.vertex_index = vertex_map[item.vertex_index]
        elif isinstance(item, PmxMorphItemBone):
            item.bone_index = bone_map[item.bone_index]
        elif isinstance(item, PmxMorphItemMaterial):
            item.material_index = _remap_index(item.material_index, material_map)
        elif isinstance(item, (PmxMorphItemGroup, PmxMorphItemFlip)):
            item.morph_index = morph_map[item.morph_index]
        elif isinstance(item, PmxMorphItemImpulse):
            item.rigidbody_index = rigid_map[item.rigidbody_index]


class PmxEditTransaction:
    """Compose PMX edits in an isolated copy and commit them as one unit.

    ``source`` may be a model, a source-backed document, or a PMX path.  A path
    input is retained so committing to the same path is rejected; callers should
    always choose a separate output path for source assets.
    """

    def __init__(
        self,
        source: PmxModel | PmxDocument | str | Path,
        *,
        output_path: str | Path | None = None,
    ) -> None:
        self._source_path: Path | None = None
        self._document: PmxDocument | None
        if isinstance(source, (str, Path)):
            self._source_path = Path(source).resolve()
            document = PmxDocument.from_file(source)
            self._document = document
            model = document.model
        elif isinstance(source, PmxDocument):
            self._document = source
            self._source_path = source.source_path
            model = source.model
        elif isinstance(source, PmxModel):
            self._document = None
            model = source
        else:
            raise TypeError("source must be a PmxModel, PmxDocument, or .pmx path")

        self.model = deepcopy(model)
        self._baseline_model = deepcopy(model)
        self._baseline_counts = self._collection_counts(model)
        self._index_maps = {
            name: {index: index for index in range(count)}
            for name, count in self._baseline_counts.items()
        }
        self._limits = (
            self._document.limits if self._document is not None else DEFAULT_PMX_LIMITS
        )
        self._temporary_indices: dict[TemporaryRef, int] = {}
        self._stable_refs: dict[str, tuple[str, int]] = {}
        self._stable_temporary_refs: dict[str, TemporaryRef] = {}
        self._added_bones: list[AddedBoneRef] = []
        self._added_rigid_bodies: list[AddedRigidBodyRef] = []
        self._added_joints: list[AddedJointRef] = []
        self._components: list[PhysicsComponentResult] = []
        self._component_stable_ids: set[str] = set()
        self.output_path = Path(output_path) if output_path is not None else None
        self._closed = False
        self._rolled_back = False
        self._result: PmxTransactionResult | None = None
        self._batch_depth = 0
        self._batch_baseline_model: PmxModel | None = None

    @property
    def result(self) -> PmxTransactionResult | None:
        """Verified result after commit, or ``None`` while the transaction is open."""
        return self._result

    @property
    def committed(self) -> bool:
        return self._result is not None

    @property
    def rolled_back(self) -> bool:
        return self._rolled_back

    def __enter__(self) -> "PmxEditTransaction":
        if self._closed:
            raise PmxTransactionError("PMX transaction is already closed")
        return self

    def __exit__(
        self, exc_type: object, exc: object, traceback: object
    ) -> Literal[False]:
        if exc_type is not None:
            self.rollback()
            return False
        if self._rolled_back or self._result is not None:
            return False
        try:
            self.commit()
        except BaseException:
            self.rollback()
            raise
        return False

    def _ensure_open(self) -> None:
        if self._closed:
            raise PmxTransactionError("PMX transaction is closed")

    @contextmanager
    def atomic_batch(self) -> Iterable[PmxEditTransaction]:
        """Apply several edits with one model validation and rollback point."""
        self._ensure_open()
        outermost = self._batch_depth == 0
        if outermost:
            self._batch_baseline_model = deepcopy(self.model)
        self._batch_depth += 1
        try:
            yield self
        except BaseException:
            self._batch_depth -= 1
            if outermost:
                baseline = self._batch_baseline_model
                self._batch_baseline_model = None
                if baseline is not None:
                    self.model = baseline
            raise
        else:
            self._batch_depth -= 1
            if outermost:
                baseline = self._batch_baseline_model
                self._batch_baseline_model = None
                try:
                    self._validate_current_model()
                except BaseException:
                    if baseline is not None:
                        self.model = baseline
                    raise

    def rollback(self) -> None:
        """Close the transaction without writing any output."""
        if self._closed:
            return
        self.model = deepcopy(self._baseline_model)
        self._rolled_back = True
        self._closed = True

    @staticmethod
    def _collection_counts(model: PmxModel) -> dict[str, int]:
        return {
            "vertices": len(model.vertices),
            "materials": len(model.materials),
            "bones": len(model.bones),
            "morphs": len(model.morphs),
            "display_frames": len(model.frames),
            "rigid_bodies": len(model.rigidbodies),
            "joints": len(model.joints),
            "soft_bodies": len(model.softbodies),
        }

    def _index_map(self) -> PmxIndexMap:
        return PmxIndexMap(
            vertices=dict(self._index_maps["vertices"]),
            materials=dict(self._index_maps["materials"]),
            bones=dict(self._index_maps["bones"]),
            morphs=dict(self._index_maps["morphs"]),
            display_frames=dict(self._index_maps["display_frames"]),
            rigid_bodies=dict(self._index_maps["rigid_bodies"]),
            joints=dict(self._index_maps["joints"]),
            soft_bodies=dict(self._index_maps["soft_bodies"]),
            stable_ids={key: index for key, (_, index) in self._stable_refs.items()},
        )

    def _compose_index_map(self, name: str, current_to_new: Mapping[int, int]) -> None:
        self._index_maps[name] = {
            original: current_to_new[current]
            for original, current in self._index_maps[name].items()
            if current in current_to_new
        }

    def commit(self) -> PmxTransactionResult:
        """Validate, strict-reparse, and atomically write the transaction result."""
        self._ensure_open()
        if self._source_path is not None and self.output_path is not None:
            if self.output_path.resolve() == self._source_path:
                raise PmxTransactionError(
                    "A PMX transaction cannot overwrite its source asset"
                )

        try:
            output_bytes, reparsed = self._encode_and_reparse()
            if self.output_path is not None:
                from pypmxvmd.common.pmx.writer import PmxWriter

                PmxWriter._atomic_write(self.output_path, output_bytes)
        except PmxValidationError as exc:
            raise PmxTransactionError(str(exc)) from exc
        except PmxTransactionError:
            raise
        except BaseException as exc:
            raise PmxTransactionError(f"PMX transaction commit failed: {exc}") from exc

        self.model = reparsed
        for bone_reference in self._added_bones:
            bone_reference.final_index = self._temporary_indices[
                bone_reference.temporary_ref
            ]
        for body_reference in self._added_rigid_bodies:
            body_reference.final_index = self._temporary_indices[
                body_reference.temporary_ref
            ]
        for joint_reference in self._added_joints:
            joint_reference.final_index = self._temporary_indices[
                joint_reference.temporary_ref
            ]
        for component in self._components:
            for change in component.changes:
                stable_id = change.get("stable_id")
                if isinstance(stable_id, str) and stable_id in self._stable_refs:
                    change["final_index"] = self._stable_refs[stable_id][1]
        self._result = PmxTransactionResult(
            output_bytes,
            reparsed,
            self.output_path,
            self._index_map(),
            tuple(self._components),
        )
        self._closed = True
        return self._result

    def _encode_and_reparse(self) -> tuple[bytes, PmxModel]:
        candidate = deepcopy(self.model)
        candidate.parse_report = None
        validate_pmx_model(candidate, limits=self._limits)
        from pypmxvmd.common.pmx.writer import PmxWriter

        writer = PmxWriter(limits=self._limits)
        layout = writer.layout_for(candidate)
        candidate.header.vertex_index_size = layout.vertex
        candidate.header.texture_index_size = layout.texture
        candidate.header.material_index_size = layout.material
        candidate.header.bone_index_size = layout.bone
        candidate.header.morph_index_size = layout.morph
        candidate.header.rigid_body_index_size = layout.rigid_body
        candidate.header.raw_global_flags = layout.as_global_flags(
            int(candidate.header.encoding), candidate.header.additional_uv_count
        )
        output_bytes = writer.encode(candidate)

        if self._document is not None:
            reparsed = self._document.strict_reparse(output_bytes)
        else:
            from pypmxvmd.common.parsers.pmx_parser import PmxParser

            temporary_path: Path | None = None
            try:
                with tempfile.NamedTemporaryFile(suffix=".pmx", delete=False) as stream:
                    stream.write(output_bytes)
                    temporary_path = Path(stream.name)
                reparsed = PmxParser(limits=self._limits).parse_file(temporary_path)
            finally:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)

        # Use the reparsed model as the expected side so source models that use
        # integer literals for float fields still compare equal to float32 output.
        mismatch = _transaction_mismatch(candidate, reparsed)
        if mismatch is not None:
            raise PmxTransactionError(
                f"PMX transaction strict reparse changed semantics: {mismatch}"
            )
        return output_bytes, reparsed

    def _register_stable_id(
        self, stable_id: str | None, kind: str, index: int
    ) -> tuple[str, TemporaryRef]:
        if stable_id is None:
            stable_id = f"{kind}:{uuid.uuid4().hex}"
        if not isinstance(stable_id, str) or not stable_id.strip():
            raise PmxTransactionError("stable_id must be a non-empty string")
        if stable_id in self._stable_refs or stable_id in self._component_stable_ids:
            raise PmxTransactionError(
                f"Duplicate transaction stable_id {stable_id!r}",
                field_path="stable_id",
            )
        reference = TemporaryRef(kind, uuid.uuid4().hex)
        self._stable_refs[stable_id] = (kind, index)
        self._stable_temporary_refs[stable_id] = reference
        self._temporary_indices[reference] = index
        return stable_id, reference

    def _resolve_reference(
        self,
        value: object,
        *,
        kind: str,
        count: int,
        field: str,
        allow_sentinel: bool = True,
    ) -> int:
        if isinstance(value, ExistingIndex):
            value = value.index
        if isinstance(value, (AddedBoneRef, AddedRigidBodyRef, AddedJointRef)):
            value = value.temporary_ref
        if isinstance(value, TemporaryRef):
            if value.kind != kind:
                raise PmxTransactionError(
                    f"{field} expected a {kind} reference, got {value.kind}",
                    field_path=field,
                )
            try:
                result = self._temporary_indices[value]
            except KeyError as exc:
                raise PmxTransactionError(
                    f"{field} contains an unresolved temporary reference",
                    field_path=field,
                ) from exc
        elif isinstance(value, str):
            try:
                actual_kind, result = self._stable_refs[value]
            except KeyError as exc:
                raise PmxTransactionError(
                    f"{field} contains an unknown stable_id {value!r}",
                    field_path=field,
                ) from exc
            if actual_kind != kind:
                raise PmxTransactionError(
                    f"{field} expected a {kind} stable_id, got {actual_kind}",
                    field_path=field,
                )
        else:
            if isinstance(value, bool) or not isinstance(value, int):
                raise PmxTransactionError(
                    f"{field} must be an index or transaction reference",
                    field_path=field,
                )
            result = value
        if allow_sentinel and result == -1:
            return result
        if not 0 <= result < count:
            raise PmxTransactionError(
                f"{field} {result} is outside 0..{count - 1}", field_path=field
            )
        return result

    def add_rigid_body(
        self,
        body: PmxRigidBody | None = None,
        *,
        name_jp: str = "",
        name_en: str = "",
        bone: object = -1,
        collision_group: int = 0,
        collision_mask: int = 0xFFFF,
        shape: RigidBodyShape | int = RigidBodyShape.SPHERE,
        size: Sequence[float] = (0.05, 0.05, 0.05),
        position: Sequence[float] = (0.0, 0.0, 0.0),
        rotation: Sequence[float] = (0.0, 0.0, 0.0),
        physics_mode: RigidBodyPhysMode | int = RigidBodyPhysMode.PHYSICS,
        mass: float = 1.0,
        move_damping: float = 0.5,
        rotation_damping: float = 0.5,
        repulsion: float = 0.0,
        friction: float = 0.5,
        stable_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AddedRigidBodyRef:
        """Append one validated PMX Rigid Body and return a stable reference."""
        self._ensure_open()
        self._require_physics_extension_contract()
        if body is not None:
            if not isinstance(body, PmxRigidBody):
                raise PmxTransactionError("body must be a PmxRigidBody")
            defaults_used = (
                not name_jp
                and not name_en
                and bone == -1
                and collision_group == 0
                and collision_mask == 0xFFFF
                and shape == RigidBodyShape.SPHERE
                and tuple(size) == (0.05, 0.05, 0.05)
                and tuple(position) == (0.0, 0.0, 0.0)
                and tuple(rotation) == (0.0, 0.0, 0.0)
                and physics_mode == RigidBodyPhysMode.PHYSICS
                and mass == 1.0
                and move_damping == 0.5
                and rotation_damping == 0.5
                and repulsion == 0.0
                and friction == 0.5
            )
            if not defaults_used:
                raise PmxTransactionError(
                    "Pass either a PmxRigidBody or rigid-body keyword fields"
                )
            candidate = deepcopy(body)
            candidate.bone_index = self._resolve_reference(
                candidate.bone_index,
                kind="bone",
                count=len(self.model.bones),
                field="rigid_body.bone_index",
            )
        else:
            resolved_bone = self._resolve_reference(
                bone,
                kind="bone",
                count=len(self.model.bones),
                field="rigid_body.bone_index",
            )
            selected_shape = _require_enum(shape, RigidBodyShape, "rigid_body.shape")
            selected_mode = _require_enum(
                physics_mode, RigidBodyPhysMode, "rigid_body.physics_mode"
            )
            selected_size = _require_rigid_body_size(size, selected_shape)
            candidate = PmxRigidBody(
                name_jp=name_jp,
                name_en=name_en,
                bone_index=resolved_bone,
                collision_group=_require_int_range(
                    collision_group, "rigid_body.collision_group", 0, 15
                ),
                collision_mask=_require_int_range(
                    collision_mask, "rigid_body.collision_mask", 0, 0xFFFF
                ),
                shape=selected_shape,
                size=selected_size,
                position=_require_vec3(position, "rigid_body.position"),
                rotation=_require_vec3(rotation, "rigid_body.rotation"),
                physics_mode=selected_mode,
                mass=_require_number(mass, "rigid_body.mass", minimum=0.0),
                move_damping=_require_number(move_damping, "rigid_body.move_damping"),
                rotation_damping=_require_number(
                    rotation_damping, "rigid_body.rotation_damping"
                ),
                repulsion=_require_number(repulsion, "rigid_body.repulsion"),
                friction=_require_number(friction, "rigid_body.friction"),
            )
        _require_rigid_body_size(candidate.size, candidate.shape)
        try:
            candidate.validate()
            validate_pmx_model(
                self._model_with_appended("rigidbodies", candidate), limits=self._limits
            )
        except PmxValidationError as exc:
            raise PmxTransactionError(str(exc)) from exc

        index = len(self.model.rigidbodies)
        selected_id, temporary_ref = self._register_stable_id(
            stable_id, "rigid_body", index
        )
        self.model.rigidbodies.append(candidate)
        reference = AddedRigidBodyRef(
            temporary_ref, None, selected_id, deepcopy(metadata)
        )
        self._added_rigid_bodies.append(reference)
        return reference

    append_rigid_body = add_rigid_body

    def _model_with_appended(self, collection: str, value: object) -> PmxModel:
        candidate = deepcopy(self.model)
        getattr(candidate, collection).append(deepcopy(value))
        candidate.parse_report = None
        return candidate

    def _validate_current_model(self) -> None:
        candidate = deepcopy(self.model)
        candidate.parse_report = None
        try:
            validate_pmx_model(candidate, limits=self._limits)
        except PmxValidationError as exc:
            raise PmxTransactionError(str(exc), field_path=exc.field) from exc

    def _require_physics_extension_contract(self) -> None:
        if not math.isclose(float(self.model.header.version), 2.0, abs_tol=1e-6):
            raise PmxTransactionError(
                "Physics component transactions currently require PMX 2.0; "
                "PMX 2.1 must be handled explicitly by a future contract",
                field_path="header.version",
            )
        if self.model.softbodies:
            raise PmxTransactionError(
                "Physics component transactions do not support Soft Body records",
                field_path="soft_bodies",
            )
        if any(
            joint.joint_type is not JointType.SPRING6DOF for joint in self.model.joints
        ):
            raise PmxTransactionError(
                "Physics component transactions require Spring 6DOF Joints",
                field_path="joints",
            )

    def add_spring6dof_joint(
        self,
        joint: PmxJoint | None = None,
        *,
        name_jp: str = "",
        name_en: str = "",
        rigid_body_a: object = -1,
        rigid_body_b: object = -1,
        position: Sequence[float] = (0.0, 0.0, 0.0),
        rotation: Sequence[float] = (0.0, 0.0, 0.0),
        position_min: Sequence[float] = (0.0, 0.0, 0.0),
        position_max: Sequence[float] = (0.0, 0.0, 0.0),
        rotation_min: Sequence[float] = (0.0, 0.0, 0.0),
        rotation_max: Sequence[float] = (0.0, 0.0, 0.0),
        position_spring: Sequence[float] = (0.0, 0.0, 0.0),
        rotation_spring: Sequence[float] = (0.0, 0.0, 0.0),
        stable_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
    ) -> AddedJointRef:
        """Append one PMX 2.0-compatible Spring 6DOF Joint."""
        self._ensure_open()
        self._require_physics_extension_contract()
        if joint is not None:
            if not isinstance(joint, PmxJoint):
                raise PmxTransactionError("joint must be a PmxJoint")
            defaults_used = (
                not name_jp
                and not name_en
                and rigid_body_a == -1
                and rigid_body_b == -1
                and all(
                    tuple(value) == (0.0, 0.0, 0.0)
                    for value in (
                        position,
                        rotation,
                        position_min,
                        position_max,
                        rotation_min,
                        rotation_max,
                        position_spring,
                        rotation_spring,
                    )
                )
            )
            if not defaults_used:
                raise PmxTransactionError(
                    "Pass either a PmxJoint or joint keyword fields"
                )
            candidate = deepcopy(joint)
            if candidate.joint_type is not JointType.SPRING6DOF:
                raise PmxTransactionError(
                    "add_spring6dof_joint only accepts JointType.SPRING6DOF"
                )
            candidate.rigidbody1_index = self._resolve_reference(
                candidate.rigidbody1_index,
                kind="rigid_body",
                count=len(self.model.rigidbodies),
                field="joint.rigidbody1_index",
            )
            candidate.rigidbody2_index = self._resolve_reference(
                candidate.rigidbody2_index,
                kind="rigid_body",
                count=len(self.model.rigidbodies),
                field="joint.rigidbody2_index",
            )
        else:
            selected_position_min = _require_vec3(position_min, "joint.position_min")
            selected_position_max = _require_vec3(position_max, "joint.position_max")
            selected_rotation_min = _require_vec3(rotation_min, "joint.rotation_min")
            selected_rotation_max = _require_vec3(rotation_max, "joint.rotation_max")
            _require_limit_order(
                selected_position_min, selected_position_max, "joint.position_limits"
            )
            _require_limit_order(
                selected_rotation_min, selected_rotation_max, "joint.rotation_limits"
            )
            candidate = PmxJoint(
                name_jp=name_jp,
                name_en=name_en,
                joint_type=JointType.SPRING6DOF,
                rigidbody1_index=self._resolve_reference(
                    rigid_body_a,
                    kind="rigid_body",
                    count=len(self.model.rigidbodies),
                    field="joint.rigidbody1_index",
                ),
                rigidbody2_index=self._resolve_reference(
                    rigid_body_b,
                    kind="rigid_body",
                    count=len(self.model.rigidbodies),
                    field="joint.rigidbody2_index",
                ),
                position=_require_vec3(position, "joint.position"),
                rotation=_require_vec3(rotation, "joint.rotation"),
                position_min=selected_position_min,
                position_max=selected_position_max,
                rotation_min=selected_rotation_min,
                rotation_max=selected_rotation_max,
                position_spring=_require_vec3(position_spring, "joint.position_spring"),
                rotation_spring=_require_vec3(rotation_spring, "joint.rotation_spring"),
            )
        _require_limit_order(
            candidate.position_min, candidate.position_max, "joint.position_limits"
        )
        _require_limit_order(
            candidate.rotation_min, candidate.rotation_max, "joint.rotation_limits"
        )
        try:
            validate_pmx_model(
                self._model_with_appended("joints", candidate), limits=self._limits
            )
        except PmxValidationError as exc:
            raise PmxTransactionError(str(exc)) from exc

        index = len(self.model.joints)
        selected_id, temporary_ref = self._register_stable_id(stable_id, "joint", index)
        self.model.joints.append(candidate)
        reference = AddedJointRef(temporary_ref, None, selected_id, deepcopy(metadata))
        self._added_joints.append(reference)
        return reference

    append_spring6dof_joint = add_spring6dof_joint

    def update_rigid_body(self, ref: object, **updates: object) -> "PmxEditTransaction":
        """Update an existing or newly-added Rigid Body with shared validation."""
        self._ensure_open()
        self._require_physics_extension_contract()
        allowed = {
            "bone",
            "collision_group",
            "collision_mask",
            "shape",
            "size",
            "position",
            "rotation",
            "physics_mode",
            "mass",
            "move_damping",
            "rotation_damping",
            "repulsion",
            "friction",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise PmxTransactionError(
                f"Unknown Rigid Body fields: {', '.join(sorted(unknown))}"
            )
        index = self._resolve_reference(
            ref,
            kind="rigid_body",
            count=len(self.model.rigidbodies),
            field="rigid_body",
            allow_sentinel=False,
        )
        baseline = None if self._batch_depth else deepcopy(self.model)
        try:
            body = self.model.rigidbodies[index]
            if "bone" in updates:
                body.bone_index = self._resolve_reference(
                    updates["bone"],
                    kind="bone",
                    count=len(self.model.bones),
                    field="rigid_body.bone_index",
                )
            if "collision_group" in updates:
                body.collision_group = _require_int_range(
                    updates["collision_group"], "rigid_body.collision_group", 0, 15
                )
            if "collision_mask" in updates:
                body.collision_mask = _require_int_range(
                    updates["collision_mask"], "rigid_body.collision_mask", 0, 0xFFFF
                )
            if "shape" in updates:
                body.shape = _require_enum(
                    updates["shape"], RigidBodyShape, "rigid_body.shape"
                )
            for field_name in ("size", "position", "rotation"):
                if field_name in updates:
                    setattr(
                        body,
                        field_name,
                        _require_vec3(updates[field_name], f"rigid_body.{field_name}"),
                    )
            if "physics_mode" in updates:
                body.physics_mode = _require_enum(
                    updates["physics_mode"],
                    RigidBodyPhysMode,
                    "rigid_body.physics_mode",
                )
            for field_name in (
                "mass",
                "move_damping",
                "rotation_damping",
                "repulsion",
                "friction",
            ):
                if field_name in updates:
                    setattr(
                        body,
                        field_name,
                        _require_number(
                            updates[field_name],
                            f"rigid_body.{field_name}",
                            minimum=0.0 if field_name == "mass" else None,
                        ),
                    )
            _require_rigid_body_size(body.size, body.shape)
            if not self._batch_depth:
                self._validate_current_model()
        except BaseException:
            if baseline is not None:
                self.model = baseline
            raise
        return self

    def update_joint(
        self, ref: object, *, allow_free_axes: bool = False, **updates: object
    ) -> "PmxEditTransaction":
        """Update one Spring 6DOF Joint using shared reference/limit checks.

        Args:
            ref: Existing or transaction-created Joint reference.
            allow_free_axes: Explicitly accept finite lower > upper bounds as
                Bullet free axes. Defaults to the existing ordered-limit guard.
            **updates: Explicit supported Joint fields.

        Returns:
            This transaction, with normal atomic rollback and strict reparse.

        Raises:
            PmxTransactionError: Invalid option, reference or field value.

        Note:
            The option preserves the supplied bounds; it does not swap, clamp
            or lock them. It does not change IK or Joint creation validation.
        """
        self._ensure_open()
        self._require_physics_extension_contract()
        if type(allow_free_axes) is not bool:
            raise PmxTransactionError(
                "joint.allow_free_axes must be bool", field_path="joint.allow_free_axes"
            )
        allowed = {
            "rigid_body_a",
            "rigid_body_b",
            "position",
            "rotation",
            "position_min",
            "position_max",
            "rotation_min",
            "rotation_max",
            "position_spring",
            "rotation_spring",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise PmxTransactionError(
                f"Unknown Joint fields: {', '.join(sorted(unknown))}"
            )
        index = self._resolve_reference(
            ref,
            kind="joint",
            count=len(self.model.joints),
            field="joint",
            allow_sentinel=False,
        )
        baseline = None if self._batch_depth else deepcopy(self.model)
        try:
            joint = self.model.joints[index]
            if "rigid_body_a" in updates:
                joint.rigidbody1_index = self._resolve_reference(
                    updates["rigid_body_a"],
                    kind="rigid_body",
                    count=len(self.model.rigidbodies),
                    field="joint.rigidbody1_index",
                )
            if "rigid_body_b" in updates:
                joint.rigidbody2_index = self._resolve_reference(
                    updates["rigid_body_b"],
                    kind="rigid_body",
                    count=len(self.model.rigidbodies),
                    field="joint.rigidbody2_index",
                )
            for field_name in (
                "position",
                "rotation",
                "position_min",
                "position_max",
                "rotation_min",
                "rotation_max",
                "position_spring",
                "rotation_spring",
            ):
                if field_name in updates:
                    setattr(
                        joint,
                        field_name,
                        _require_vec3(updates[field_name], f"joint.{field_name}"),
                    )
            if allow_free_axes:
                for field_name in (
                    "position_min",
                    "position_max",
                    "rotation_min",
                    "rotation_max",
                ):
                    _require_vec3(getattr(joint, field_name), f"joint.{field_name}")
            else:
                _require_limit_order(
                    joint.position_min, joint.position_max, "joint.position_limits"
                )
                _require_limit_order(
                    joint.rotation_min, joint.rotation_max, "joint.rotation_limits"
                )
            if not self._batch_depth:
                self._validate_current_model()
        except BaseException:
            if baseline is not None:
                self.model = baseline
            raise
        return self

    def update_bone(self, ref: object, **updates: object) -> "PmxEditTransaction":
        """Update explicit fields of an existing Bone atomically.

        Args:
            ref: Existing Bone index or transaction reference.
            **updates: Supported fields include parent/inherit values, flags,
                IK target/loop/angle, and a complete IK link sequence.

        Returns:
            This open transaction.

        Raises:
            PmxTransactionError: An unknown field, invalid reference, invalid
                conditional layout, or dependency cycle is supplied.

        Note:
            IK intent must be supplied by the caller. This method validates and
            serializes explicit fields but never infers a repair from topology.
        """
        self._ensure_open()
        allowed = {
            "position",
            "parent_index",
            "flags",
            "inherit_parent_index",
            "inherit_ratio",
            "ik_target_index",
            "ik_loop_count",
            "ik_angle_limit",
            "ik_links",
        }
        unknown = set(updates) - allowed
        if unknown:
            raise PmxTransactionError(
                f"Unknown Bone fields: {', '.join(sorted(unknown))}"
            )
        index = self._resolve_reference(
            ref,
            kind="bone",
            count=len(self.model.bones),
            field="bone",
            allow_sentinel=False,
        )
        baseline = None if self._batch_depth else deepcopy(self.model)
        try:
            bone = self.model.bones[index]
            if "position" in updates:
                bone.position = _require_vec3(updates["position"], "bone.position")
            if "parent_index" in updates:
                bone.parent_index = self._resolve_reference(
                    updates["parent_index"],
                    kind="bone",
                    count=len(self.model.bones),
                    field="bone.parent_index",
                )
            if "flags" in updates:
                value = updates["flags"]
                bone.bone_flags = (
                    value
                    if isinstance(value, BoneFlags)
                    else BoneFlags(
                        value=_require_int_range(value, "bone.flags", 0, 0xFFFF)
                    )
                )
            if "inherit_parent_index" in updates:
                inherit_parent_index = updates["inherit_parent_index"]
                if inherit_parent_index is None:
                    bone.inherit_parent_index = None
                else:
                    bone.inherit_parent_index = self._resolve_reference(
                        inherit_parent_index,
                        kind="bone",
                        count=len(self.model.bones),
                        field="bone.inherit_parent_index",
                    )
            if "inherit_ratio" in updates:
                inherit_ratio = updates["inherit_ratio"]
                bone.inherit_ratio = (
                    None
                    if inherit_ratio is None
                    else _require_number(inherit_ratio, "bone.inherit_ratio")
                )
            if "ik_target_index" in updates:
                bone.ik_target_index = self._resolve_reference(
                    updates["ik_target_index"],
                    kind="bone",
                    count=len(self.model.bones),
                    field="bone.ik_target_index",
                    allow_sentinel=False,
                )
            if "ik_loop_count" in updates:
                bone.ik_loop_count = _require_int_range(
                    updates["ik_loop_count"], "bone.ik_loop_count", 0, 2**31 - 1
                )
            if "ik_angle_limit" in updates:
                bone.ik_angle_limit = _require_number(
                    updates["ik_angle_limit"], "bone.ik_angle_limit"
                )
            if "ik_links" in updates:
                if not isinstance(updates["ik_links"], Sequence):
                    raise PmxTransactionError("bone.ik_links must be a sequence")
                links: list[PmxBoneIkLink] = []
                for link in updates["ik_links"]:
                    if not isinstance(link, PmxBoneIkLink):
                        raise PmxTransactionError(
                            "bone.ik_links must contain PmxBoneIkLink"
                        )
                    copied = deepcopy(link)
                    copied.bone_index = self._resolve_reference(
                        copied.bone_index,
                        kind="bone",
                        count=len(self.model.bones),
                        field="bone.ik_links.bone_index",
                    )
                    links.append(copied)
                bone.ik_links = links
            if not self._batch_depth:
                self._validate_current_model()
        except BaseException:
            if baseline is not None:
                self.model = baseline
            raise
        return self

    def clear_self_inherit_batch(
        self, bone_indices: Iterable[int]
    ) -> "PmxEditTransaction":
        """Clear self-referencing rotation/translation inheritance atomically.

        Some legacy PMX files contain an invalid bone whose append parent points
        to itself.  This repair is explicit and limited to the requested bones;
        all changes are validated once after the complete batch is applied so a
        partially repaired model cannot be observed by another transaction step.
        """
        self._ensure_open()
        ordered = sorted(set(
            _require_index(index, len(self.model.bones), "bone_index")
            for index in bone_indices
        ))
        baseline = None if self._batch_depth else deepcopy(self.model)
        try:
            for index in ordered:
                bone = self.model.bones[index]
                flags = deepcopy(bone.bone_flags)
                flags.inherit_rot = False
                flags.inherit_trans = False
                bone.bone_flags = flags
                bone.inherit_parent_index = None
                bone.inherit_ratio = None
            if not self._batch_depth:
                self._validate_current_model()
        except BaseException:
            if baseline is not None:
                self.model = baseline
            raise
        return self

    def set_vertex_weight(
        self,
        vertex_ref: object,
        weight_mode: WeightMode | int,
        weights: Sequence[Sequence[object]],
        *,
        sdef_c: Sequence[float] | None = None,
        sdef_r0: Sequence[float] | None = None,
        sdef_r1: Sequence[float] | None = None,
    ) -> "PmxEditTransaction":
        vertex_index = self._resolve_reference(
            vertex_ref,
            kind="vertex",
            count=len(self.model.vertices),
            field="vertex_ref",
            allow_sentinel=False,
        )
        resolved: list[list[int | float]] = [
            [
                self._resolve_reference(
                    pair[0],
                    kind="bone",
                    count=len(self.model.bones),
                    field="vertex.weight.bone_index",
                    allow_sentinel=True,
                ),
                _require_number(pair[1], "vertex.weight.value"),
            ]
            for pair in weights
        ]
        baseline = deepcopy(self.model)
        try:
            result = self.set_weight(
                vertex_index,
                weight_mode,
                resolved,
                sdef_c=sdef_c,
                sdef_r0=sdef_r0,
                sdef_r1=sdef_r1,
            )
            self._validate_current_model()
            return result
        except BaseException:
            self.model = baseline
            raise

    def update_material_texture(
        self, ref: int, **updates: object
    ) -> "PmxEditTransaction":
        """Update Material texture references and sphere mode in this transaction."""
        self._ensure_open()
        index = _require_index(ref, len(self.model.materials), "material_index")
        allowed = {"texture_index", "sphere_texture_index", "sphere_mode"}
        unknown = set(updates) - allowed
        if unknown:
            raise PmxTransactionError(
                f"Unknown Material texture fields: {', '.join(sorted(unknown))}"
            )
        baseline = deepcopy(self.model)
        try:
            material = self.model.materials[index]
            if "texture_index" in updates:
                resolved = self._resolve_reference(
                    updates["texture_index"],
                    kind="texture",
                    count=len(self.model.textures),
                    field="material.texture_index",
                )
                material.texture_index = resolved
                material.texture_path = (
                    "" if resolved == -1 else self.model.textures[resolved]
                )
            if "sphere_texture_index" in updates:
                resolved = self._resolve_reference(
                    updates["sphere_texture_index"],
                    kind="texture",
                    count=len(self.model.textures),
                    field="material.sphere_texture_index",
                )
                material.sphere_texture_index = resolved
                material.sphere_path = (
                    "" if resolved == -1 else self.model.textures[resolved]
                )
            if "sphere_mode" in updates:
                material.sphere_mode = _require_enum(
                    updates["sphere_mode"], SphMode, "material.sphere_mode"
                )
            self._validate_current_model()
            return self
        except BaseException:
            self.model = baseline
            raise

    def add_texture(self, path: str) -> int:
        """Append one explicit PMX texture-table path.

        Args:
            path: Non-empty texture path stored in the PMX texture table.

        Returns:
            The appended texture index.

        Raises:
            PmxTransactionError: The path is not a non-empty string or the
                resulting model is invalid.

        Note:
            This operation changes only the PMX texture table. It does not
            copy a resource file, normalize the path, or update Materials.
        """
        self._ensure_open()
        if not isinstance(path, str) or not path:
            raise PmxTransactionError("texture path must be a non-empty string")
        baseline = deepcopy(self.model)
        try:
            index = len(self.model.textures)
            self.model.textures.append(path)
            self._validate_current_model()
            return index
        except BaseException:
            self.model = baseline
            raise

    append_texture = add_texture

    def add_physics_component(
        self,
        component: PhysicsComponentSpec,
        *,
        stable_id: str,
        region: str,
        side: str,
        confidence: str,
        source_template: str | None = None,
    ) -> PhysicsComponentResult:
        """Append a complete physics component as one rollback-safe operation."""
        self._ensure_open()
        self._require_physics_extension_contract()
        if not all(
            isinstance(value, str) and value
            for value in (stable_id, region, side, confidence)
        ):
            raise PmxTransactionError(
                "stable_id, region, side, and confidence must be non-empty strings"
            )
        baseline = deepcopy(self.model)
        stable_baseline = dict(self._stable_refs)
        stable_temporary_baseline = dict(self._stable_temporary_refs)
        component_ids_baseline = set(self._component_stable_ids)
        temporary_baseline = dict(self._temporary_indices)
        added_bones_baseline = len(self._added_bones)
        added_bodies_baseline = len(self._added_rigid_bodies)
        added_joints_baseline = len(self._added_joints)
        components_baseline = len(self._components)
        try:
            if not isinstance(component, PhysicsComponentSpec):
                if isinstance(component, Mapping):
                    component = PhysicsComponentSpec(**dict(component))
                else:
                    raise PmxTransactionError(
                        "component must be a PhysicsComponentSpec or mapping"
                    )
            if (
                stable_id in self._stable_refs
                or stable_id in self._component_stable_ids
            ):
                raise PmxTransactionError(
                    f"Duplicate transaction stable_id {stable_id!r}"
                )
            self._component_stable_ids.add(stable_id)
            bone_references: list[AddedBoneRef] = []
            for request_index, request in enumerate(component.bone_requests):
                fields: dict[str, object] = {}
                request_stable: str | None = None
                request_metadata: Mapping[str, object] | None = None
                if isinstance(request, PmxBone):
                    bone = deepcopy(request)
                elif isinstance(request, PhysicsBoneRequest):
                    bone = deepcopy(request.bone) if request.bone is not None else None
                    fields = dict(request.fields)
                    request_stable = request.stable_id
                    request_metadata = request.metadata
                elif isinstance(request, Mapping):
                    values = dict(request)
                    request_stable = values.pop("stable_id", None)
                    request_metadata = values.pop("metadata", None)
                    nested = values.pop("bone", None)
                    bone = deepcopy(nested) if isinstance(nested, PmxBone) else None
                    fields = values
                else:
                    raise PmxTransactionError(
                        f"bone_requests[{request_index}] is not a bone request"
                    )
                if bone is None:
                    values = dict(fields)
                    values.setdefault("name_jp", "")
                    values.setdefault("name_en", "")
                    bone = PmxBone(**values)
                selected_bone_id = request_stable or f"{stable_id}:bone:{request_index}"
                self.add_bone(
                    bone,
                    stable_id=selected_bone_id,
                    metadata=request_metadata,
                )
                bone_reference = AddedBoneRef(
                    self._stable_temporary_refs[selected_bone_id],
                    None,
                    selected_bone_id,
                    deepcopy(request_metadata),
                )
                self._added_bones.append(bone_reference)
                bone_references.append(bone_reference)

            anchors: list[AddedRigidBodyRef] = []
            dynamics: list[AddedRigidBodyRef] = []
            all_bodies = (anchors, dynamics)
            for descriptors, output in zip(
                (component.anchor_bodies, component.dynamic_bodies), all_bodies
            ):
                for descriptor_index, descriptor in enumerate(descriptors):
                    if isinstance(descriptor, PmxRigidBody):
                        output.append(self.add_rigid_body(descriptor))
                        continue
                    values = (
                        dict(descriptor)
                        if isinstance(descriptor, Mapping)
                        else {
                            name: getattr(descriptor, name)
                            for name in descriptor.__dataclass_fields__  # type: ignore[attr-defined]
                        }
                    )
                    nested_body = values.pop("body", None)
                    output.append(
                        self.add_rigid_body(
                            nested_body,
                            **{
                                key: value
                                for key, value in values.items()
                                if key
                                in {
                                    "name_jp",
                                    "name_en",
                                    "bone",
                                    "collision_group",
                                    "collision_mask",
                                    "shape",
                                    "size",
                                    "position",
                                    "rotation",
                                    "physics_mode",
                                    "mass",
                                    "move_damping",
                                    "rotation_damping",
                                    "repulsion",
                                    "friction",
                                    "stable_id",
                                    "metadata",
                                }
                            },
                        )
                    )
            joints: list[AddedJointRef] = []
            for joint_index, descriptor in enumerate(component.joints):
                if isinstance(descriptor, PmxJoint):
                    joints.append(self.add_spring6dof_joint(descriptor))
                    continue
                values = (
                    dict(descriptor)
                    if isinstance(descriptor, Mapping)
                    else {
                        name: getattr(descriptor, name)
                        for name in descriptor.__dataclass_fields__  # type: ignore[attr-defined]
                    }
                )
                nested_joint = values.pop("joint", None)
                joints.append(
                    self.add_spring6dof_joint(
                        nested_joint,
                        **{
                            key: value
                            for key, value in values.items()
                            if key
                            in {
                                "name_jp",
                                "name_en",
                                "rigid_body_a",
                                "rigid_body_b",
                                "position",
                                "rotation",
                                "position_min",
                                "position_max",
                                "rotation_min",
                                "rotation_max",
                                "position_spring",
                                "rotation_spring",
                                "stable_id",
                                "metadata",
                            }
                        },
                    )
                )

            weight_reports: list[dict[str, object]] = []
            for weight_index, operation in enumerate(component.weight_operations):
                values = (
                    {
                        name: getattr(operation, name)
                        for name in operation.__dataclass_fields__  # type: ignore[attr-defined]
                    }
                    if not isinstance(operation, Mapping)
                    else dict(operation)
                )
                vertex_ref = values.pop("vertex_ref", values.pop("vertex_index", None))
                if vertex_ref is None:
                    raise PmxTransactionError(
                        f"weight_operations[{weight_index}] has no vertex_ref"
                    )
                vertex_index = self._resolve_reference(
                    vertex_ref,
                    kind="vertex",
                    count=len(self.model.vertices),
                    field=f"weight_operations[{weight_index}].vertex_ref",
                    allow_sentinel=False,
                )
                weights = []
                for pair in values.get("weights", ()):
                    if len(pair) != 2:
                        raise PmxTransactionError(
                            f"weight_operations[{weight_index}].weights item must have two values"
                        )
                    weights.append(
                        [
                            self._resolve_reference(
                                pair[0],
                                kind="bone",
                                count=len(self.model.bones),
                                field=f"weight_operations[{weight_index}].bone_index",
                                allow_sentinel=True,
                            ),
                            pair[1],
                        ]
                    )
                self.set_weight(
                    vertex_index,
                    values["weight_mode"],
                    weights,
                    sdef_c=values.get("sdef_c"),
                    sdef_r0=values.get("sdef_r0"),
                    sdef_r1=values.get("sdef_r1"),
                )
                weight_reports.append(
                    {
                        "operation_index": weight_index,
                        "vertex_index": vertex_index,
                        "weight_mode": int(
                            self.model.vertices[vertex_index].weight_mode
                        ),
                        "weights": deepcopy(self.model.vertices[vertex_index].weight),
                    }
                )

            self._validate_component_policy(
                component,
                tuple(anchors) + tuple(dynamics),
                tuple(joints),
            )
            result = PhysicsComponentResult(
                stable_id=stable_id,
                region=region,
                side=side,
                confidence=confidence,
                source_template=source_template,
                anchor_bodies=tuple(anchors),
                dynamic_bodies=tuple(dynamics),
                joints=tuple(joints),
                bones=tuple(bone_references),
                weight_operations=tuple(weight_reports),
                changes=tuple(
                    {
                        "kind": kind,
                        "stable_id": reference.stable_id,
                        "final_index": reference.final_index,
                        "source": reference.source,
                        "metadata": deepcopy(reference.metadata),
                    }
                    for kind, references in (
                        ("bone", bone_references),
                        ("rigid_body", anchors + dynamics),
                        ("joint", joints),
                    )
                    for reference in references
                ),
                metadata={
                    "collision_policy": deepcopy(component.collision_policy),
                    "validation_policy": deepcopy(component.validation_policy),
                },
            )
            self._components.append(result)
            return result
        except BaseException:
            self.model = baseline
            self._stable_refs = stable_baseline
            self._stable_temporary_refs = stable_temporary_baseline
            self._component_stable_ids = component_ids_baseline
            self._temporary_indices = temporary_baseline
            del self._added_bones[added_bones_baseline:]
            del self._added_rigid_bodies[added_bodies_baseline:]
            del self._added_joints[added_joints_baseline:]
            del self._components[components_baseline:]
            raise

    append_physics_component = add_physics_component

    def _validate_component_policy(
        self,
        component: PhysicsComponentSpec,
        bodies: Sequence[AddedRigidBodyRef],
        joints: Sequence[AddedJointRef],
    ) -> None:
        policy = dict(component.validation_policy or {})
        if "max_bodies" in policy and len(bodies) > int(policy["max_bodies"]):
            raise PmxTransactionError("physics component exceeds validation max_bodies")
        if "max_joints" in policy and len(joints) > int(policy["max_joints"]):
            raise PmxTransactionError("physics component exceeds validation max_joints")
        collision = dict(component.collision_policy or {})
        allowed = collision.get("allowed_groups", collision.get("collision_groups"))
        if allowed is not None:
            allowed_set = {
                _require_int_range(value, "collision_policy.allowed_groups", 0, 15)
                for value in allowed
            }
            for reference in bodies:
                index = self._temporary_indices[reference.temporary_ref]
                if self.model.rigidbodies[index].collision_group not in allowed_set:
                    raise PmxTransactionError(
                        "physics component collision group violates collision_policy"
                    )
        if bodies and not joints and not policy.get("allow_orphans", False):
            raise PmxTransactionError(
                "physics component contains rigid bodies but no Joint; orphan records are not allowed"
            )
        body_indices = {
            self._temporary_indices[reference.temporary_ref] for reference in bodies
        }
        connected: set[int] = set()
        for reference in joints:
            index = self._temporary_indices[reference.temporary_ref]
            joint = self.model.joints[index]
            if joint.rigidbody1_index != -1:
                connected.add(joint.rigidbody1_index)
            if joint.rigidbody2_index != -1:
                connected.add(joint.rigidbody2_index)
        if body_indices - connected and not policy.get("allow_orphans", False):
            raise PmxTransactionError(
                "physics component contains a rigid body not referenced by a Joint"
            )

    def add_bone(
        self,
        bone: PmxBone | None = None,
        *,
        name_jp: str = "",
        name_en: str = "",
        position: Sequence[float] | None = None,
        parent_index: object = -1,
        stable_id: str | None = None,
        metadata: Mapping[str, object] | None = None,
        **kwargs: Any,
    ) -> int:
        """Append a bone and return its new global index."""
        self._ensure_open()
        if bone is not None and (
            kwargs or name_jp or name_en or position is not None or parent_index != -1
        ):
            raise PmxTransactionError("Pass either a PmxBone or bone keyword fields")
        if bone is None:
            values = dict(kwargs)
            values.update(
                name_jp=name_jp,
                name_en=name_en,
                position=None if position is None else list(position),
                parent_index=parent_index,
            )
            bone = PmxBone(**values)
        elif not isinstance(bone, PmxBone):
            raise PmxTransactionError("bone must be a PmxBone")
        if bone.parent_index != -1:
            bone.parent_index = self._resolve_reference(
                bone.parent_index,
                kind="bone",
                count=len(self.model.bones),
                field="bone.parent_index",
            )
        index = len(self.model.bones)
        if stable_id is not None:
            selected_id, temporary_ref = self._register_stable_id(
                stable_id, "bone", index
            )
            del selected_id
            del temporary_ref
        self.model.bones.append(deepcopy(bone))
        return index

    append_bone = add_bone

    def bone(self, bone_index: int) -> PmxBone:
        """Return a transaction-local Bone for inspection or modification."""
        self._ensure_open()
        return self.model.bones[
            _require_index(bone_index, len(self.model.bones), "bone_index")
        ]

    def set_weight(
        self,
        vertex_index: int,
        weight_mode: WeightMode | int,
        weights: Sequence[Sequence[int | float]],
        *,
        sdef_c: Sequence[float] | None = None,
        sdef_r0: Sequence[float] | None = None,
        sdef_r1: Sequence[float] | None = None,
    ) -> "PmxEditTransaction":
        """Set one vertex using an explicit PMX weight layout."""
        self._ensure_open()
        vertex_index = _require_index(
            vertex_index, len(self.model.vertices), "vertex_index"
        )
        try:
            mode = WeightMode(weight_mode)
        except (TypeError, ValueError) as exc:
            raise PmxTransactionError("weight_mode must be a WeightMode value") from exc
        if mode is WeightMode.QDEF and self.model.header.version < 2.1:
            raise PmxTransactionError("QDEF requires PMX 2.1")
        expected = {
            WeightMode.BDEF1: 1,
            WeightMode.BDEF2: 2,
            WeightMode.BDEF4: 4,
            WeightMode.SDEF: 2,
            WeightMode.QDEF: 4,
        }[mode]
        if isinstance(cast(object, weights), (str, bytes)):
            raise PmxTransactionError("weights must be a sequence")
        if len(weights) != expected:
            raise PmxTransactionError(
                f"{mode.name} requires exactly {expected} weight records"
            )
        normalized: list[list[int | float]] = []
        for index, pair in enumerate(weights):
            pair_object = cast(object, pair)
            if (
                not isinstance(pair_object, Sequence)
                or isinstance(pair_object, (str, bytes))
                or len(pair_object) != 2
            ):
                raise PmxTransactionError(
                    f"weights[{index}] must be [bone_index, weight]"
                )
            pair_values = cast(Sequence[int | float], pair_object)
            bone = pair_values[0]
            if isinstance(bone, bool) or not isinstance(bone, int):
                raise PmxTransactionError(f"weights[{index}].bone_index must be int")
            if bone != -1 and not 0 <= bone < len(self.model.bones):
                raise PmxTransactionError(
                    f"weights[{index}].bone_index is out of range"
                )
            normalized.append(
                [bone, _require_weight(pair_values[1], f"weights[{index}].weight")]
            )
        if mode is WeightMode.BDEF1 and not math.isclose(normalized[0][1], 1.0):
            raise PmxTransactionError("BDEF1 requires a weight of 1.0")
        if mode in (WeightMode.BDEF2, WeightMode.SDEF):
            if not math.isclose(normalized[0][1] + normalized[1][1], 1.0, abs_tol=1e-6):
                raise PmxTransactionError("BDEF2/SDEF weights must sum to 1.0")
        if mode in (WeightMode.BDEF4, WeightMode.QDEF):
            if not math.isclose(sum(pair[1] for pair in normalized), 1.0, abs_tol=1e-6):
                raise PmxTransactionError("BDEF4/QDEF weights must sum to 1.0")
        checked_vectors: list[list[float]] = []
        if mode is WeightMode.SDEF:
            if sdef_c is None or sdef_r0 is None or sdef_r1 is None:
                raise PmxTransactionError("SDEF requires C, R0, and R1 vectors")
            vectors = (sdef_c, sdef_r0, sdef_r1)
            for name, value in zip(("sdef_c", "sdef_r0", "sdef_r1"), vectors, strict=True):
                if not isinstance(value, Sequence) or len(value) != 3 or any(
                    isinstance(component, bool)
                    or not isinstance(component, (int, float))
                    or not math.isfinite(float(component))
                    for component in value
                ):
                    raise PmxTransactionError(f"{name} must be a finite vec3")
                checked_vectors.append([float(component) for component in value])
        else:
            if any(value is not None for value in (sdef_c, sdef_r0, sdef_r1)):
                raise PmxTransactionError("SDEF vectors are only valid in SDEF mode")
        vertex = self.model.vertices[vertex_index]
        vertex.weight_mode = mode
        vertex.weight = normalized
        if mode is WeightMode.SDEF:
            vertex.sdef_c, vertex.sdef_r0, vertex.sdef_r1 = checked_vectors
        else:
            vertex.sdef_c = vertex.sdef_r0 = vertex.sdef_r1 = None
        return self

    def set_weight_batch(self, edits: Iterable[PmxWeightEdit]) -> "PmxEditTransaction":
        """Replace complete weight records atomically within this transaction.

        Input order has no effect on output. Any invalid record restores all
        vertices touched by this call, while leaving earlier transaction edits.
        The enclosing transaction still commits through strict reparse and an
        atomic file write.
        """
        self._ensure_open()
        ordered = list(edits)
        if any(not isinstance(edit, PmxWeightEdit) for edit in ordered):
            raise PmxTransactionError("edits must contain PmxWeightEdit records")
        for edit in ordered:
            _require_index(edit.vertex_index, len(self.model.vertices), "vertex_index")
        ordered.sort(key=lambda edit: edit.vertex_index)
        seen: set[int] = set()
        before: dict[int, PmxVertex] = {}
        try:
            for edit in ordered:
                index = _require_index(
                    edit.vertex_index, len(self.model.vertices), "vertex_index"
                )
                if index in seen:
                    raise PmxTransactionError(
                        f"duplicate vertex_index {index} in weight batch"
                    )
                seen.add(index)
                before[index] = deepcopy(self.model.vertices[index])
                self.set_weight(
                    index, edit.weight_mode, edit.weights,
                    sdef_c=edit.sdef_c, sdef_r0=edit.sdef_r0,
                    sdef_r1=edit.sdef_r1,
                )
        except BaseException:
            for index, original in before.items():
                self.model.vertices[index] = original
            raise
        return self

    def set_vertex_weights(
        self,
        vertex_indices: int | Iterable[int],
        bone_index: int,
        weight: float = 1.0,
        *,
        preserve_existing: bool = True,
        mode: WeightMode | int | None = None,
    ) -> "PmxEditTransaction":
        """Set or paint one bone influence over a vertex collection.

        The default uses BDEF2 with the strongest previous influence receiving the
        remaining weight.  ``preserve_existing=False`` paints a clean BDEF1.
        """
        self._ensure_open()
        bone_index = _require_index(bone_index, len(self.model.bones), "bone_index")
        amount = _require_weight(weight)
        indices = (
            [vertex_indices]
            if isinstance(vertex_indices, int)
            else list(vertex_indices)
        )
        try:
            selected_mode = None if mode is None else WeightMode(mode)
        except (TypeError, ValueError) as exc:
            raise PmxTransactionError("mode must be BDEF1 or BDEF2") from exc
        for item_index in indices:
            vertex_index = _require_index(
                item_index, len(self.model.vertices), "vertex_index"
            )
            vertex = self.model.vertices[vertex_index]
            if selected_mode is WeightMode.BDEF1 or (
                selected_mode is None and (not preserve_existing or amount >= 1.0)
            ):
                vertex.weight_mode = WeightMode.BDEF1
                vertex.weight = [[bone_index, 1.0]]
                vertex.sdef_c = vertex.sdef_r0 = vertex.sdef_r1 = None
                continue

            if selected_mode not in (None, WeightMode.BDEF2):
                raise PmxTransactionError(
                    "set_vertex_weights currently paints BDEF1 or BDEF2; use the "
                    "collection vertex editor for BDEF4/SDEF/QDEF"
                )
            previous = [
                (int(pair[0]), float(pair[1]))
                for pair in vertex.weight
                if int(pair[0]) != bone_index and int(pair[0]) != -1
            ]
            other = max(previous, key=lambda pair: pair[1])[0] if previous else -1
            vertex.weight_mode = WeightMode.BDEF2
            vertex.weight = [[bone_index, amount], [other, 1.0 - amount]]
            vertex.sdef_c = vertex.sdef_r0 = vertex.sdef_r1 = None
        return self

    paint_weights = set_vertex_weights
    set_weights = set_vertex_weights

    def append_bone_morph_items(
        self,
        morph_index: int,
        items: Sequence[PmxMorphItemBone],
    ) -> Self:
        """Append explicit Bone Morph items without replacing existing controls.

        Args:
            morph_index: Existing Bone Morph index; names and controller indices stay.
            items: Complete ordered items, copied into this isolated transaction.

        Returns:
            This open transaction.

        Raises:
            PmxTransactionError: An index, type or item sequence is invalid.
            PmxValidationError: Complete model validation rejects an item payload.

        Note:
            Duplicate influences and raw xyzw quaternions retain their order.
            This operation never infers bone mappings or evaluates a Morph pose.
            An enclosing atomic batch supplies the shared rollback boundary.
        """
        self._ensure_open()
        index = _require_index(morph_index, len(self.model.morphs), "morph_index")
        morph = self.model.morphs[index]
        if morph.morph_type != MorphType.BONE:
            raise PmxTransactionError("morph_index must select a Bone Morph")
        if (
            isinstance(items, (str, bytes))
            or not isinstance(items, Sequence)
            or not items
        ):
            raise PmxTransactionError("items must be a nonempty Bone Morph sequence")
        copied: list[PmxMorphItemBone] = []
        for offset, item in enumerate(items):
            if not isinstance(item, PmxMorphItemBone):
                raise PmxTransactionError(f"items[{offset}] must be a PmxMorphItemBone")
            _require_index(
                item.bone_index, len(self.model.bones), f"items[{offset}].bone_index"
            )
            copied.append(deepcopy(item))
        with self.atomic_batch():
            self.model.morphs[index].items.extend(copied)
        return self

    def add_morph(
        self,
        morph: PmxMorph,
        *,
        display_frame_index: int | None = None,
    ) -> int:
        """Append a morph and optionally add it to a Display Frame."""
        self._ensure_open()
        if not isinstance(morph, PmxMorph):
            raise PmxTransactionError("morph must be a PmxMorph")
        if display_frame_index is not None:
            _require_index(
                display_frame_index, len(self.model.frames), "display_frame_index"
            )
        morph_index = len(self.model.morphs)
        self.model.morphs.append(deepcopy(morph))
        if display_frame_index is not None:
            self.model.frames[display_frame_index].items.append(
                PmxFrameItem(is_morph=True, index=morph_index)
            )
        return morph_index

    def add_vertex_morph(
        self,
        *,
        name_jp: str,
        name_en: str = "",
        offsets: Mapping[int, Sequence[float]] | Iterable[PmxMorphItemVertex],
        panel: MorphPanel | int = MorphPanel.OTHER,
        display_frame_index: int | None = None,
    ) -> int:
        """Create a vertex morph from ``vertex_index -> vec3`` offsets."""
        self._ensure_open()
        if isinstance(offsets, Mapping):
            items = [
                PmxMorphItemVertex(
                    _require_index(index, len(self.model.vertices), "vertex_index"),
                    list(offset),
                )
                for index, offset in offsets.items()
            ]
        else:
            items = [deepcopy(item) for item in offsets]
            if not all(isinstance(item, PmxMorphItemVertex) for item in items):
                raise PmxTransactionError(
                    "offsets must be a mapping or PmxMorphItemVertex iterable"
                )
        try:
            selected_panel = MorphPanel(panel)
        except (TypeError, ValueError) as exc:
            raise PmxTransactionError("panel must be a MorphPanel value") from exc
        morph = PmxMorph(
            name_jp=name_jp,
            name_en=name_en,
            panel=selected_panel,
            morph_type=MorphType.VERTEX,
            items=items,
        )
        return self.add_morph(morph, display_frame_index=display_frame_index)

    def remove_part(
        self,
        material_indices: Iterable[int] | None = None,
        *,
        material_names: Iterable[str] | None = None,
        compact_vertices: bool = False,
    ) -> dict[str, dict[int, int]]:
        """Remove a material-defined part without silently dropping references.

        PMX has no explicit part boundary, so this strategy uses contiguous
        Material face ranges as the boundary.  By default orphan vertices,
        bones, and textures are retained; ``compact_vertices=True`` removes only
        vertices used exclusively by removed faces and rejects live Morph or Soft
        Body references to them.
        """
        self._ensure_open()
        baseline_model = deepcopy(self.model)
        baseline_maps = deepcopy(self._index_maps)
        try:
            return self._remove_part_impl(
                material_indices,
                material_names=material_names,
                compact_vertices=compact_vertices,
            )
        except BaseException:
            self.model = baseline_model
            self._index_maps = baseline_maps
            raise

    remove_materials = remove_part

    def _remove_part_impl(
        self,
        material_indices: Iterable[int] | None,
        *,
        material_names: Iterable[str] | None,
        compact_vertices: bool,
    ) -> dict[str, dict[int, int]]:
        if material_indices is not None and material_names is not None:
            raise PmxTransactionError(
                "Pass either material_indices or material_names, not both"
            )
        validate_pmx_model(self.model, limits=self._limits)
        if material_names is not None:
            names = list(material_names)
            if any(not isinstance(name, str) for name in names):
                raise PmxTransactionError("material_names must contain strings")
            selected = {
                index
                for index, material in enumerate(self.model.materials)
                if material.name_jp in names or material.name_en in names
            }
            if not selected:
                raise PmxTransactionError("No Material matched material_names")
        elif material_indices is not None:
            if isinstance(material_indices, (str, bytes)):
                raise PmxTransactionError("material_indices must contain integers")
            selected = {
                _require_index(index, len(self.model.materials), "material_index")
                for index in material_indices
            }
            if not selected:
                raise PmxTransactionError("material_indices cannot be empty")
        else:
            raise PmxTransactionError(
                "remove_part requires material_indices or material_names"
            )

        material_map = {
            old_index: new_index
            for new_index, old_index in enumerate(
                index
                for index in range(len(self.model.materials))
                if index not in selected
            )
        }
        face_materials: list[int] = []
        for material_index, material in enumerate(self.model.materials):
            face_materials.extend([material_index] * (material.face_count // 3))
        retained_face_indices = [
            face_index
            for face_index, material_index in enumerate(face_materials)
            if material_index not in selected
        ]

        for morph_index, morph in enumerate(self.model.morphs):
            for item_index, item in enumerate(morph.items):
                if isinstance(item, PmxMorphItemMaterial):
                    if item.material_index in selected:
                        raise PmxTransactionError(
                            "Cannot remove a Material referenced by "
                            f"morphs[{morph_index}].items[{item_index}]"
                        )
        for soft_body_index, soft_body in enumerate(self.model.softbodies):
            if soft_body.material_index in selected:
                raise PmxTransactionError(
                    "Cannot remove Material referenced by "
                    f"softbodies[{soft_body_index}].material_index"
                )

        retained_faces = [self.model.faces[index] for index in retained_face_indices]
        retained_assignments = [
            face_materials[index] for index in retained_face_indices
        ]
        new_materials = []
        for old_index, material in enumerate(self.model.materials):
            if old_index in selected:
                continue
            copied_material = deepcopy(material)
            copied_material.face_count = retained_assignments.count(old_index) * 3
            new_materials.append(copied_material)
        for morph in self.model.morphs:
            for item in morph.items:
                if isinstance(item, PmxMorphItemMaterial) and item.material_index != -1:
                    item.material_index = material_map[item.material_index]
        for soft_body in self.model.softbodies:
            if soft_body.material_index != -1:
                soft_body.material_index = material_map[soft_body.material_index]

        vertex_map = {index: index for index in range(len(self.model.vertices))}
        if compact_vertices:
            removed_face_vertices = {
                vertex_index
                for face_index, face in enumerate(self.model.faces)
                if face_index not in retained_face_indices
                for vertex_index in face
            }
            retained_face_vertices = {
                vertex_index for face in retained_faces for vertex_index in face
            }
            candidates = removed_face_vertices - retained_face_vertices
            for morph_index, morph in enumerate(self.model.morphs):
                if morph.morph_type in (
                    MorphType.VERTEX,
                    MorphType.UV,
                    MorphType.EXTENDED_UV1,
                    MorphType.EXTENDED_UV2,
                    MorphType.EXTENDED_UV3,
                    MorphType.EXTENDED_UV4,
                ):
                    if any(item.vertex_index in candidates for item in morph.items):
                        raise PmxTransactionError(
                            "Cannot compact vertices referenced by "
                            f"morphs[{morph_index}]"
                        )
            for soft_body_index, soft_body in enumerate(self.model.softbodies):
                if any(
                    anchor.vertex_index in candidates for anchor in soft_body.anchors
                ) or any(index in candidates for index in soft_body.pin_vertex_indices):
                    raise PmxTransactionError(
                        "Cannot compact vertices referenced by "
                        f"softbodies[{soft_body_index}]"
                    )
            vertex_map = {}
            compacted_vertices = []
            for old_index, vertex in enumerate(self.model.vertices):
                if old_index in candidates:
                    continue
                vertex_map[old_index] = len(compacted_vertices)
                compacted_vertices.append(vertex)
            retained_faces = [
                [vertex_map[index] for index in face] for face in retained_faces
            ]
            for morph in self.model.morphs:
                if morph.morph_type in (
                    MorphType.VERTEX,
                    MorphType.UV,
                    MorphType.EXTENDED_UV1,
                    MorphType.EXTENDED_UV2,
                    MorphType.EXTENDED_UV3,
                    MorphType.EXTENDED_UV4,
                ):
                    for item in morph.items:
                        item.vertex_index = vertex_map[item.vertex_index]
            for soft_body in self.model.softbodies:
                for anchor in soft_body.anchors:
                    anchor.vertex_index = vertex_map[anchor.vertex_index]
                soft_body.pin_vertex_indices = [
                    vertex_map[index] for index in soft_body.pin_vertex_indices
                ]
            self.model.vertices = compacted_vertices

        self.model.faces = retained_faces
        self.model.materials = new_materials
        self._compose_index_map("materials", material_map)
        self._compose_index_map("vertices", vertex_map)
        return {
            "materials": material_map,
            "faces": {
                old_index: new_index
                for new_index, old_index in enumerate(retained_face_indices)
            },
            "vertices": vertex_map,
            "removed_materials": {index: -1 for index in selected},
        }

    def replace_part(
        self,
        part: PmxModel | PmxDocument | str | Path,
        *,
        material_indices: Iterable[int] | None = None,
        material_names: Iterable[str] | None = None,
        include_frames: bool = True,
        compact_vertices: bool = False,
    ) -> dict[str, Any]:
        """Remove a Material-defined part, then merge its replacement atomically."""
        self._ensure_open()
        baseline_model = deepcopy(self.model)
        baseline_maps = deepcopy(self._index_maps)
        try:
            removed = self.remove_part(
                material_indices,
                material_names=material_names,
                compact_vertices=compact_vertices,
            )
            merged = self.merge_part(part, include_frames=include_frames)
            return {"removed": removed, "merged": merged}
        except BaseException:
            self.model = baseline_model
            self._index_maps = baseline_maps
            raise

    replace = replace_part

    def merge_part(
        self,
        part: PmxModel | PmxDocument | str | Path,
        *,
        include_frames: bool = True,
    ) -> dict[str, dict[int, int]]:
        """Merge a PMX part atomically into the transaction-local model."""
        self._ensure_open()
        baseline_model = deepcopy(self.model)
        baseline_maps = deepcopy(self._index_maps)
        try:
            return self._merge_part_impl(part, include_frames=include_frames)
        except BaseException:
            self.model = baseline_model
            self._index_maps = baseline_maps
            raise

    def _merge_part_impl(
        self,
        part: PmxModel | PmxDocument | str | Path,
        *,
        include_frames: bool,
    ) -> dict[str, dict[int, int]]:
        """Merge a complete PMX part and return every applied index mapping.

        Bones are matched by Japanese/English name; all other source records are
        appended.  ``include_frames=False`` is an explicit opt-out and refuses a
        part that contains frames rather than silently discarding them.
        """
        self._ensure_open()
        source = _part_model(part)
        try:
            validate_pmx_model(source, limits=self._limits)
        except PmxValidationError as exc:
            raise PmxTransactionError(f"Invalid PMX part: {exc}") from exc
        if source.header.version > self.model.header.version:
            raise PmxTransactionError(
                "Cannot merge a newer PMX version into an older target"
            )
        if source.frames and not include_frames:
            raise PmxTransactionError(
                "Part contains Display Frames; pass include_frames=True to merge them"
            )
        if source.header.additional_uv_count > self.model.header.additional_uv_count:
            old_count = self.model.header.additional_uv_count
            new_count = source.header.additional_uv_count
            for vertex in self.model.vertices:
                vertex.additional_uvs.extend(
                    [[0.0, 0.0, 0.0, 0.0] for _ in range(new_count - old_count)]
                )
            self.model.header.additional_uv_count = new_count

        texture_map: dict[int, int] = {}
        for source_index, texture in enumerate(source.textures):
            try:
                target_index = self.model.textures.index(texture)
            except ValueError:
                self.model.textures.append(texture)
                target_index = len(self.model.textures) - 1
            texture_map[source_index] = target_index

        bone_map: dict[int, int] = {}
        appended_bone_sources: list[int] = []
        for source_index, bone in enumerate(source.bones):
            matched_index = _name_match(self.model.bones, bone)
            if matched_index is None:
                target_index = len(self.model.bones)
                self.model.bones.append(deepcopy(bone))
                appended_bone_sources.append(source_index)
            else:
                target_index = matched_index
            bone_map[source_index] = target_index
        for source_index in appended_bone_sources:
            _remap_bone_record(self.model.bones[bone_map[source_index]], bone_map)

        material_map: dict[int, int] = {}
        for source_index, material in enumerate(source.materials):
            copied_material = deepcopy(material)
            copied_material.texture_index = _remap_index(
                copied_material.texture_index, texture_map
            )
            copied_material.sphere_texture_index = _remap_index(
                copied_material.sphere_texture_index, texture_map
            )
            if copied_material.toon_sharing.value == 0:
                copied_material.toon_texture_index = _remap_index(
                    copied_material.toon_texture_index, texture_map
                )
            material_map[source_index] = len(self.model.materials)
            self.model.materials.append(copied_material)

        vertex_map = {
            source_index: len(self.model.vertices) + source_index
            for source_index in range(len(source.vertices))
        }
        for vertex in source.vertices:
            copied_vertex = deepcopy(vertex)
            _remap_vertex_record(copied_vertex, bone_map)
            if (
                len(copied_vertex.additional_uvs)
                < self.model.header.additional_uv_count
            ):
                copied_vertex.additional_uvs.extend(
                    [
                        [0.0, 0.0, 0.0, 0.0]
                        for _ in range(
                            self.model.header.additional_uv_count
                            - len(copied_vertex.additional_uvs)
                        )
                    ]
                )
            self.model.vertices.append(copied_vertex)

        for face in source.faces:
            self.model.faces.append([vertex_map[index] for index in face])

        rigid_map = {
            source_index: len(self.model.rigidbodies) + source_index
            for source_index in range(len(source.rigidbodies))
        }
        for body in source.rigidbodies:
            copied_body = deepcopy(body)
            copied_body.bone_index = _remap_index(copied_body.bone_index, bone_map)
            self.model.rigidbodies.append(copied_body)

        morph_map = {
            source_index: len(self.model.morphs) + source_index
            for source_index in range(len(source.morphs))
        }
        for morph in source.morphs:
            copied_morph = deepcopy(morph)
            _remap_morph_record(
                copied_morph,
                vertex_map=vertex_map,
                bone_map=bone_map,
                material_map=material_map,
                morph_map=morph_map,
                rigid_map=rigid_map,
            )
            self.model.morphs.append(copied_morph)

        if include_frames:
            self._merge_frames(source.frames, bone_map, morph_map)

        for joint in source.joints:
            copied_joint = deepcopy(joint)
            copied_joint.rigidbody1_index = _remap_index(
                copied_joint.rigidbody1_index, rigid_map
            )
            copied_joint.rigidbody2_index = _remap_index(
                copied_joint.rigidbody2_index, rigid_map
            )
            self.model.joints.append(copied_joint)

        for soft_body in source.softbodies:
            copied_soft_body = deepcopy(soft_body)
            copied_soft_body.material_index = material_map[
                copied_soft_body.material_index
            ]
            for anchor in copied_soft_body.anchors:
                anchor.rigidbody_index = _remap_index(anchor.rigidbody_index, rigid_map)
                anchor.vertex_index = vertex_map[anchor.vertex_index]
            copied_soft_body.pin_vertex_indices = [
                vertex_map[index] for index in copied_soft_body.pin_vertex_indices
            ]
            self.model.softbodies.append(copied_soft_body)

        return {
            "vertices": vertex_map,
            "textures": texture_map,
            "materials": material_map,
            "bones": bone_map,
            "morphs": morph_map,
            "rigid_bodies": rigid_map,
        }

    merge = merge_part

    def _merge_frames(
        self,
        frames: Sequence[PmxFrame],
        bone_map: Mapping[int, int],
        morph_map: Mapping[int, int],
    ) -> None:
        special_targets = [
            index
            for index, frame in enumerate(self.model.frames[:2])
            if frame.is_special
        ]
        special_seen = 0
        for source_frame in frames:
            copied = deepcopy(source_frame)
            for item in copied.items:
                item.index = (morph_map if item.is_morph else bone_map)[item.index]
            if copied.is_special:
                if special_seen < len(special_targets):
                    self.model.frames[special_targets[special_seen]].items.extend(
                        copied.items
                    )
                elif len(special_targets) < 2:
                    copied.is_special = True
                    insertion_index = len(special_targets)
                    self.model.frames.insert(insertion_index, copied)
                    self._index_maps["display_frames"] = {
                        original: (
                            current + 1 if current >= insertion_index else current
                        )
                        for original, current in self._index_maps[
                            "display_frames"
                        ].items()
                    }
                    special_targets.append(insertion_index)
                else:
                    raise PmxTransactionError(
                        "Cannot merge more than two special Display Frames"
                    )
                special_seen += 1
            else:
                copied.is_special = False
                self.model.frames.append(copied)


def edit_pmx(
    source: PmxModel | PmxDocument | str | Path,
    *,
    output_path: str | Path | None = None,
) -> PmxEditTransaction:
    """Create a composable ``with`` transaction for PMX model editing."""
    return PmxEditTransaction(source, output_path=output_path)


def validate_physics_component(
    model: PmxModel,
    component: PhysicsComponentSpec | PhysicsComponentResult,
    *,
    limits: Any | None = None,
) -> tuple[Any, ...]:
    """Return structural diagnostics for one physics component.

    This deliberately performs no Bullet/runtime simulation.  A non-empty result
    means the candidate needs attention before it can be treated as structurally
    safe; callers remain responsible for runtime and visual validation.
    """
    from pypmxvmd.common.pmx.outfit import PmxDiagnostic, PmxInspectionLimits

    if not isinstance(model, PmxModel):
        return (
            PmxDiagnostic(
                "error",
                "invalid_model",
                "model must be a PmxModel",
                "model",
                action_required=True,
            ),
        )
    diagnostics: list[PmxDiagnostic] = []
    if not math.isclose(float(model.header.version), 2.0, abs_tol=1e-6):
        diagnostics.append(
            PmxDiagnostic(
                "error",
                "unsupported_version",
                "physics component validation currently requires PMX 2.0",
                "header.version",
                action_required=True,
            )
        )
    try:
        validate_pmx_model(model, limits=DEFAULT_PMX_LIMITS)
    except PmxValidationError as exc:
        diagnostics.append(
            PmxDiagnostic(
                "error", "invalid_model", str(exc), exc.field, action_required=True
            )
        )

    body_indices: set[int] = set()
    joint_indices: set[int] = set()
    if isinstance(component, PhysicsComponentResult):
        for reference in component.anchor_bodies + component.dynamic_bodies:
            if reference.final_index is None:
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "unresolved_reference",
                        f"Rigid Body {reference.stable_id!r} has no final index",
                        action_required=True,
                    )
                )
            elif not 0 <= reference.final_index < len(model.rigidbodies):
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "rigid_body_reference",
                        f"Rigid Body index {reference.final_index} is outside the model",
                        "rigid_bodies",
                        action_required=True,
                    )
                )
            else:
                body_indices.add(reference.final_index)
        for reference in component.joints:
            if reference.final_index is None:
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "unresolved_reference",
                        f"Joint {reference.stable_id!r} has no final index",
                        action_required=True,
                    )
                )
            elif not 0 <= reference.final_index < len(model.joints):
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "joint_reference",
                        f"Joint index {reference.final_index} is outside the model",
                        "joints",
                        action_required=True,
                    )
                )
            else:
                joint_indices.add(reference.final_index)
    else:
        # A declarative spec has no final indexes yet.  Validate every descriptor
        # and reference instead of returning after the first body pass; this gives
        # Rebuilder a complete fail-closed report before it opens a transaction.
        body_descriptors = list(component.anchor_bodies) + list(
            component.dynamic_bodies
        )
        bone_descriptors = list(component.bone_requests)
        weight_descriptors = list(component.weight_operations)
        body_ids: set[str] = set()
        bone_ids: set[str] = set()
        component_ids: set[str] = set()
        referenced_body_ids: set[str] = set()

        def values_for(descriptor: object) -> Mapping[str, object] | None:
            if isinstance(descriptor, PmxRigidBody):
                return {
                    "body": descriptor,
                    "bone": descriptor.bone_index,
                    "collision_group": descriptor.collision_group,
                    "collision_mask": descriptor.collision_mask,
                    "shape": descriptor.shape,
                    "size": descriptor.size,
                    "position": descriptor.position,
                    "rotation": descriptor.rotation,
                    "physics_mode": descriptor.physics_mode,
                    "mass": descriptor.mass,
                    "move_damping": descriptor.move_damping,
                    "rotation_damping": descriptor.rotation_damping,
                    "repulsion": descriptor.repulsion,
                    "friction": descriptor.friction,
                }
            if isinstance(descriptor, Mapping):
                values = dict(descriptor)
                nested = values.get("body")
                if isinstance(nested, PmxRigidBody):
                    base = values_for(nested) or {}
                    base = dict(base)
                    base.update(
                        {key: value for key, value in values.items() if key != "body"}
                    )
                    return base
                nested_joint = values.get("joint")
                if isinstance(nested_joint, PmxJoint):
                    base = {
                        "joint_type": nested_joint.joint_type,
                        "rigid_body_a": nested_joint.rigidbody1_index,
                        "rigid_body_b": nested_joint.rigidbody2_index,
                        "position": nested_joint.position,
                        "rotation": nested_joint.rotation,
                        "position_min": nested_joint.position_min,
                        "position_max": nested_joint.position_max,
                        "rotation_min": nested_joint.rotation_min,
                        "rotation_max": nested_joint.rotation_max,
                        "position_spring": nested_joint.position_spring,
                        "rotation_spring": nested_joint.rotation_spring,
                    }
                    base.update(
                        {key: value for key, value in values.items() if key != "joint"}
                    )
                    return base
                return values
            if hasattr(descriptor, "__dataclass_fields__"):
                return {
                    name: getattr(descriptor, name)
                    for name in descriptor.__dataclass_fields__  # type: ignore[attr-defined]
                }
            return None

        def add_diagnostic(code: str, message: str, path: str) -> None:
            diagnostics.append(
                PmxDiagnostic("error", code, message, path, action_required=True)
            )

        def finite_vec(value: object, path: str) -> bool:
            if (
                not isinstance(value, Sequence)
                or isinstance(value, (str, bytes))
                or len(value) != 3
                or any(
                    isinstance(item, bool)
                    or not isinstance(item, (int, float))
                    or not math.isfinite(float(item))
                    for item in value
                )
            ):
                add_diagnostic("invalid_vector", "expected a finite vec3", path)
                return False
            return True

        for index, descriptor in enumerate(bone_descriptors):
            values = (
                dict(descriptor)
                if isinstance(descriptor, Mapping)
                else (
                    {
                        name: getattr(descriptor, name)
                        for name in descriptor.__dataclass_fields__  # type: ignore[attr-defined]
                    }
                    if hasattr(descriptor, "__dataclass_fields__")
                    else None
                )
            )
            if values is None:
                add_diagnostic(
                    "invalid_bone",
                    "descriptor is not a Bone request",
                    f"component.bones[{index}]",
                )
                continue
            stable = values.get("stable_id")
            if stable is not None:
                if not isinstance(stable, str) or not stable:
                    add_diagnostic(
                        "invalid_stable_id",
                        "stable_id must be non-empty",
                        f"component.bones[{index}].stable_id",
                    )
                elif stable in component_ids:
                    add_diagnostic(
                        "duplicate_stable_id",
                        f"duplicate stable_id {stable!r}",
                        f"component.bones[{index}].stable_id",
                    )
                else:
                    bone_ids.add(stable)
                    component_ids.add(stable)

        for index, descriptor in enumerate(body_descriptors):
            path = f"component.bodies[{index}]"
            values = values_for(descriptor)
            if values is None:
                add_diagnostic("invalid_rigid_body", "descriptor is not a body", path)
                continue
            stable = values.get("stable_id")
            if stable is not None:
                if not isinstance(stable, str) or not stable:
                    add_diagnostic(
                        "invalid_stable_id",
                        "stable_id must be non-empty",
                        f"{path}.stable_id",
                    )
                elif stable in body_ids:
                    add_diagnostic(
                        "duplicate_stable_id",
                        f"duplicate stable_id {stable!r}",
                        f"{path}.stable_id",
                    )
                else:
                    body_ids.add(stable)
                    component_ids.add(stable)
            for field_name in ("size", "position", "rotation"):
                finite_vec(values.get(field_name), f"{path}.{field_name}")
            bone_reference = values.get("bone", values.get("bone_index", -1))
            if isinstance(bone_reference, ExistingIndex):
                bone_reference = bone_reference.index
            if isinstance(bone_reference, str):
                if bone_reference not in bone_ids:
                    add_diagnostic(
                        "unresolved_reference",
                        f"unknown bone stable_id {bone_reference!r}",
                        f"{path}.bone",
                    )
            elif isinstance(bone_reference, TemporaryRef):
                add_diagnostic(
                    "unresolved_reference",
                    "temporary bone reference requires an open transaction",
                    f"{path}.bone",
                )
            elif (
                isinstance(bone_reference, bool)
                or not isinstance(bone_reference, int)
                or (bone_reference != -1 and not 0 <= bone_reference < len(model.bones))
            ):
                add_diagnostic(
                    "bone_reference",
                    "bone reference is outside the model/component",
                    f"{path}.bone",
                )
            group = values.get("collision_group", 0)
            if (
                isinstance(group, bool)
                or not isinstance(group, int)
                or not 0 <= group <= 15
            ):
                add_diagnostic(
                    "invalid_collision_group",
                    "collision_group must be in 0..15",
                    f"{path}.collision_group",
                )
            mask = values.get("collision_mask", 0xFFFF)
            if (
                isinstance(mask, bool)
                or not isinstance(mask, int)
                or not 0 <= mask <= 0xFFFF
            ):
                add_diagnostic(
                    "invalid_collision_mask",
                    "collision_mask must be in 0..65535",
                    f"{path}.collision_mask",
                )
            selected_shape: RigidBodyShape | None = None
            for field_name, enum_type in (
                ("shape", RigidBodyShape),
                ("physics_mode", RigidBodyPhysMode),
            ):
                try:
                    enum_value = enum_type(values.get(field_name, enum_type(0)))
                    if field_name == "shape":
                        selected_shape = cast(RigidBodyShape, enum_value)
                except (TypeError, ValueError):
                    add_diagnostic(
                        "invalid_rigid_body",
                        f"{field_name} is not supported",
                        f"{path}.{field_name}",
                    )
            if selected_shape is not None:
                try:
                    _require_rigid_body_size(
                        values.get("size", ()), selected_shape, f"{path}.size"
                    )
                except PmxTransactionError as exc:
                    add_diagnostic("invalid_rigid_body", str(exc), f"{path}.size")
            for field_name in (
                "mass",
                "move_damping",
                "rotation_damping",
                "repulsion",
                "friction",
            ):
                value = values.get(field_name, 0.0)
                if (
                    isinstance(value, bool)
                    or not isinstance(value, (int, float))
                    or not math.isfinite(float(value))
                ):
                    add_diagnostic(
                        "invalid_number", "value must be finite", f"{path}.{field_name}"
                    )
                elif field_name == "mass" and float(value) < 0:
                    add_diagnostic(
                        "invalid_number",
                        "mass must be non-negative",
                        f"{path}.{field_name}",
                    )

        joint_descriptors = list(component.joints)
        for index, descriptor in enumerate(joint_descriptors):
            path = f"component.joints[{index}]"
            values = values_for(descriptor)
            if values is None:
                if isinstance(descriptor, PmxJoint):
                    values = {
                        "joint": descriptor,
                        "rigid_body_a": descriptor.rigidbody1_index,
                        "rigid_body_b": descriptor.rigidbody2_index,
                        "joint_type": descriptor.joint_type,
                        "position": descriptor.position,
                        "rotation": descriptor.rotation,
                        "position_min": descriptor.position_min,
                        "position_max": descriptor.position_max,
                        "rotation_min": descriptor.rotation_min,
                        "rotation_max": descriptor.rotation_max,
                        "position_spring": descriptor.position_spring,
                        "rotation_spring": descriptor.rotation_spring,
                    }
                else:
                    add_diagnostic("invalid_joint", "descriptor is not a Joint", path)
                    continue
            stable = values.get("stable_id")
            if stable is not None:
                if not isinstance(stable, str) or not stable:
                    add_diagnostic(
                        "invalid_stable_id",
                        "stable_id must be non-empty",
                        f"{path}.stable_id",
                    )
                elif stable in body_ids or stable in component_ids:
                    add_diagnostic(
                        "duplicate_stable_id",
                        f"duplicate stable_id {stable!r}",
                        f"{path}.stable_id",
                    )
                else:
                    component_ids.add(stable)
            joint_type = values.get("joint_type", JointType.SPRING6DOF)
            try:
                if JointType(joint_type) is not JointType.SPRING6DOF:
                    raise ValueError
            except (TypeError, ValueError):
                add_diagnostic(
                    "unsupported_joint_type",
                    "PMX 2.0 components require Spring 6DOF",
                    f"{path}.joint_type",
                )
            for field_name in (
                "position",
                "rotation",
                "position_min",
                "position_max",
                "rotation_min",
                "rotation_max",
                "position_spring",
                "rotation_spring",
            ):
                finite_vec(values.get(field_name), f"{path}.{field_name}")
            for minimum_name, maximum_name, label in (
                ("position_min", "position_max", "position"),
                ("rotation_min", "rotation_max", "rotation"),
            ):
                minimum = values.get(minimum_name)
                maximum = values.get(maximum_name)
                if (
                    isinstance(minimum, Sequence)
                    and isinstance(maximum, Sequence)
                    and len(minimum) == len(maximum) == 3
                ):
                    for axis, (lower, upper) in enumerate(zip(minimum, maximum)):
                        if (
                            isinstance(lower, (int, float))
                            and isinstance(upper, (int, float))
                            and lower > upper
                        ):
                            add_diagnostic(
                                "inverted_limit",
                                f"{label} minimum exceeds maximum",
                                f"{path}.{minimum_name}[{axis}]",
                            )
            for ref_name in ("rigid_body_a", "rigid_body_b"):
                reference = values.get(ref_name, -1)
                if isinstance(reference, str):
                    if reference not in body_ids:
                        add_diagnostic(
                            "unresolved_reference",
                            f"unknown body stable_id {reference!r}",
                            f"{path}.{ref_name}",
                        )
                    else:
                        referenced_body_ids.add(reference)
                elif isinstance(reference, TemporaryRef):
                    add_diagnostic(
                        "unresolved_reference",
                        "temporary reference requires an open transaction",
                        f"{path}.{ref_name}",
                    )
                elif (
                    isinstance(reference, bool)
                    or not isinstance(reference, int)
                    or (reference != -1 and not 0 <= reference < len(model.rigidbodies))
                ):
                    add_diagnostic(
                        "rigid_body_reference",
                        "body reference is outside the model/component",
                        f"{path}.{ref_name}",
                    )

        for index, descriptor in enumerate(weight_descriptors):
            path = f"component.weight_operations[{index}]"
            values = (
                dict(descriptor)
                if isinstance(descriptor, Mapping)
                else (
                    {
                        name: getattr(descriptor, name)
                        for name in descriptor.__dataclass_fields__  # type: ignore[attr-defined]
                    }
                    if hasattr(descriptor, "__dataclass_fields__")
                    else None
                )
            )
            if values is None:
                add_diagnostic(
                    "invalid_weight", "descriptor is not a weight operation", path
                )
                continue
            vertex_reference = values.get("vertex_ref", values.get("vertex_index"))
            if isinstance(vertex_reference, ExistingIndex):
                vertex_reference = vertex_reference.index
            if (
                isinstance(vertex_reference, bool)
                or not isinstance(vertex_reference, int)
                or not 0 <= vertex_reference < len(model.vertices)
            ):
                add_diagnostic(
                    "vertex_reference",
                    "vertex reference is outside the model",
                    f"{path}.vertex_ref",
                )
            try:
                mode = WeightMode(values.get("weight_mode"))
                if mode is WeightMode.QDEF and model.header.version < 2.1:
                    raise ValueError("QDEF requires PMX 2.1")
                expected_weights = {
                    WeightMode.BDEF1: 1,
                    WeightMode.BDEF2: 2,
                    WeightMode.BDEF4: 4,
                    WeightMode.SDEF: 2,
                    WeightMode.QDEF: 4,
                }[mode]
                weights = values.get("weights", ())
                if (
                    not isinstance(weights, Sequence)
                    or isinstance(weights, (str, bytes))
                    or len(weights) != expected_weights
                ):
                    raise ValueError(
                        f"{mode.name} requires exactly {expected_weights} weight records"
                    )
                for pair_index, pair in enumerate(weights):
                    if (
                        not isinstance(pair, Sequence)
                        or isinstance(pair, (str, bytes))
                        or len(pair) != 2
                    ):
                        raise ValueError("weight item must contain bone and value")
                    bone_reference = pair[0]
                    if isinstance(bone_reference, ExistingIndex):
                        bone_reference = bone_reference.index
                    if isinstance(bone_reference, str):
                        if bone_reference not in bone_ids:
                            add_diagnostic(
                                "unresolved_reference",
                                f"unknown bone stable_id {bone_reference!r}",
                                f"{path}.weights[{pair_index}]",
                            )
                    elif (
                        isinstance(bone_reference, bool)
                        or not isinstance(bone_reference, int)
                        or (
                            bone_reference != -1
                            and not 0 <= bone_reference < len(model.bones)
                        )
                    ):
                        add_diagnostic(
                            "bone_reference",
                            "weight bone is outside the model/component",
                            f"{path}.weights[{pair_index}]",
                        )
                    if (
                        isinstance(pair[1], bool)
                        or not isinstance(pair[1], (int, float))
                        or not math.isfinite(float(pair[1]))
                    ):
                        add_diagnostic(
                            "invalid_weight",
                            "weight value must be finite",
                            f"{path}.weights[{pair_index}]",
                        )
            except (TypeError, ValueError, KeyError) as exc:
                add_diagnostic("invalid_weight", str(exc), f"{path}.weight_mode")

        policy = dict(component.validation_policy or {})
        try:
            max_items = int(policy["max_items"]) if "max_items" in policy else None
            if (
                max_items is not None
                and len(body_descriptors)
                + len(joint_descriptors)
                + len(bone_descriptors)
                + len(weight_descriptors)
                > max_items
            ):
                add_diagnostic(
                    "component_limit",
                    "component exceeds validation max_items",
                    "component",
                )
        except (TypeError, ValueError):
            add_diagnostic(
                "component_limit",
                "validation max_items must be an integer",
                "component.validation_policy.max_items",
            )
        if limits is not None and isinstance(limits, PmxInspectionLimits):
            if (
                len(body_descriptors)
                + len(joint_descriptors)
                + len(bone_descriptors)
                + len(weight_descriptors)
                > limits.max_items
            ):
                add_diagnostic(
                    "component_limit",
                    "component exceeds inspection max_items",
                    "component",
                )
        collision = dict(component.collision_policy or {})
        allowed = collision.get("allowed_groups", collision.get("collision_groups"))
        if allowed is not None:
            try:
                allowed_set = {
                    _require_int_range(value, "collision_policy.allowed_groups", 0, 15)
                    for value in allowed
                }
            except (PmxTransactionError, TypeError):
                add_diagnostic(
                    "collision_policy",
                    "allowed_groups must contain values in 0..15",
                    "component.collision_policy",
                )
            else:
                for index, descriptor in enumerate(body_descriptors):
                    values = values_for(descriptor)
                    if (
                        values is not None
                        and values.get("collision_group", 0) not in allowed_set
                    ):
                        add_diagnostic(
                            "collision_policy",
                            "body collision_group is not allowed",
                            f"component.bodies[{index}].collision_group",
                        )
        if body_ids - referenced_body_ids and not policy.get("allow_orphans", False):
            add_diagnostic(
                "orphan_rigid_body",
                "component contains a body not referenced by a Joint",
                "component.rigid_bodies",
            )
        return tuple(diagnostics)

    connected: set[int] = set()
    for joint_index in joint_indices:
        joint = model.joints[joint_index]
        if model.header.version < 2.1 and joint.joint_type is not JointType.SPRING6DOF:
            diagnostics.append(
                PmxDiagnostic(
                    "error",
                    "unsupported_joint_type",
                    "PMX 2.0 components require Spring 6DOF",
                    f"joints[{joint_index}].joint_type",
                    action_required=True,
                )
            )
        for field_name in ("rigidbody1_index", "rigidbody2_index"):
            value = getattr(joint, field_name)
            if value != -1:
                connected.add(value)
                if not 0 <= value < len(model.rigidbodies):
                    diagnostics.append(
                        PmxDiagnostic(
                            "error",
                            "rigid_body_reference",
                            f"{field_name}={value} is outside the model",
                            f"joints[{joint_index}].{field_name}",
                            action_required=True,
                        )
                    )
        for axis, (lower, upper) in enumerate(
            zip(joint.position_min, joint.position_max)
        ):
            if lower > upper:
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "inverted_limit",
                        "position minimum exceeds maximum",
                        f"joints[{joint_index}].position_limits[{axis}]",
                        action_required=True,
                    )
                )
        for axis, (lower, upper) in enumerate(
            zip(joint.rotation_min, joint.rotation_max)
        ):
            if lower > upper:
                diagnostics.append(
                    PmxDiagnostic(
                        "error",
                        "inverted_limit",
                        "rotation minimum exceeds maximum",
                        f"joints[{joint_index}].rotation_limits[{axis}]",
                        action_required=True,
                    )
                )

    if body_indices - connected:
        diagnostics.append(
            PmxDiagnostic(
                "error",
                "orphan_rigid_body",
                "component contains a rigid body not connected to a Joint",
                "component.rigid_bodies",
                action_required=True,
            )
        )
    if limits is not None and isinstance(limits, PmxInspectionLimits):
        if len(body_indices) + len(joint_indices) > limits.max_items:
            diagnostics.append(
                PmxDiagnostic(
                    "error",
                    "component_limit",
                    "component exceeds inspection max_items",
                    "component",
                    action_required=True,
                )
            )
    return tuple(diagnostics)


__all__ = [
    "ExistingIndex",
    "PmxExistingIndex",
    "TemporaryRef",
    "PmxTemporaryRef",
    "AddedRigidBodyRef",
    "AddedBoneRef",
    "AddedJointRef",
    "PhysicsBodySpec",
    "PhysicsJointSpec",
    "PhysicsBoneRequest",
    "PhysicsWeightOperation",
    "PhysicsComponentSpec",
    "PhysicsComponentResult",
    "PmxIndexMap",
    "PmxEditTransaction",
    "PmxTransactionResult",
    "validate_physics_component",
    "edit_pmx",
]
