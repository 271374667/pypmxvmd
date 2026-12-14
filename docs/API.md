# PyPMXVMD API Documentation

PyPMXVMD is a Python library for parsing and modifying MikuMikuDance (MMD) files.

**Version**: 2.12.0
**Python**: >= 3.11, < 3.16 (CPython 3.11–3.15)
**Acceleration**: Optional Cython fast paths for parsing, binary I/O and IK evaluation with automatic Python fallback.

---

## Table of Contents

- [Quick Start](#quick-start)
- [Top-Level API](#top-level-api)
  - [Binary Files](#binary-files)
  - [VMD documents and editing](#vmd-documents-and-editing)
  - [PMX pose evaluation and VMD binding](#pmx-pose-evaluation-and-vmd-binding)
  - [VMD timeline and sampling](#vmd-timeline-and-sampling)
  - [Expression profiles and facial control](#expression-profiles-and-facial-control)
  - [Text Files](#text-files)
- [Data Models](#data-models)
  - [VMD Models](#vmd-models)
  - [PMX Models](#pmx-models)
  - [VPD Models](#vpd-models)
- [Parsers](#parsers)
- [Enums](#enums)
- [Examples](#examples)
- [Error Handling](#error-handling)
- [Compatibility](#compatibility)
- [License](#license)

---

## Quick Start

### Install

```bash
# Core parser/writer only
pip install pypmxvmd

# Include surface fitting and other numeric features
pip install "pypmxvmd[all]"

uv add pypmxvmd
```

### Basic Usage

```python
import pypmxvmd

# Auto-detect file type and load
motion = pypmxvmd.load("motion.vmd")

# Save
pypmxvmd.save(motion, "output.vmd")
```

---

## Top-Level API

PyPMXVMD provides concise top-level helpers for loading and saving files.

### Binary Files

#### `pypmxvmd.load(file_path, more_info=False, *, mode=None, implementation="auto", strict_eof=None, track_spans=False)`

Auto-detect the file type and load it.

**Args**:
- `file_path` (str | Path): File path
- `more_info` (bool): Whether to print detailed parsing info
- `mode`, `implementation`, `strict_eof`, `track_spans`: PMX-only options

**Returns**: `VmdMotion` | `PmxModel` | `PmxParseResult` | `VpdPose`

**Raises**: `ValueError` - Unsupported file type

```python
data = pypmxvmd.load("motion.vmd")
```

---

#### `pypmxvmd.save(data, file_path, *, mode=None)`

Auto-detect the data type and save it.

**Args**:
- `data`: `VmdMotion` | `PmxModel` | `VpdPose`
- `file_path` (str | Path): Output path
- `mode`: PMX-only output mode; defaults to `canonical`

```python
pypmxvmd.save(model, "output.pmx")
```

---

#### `pypmxvmd.load_vmd(file_path, more_info=False) -> VmdMotion`

Load a VMD motion file.

---

#### `pypmxvmd.save_vmd(motion, file_path)`

Save a VMD motion file.

---

### VMD documents and editing

`load_vmd_document(source, *, options=None)` and `parse_vmd_document(data, *, options=None)`
scan VMD 0002 and retain the source bytes, SHA-256, model-name field, diagnostics, and byte
ranges. `document.section(VmdSection.MORPH)` returns a half-open range including the count.
`document.read_section_bytes(kind)` returns `None` for an absent segment. The `read_*_frames()`
methods decode just the requested segment. The raw Bone and Camera types expose xyzw plus the
64-byte interpolation block, and radians plus the 24-byte interpolation block, respectively.

`VmdReadOptions` can explicitly allow missing trailing segments at a complete boundary after
Morph or preserve an opaque suffix after IK. The semantic `load_vmd()` and `save_vmd()` support
VMD 1 and VMD 0002. Binary names use cp932. When an older file cuts off the last double-byte
character at the fixed-width name boundary, the semantic reader warns and returns the decodable
prefix. The document preserves the complete raw field. The writer rejects embedded NUL,
unrepresentable characters, and excess byte length.

```python
from pypmxvmd import apply_vmd_edit, load_vmd_document
from pypmxvmd.common.models.vmd import VmdMorphFrame

document = load_vmd_document("dance.vmd")
plan = document.edit().set_morph_keys(
    [VmdMorphFrame("あ", 60, 0.8)], mode="upsert"
).plan()
preview = plan.to_bytes()
result = apply_vmd_edit(plan, "dance-edited.vmd")
```

Use `rename_model()`, `replace_morph_frames()`, `replace_morph_tracks()`, or
`delete_morph_keys(MorphKeySelection.from_keys(...))` to select the desired edit.
`MorphKeySelection.from_tracks(names, start_frame, end_frame)` selects a half-open range.
Exact operations reject duplicate source keys. A range deletion removes all matching records.
`set_bone_transforms()` applies only the specified position or rotation fields. Other segments
can be replaced with typed keys or copied directly using `replace_sections_from(donor, sections)`.
Publishing verifies the input hashes and requires a new destination on a filesystem that supports
hard links. Unselected source bytes, including Bone interpolation and physics markers, are
copied directly. `replace_vmd_morphs(source, frames, output, model_name=None)` replaces the whole
Morph segment.

### PMX pose evaluation and VMD binding

Since 2.9.0 the library exposes read-only, index-based pose evaluation, implemented in
`pypmxvmd/common/kinematics/`. Compile the skeleton and bind the motion once, then query
integer frames or subframes in any order.

```python
from pypmxvmd import (
    PmxPoseEvaluator, PmxSkeleton, VmdCameraSampler, VmdPoseBinding,
    load_pmx, load_vmd_document,
)

skeleton = PmxSkeleton.compile(load_pmx("model.pmx"))
motion = load_vmd_document("motion.vmd")
binding = VmdPoseBinding.bind(skeleton, motion)
result = PmxPoseEvaluator(skeleton).evaluate(binding.sample(12.5), bone_indices=(0, 4))
root = result.bone(0).model_transform
camera = VmdCameraSampler(motion).sample(12.5)
```

`PmxPoseInput` also accepts manual bone deltas, morph weights, and IK switches.
The evaluator returns effective local, model, and optional scene transforms in native
PMX coordinates with xyzw quaternions. It evaluates FK, append transforms, fixed-axis
twist, Bone and Group Morphs, and constrained CCD IK. Inspect `ik_results` for
convergence, residuals, switch sources, and stop reasons.
When the native IK extension is available, the full CCD loop and the whole-skeleton FK/IK
cascade run in C, and only the requested bones are materialized back into Python objects.
If the extension is unavailable or a solve fails, the evaluator restores that chain's state
and retries with the Python solver. On the bundled benchmark scenarios a single Windows
machine measured roughly 18x-26x end-to-end and around 30x IK kernel speedup; treat those
numbers as local trends, not as a cross-platform guarantee.
Since 2.12.0, the resident native FK path is selected per query when the dependency closure
contains no external-parent, post-physics, or invalid fixed-axis bones; matching closures
keep the Python fallback and diagnostics. VMD bone frames and names are cached after first
decode, PMX vertex/morph reads are streamlined, and `PmxEyeAim` reuses cached static
constraints and aim bases. These are internal optimizations with no public API change.

`skeleton.dependencies(indices)` returns prerequisites, affected bones, IK controllers,
and morphs. `skeleton.name_indices(name)` and `skeleton.morph_name_indices(name)` resolve
original PMX names, and `skeleton.bone(index).local_basis()` exposes the editing axes as an
orthonormal basis. Manual and VMD input share the same native coordinate space.

`binding.report` identifies unresolved names, encoding conflicts, and duplicate
keys. Provide explicit mappings in `VmdPoseBindingOptions` to resolve aliases or
ambiguous model names. VMD binding enables IK by default when no switch applies.
Use `ik_before_first="first_key"` for backward hold and `bone_curve="left"` for
left-key Bézier curves. The visibility flag is sampled independently.

`PmxPoseOptions` selects the `before_physics` or `after_physics` phase and accepts a scene
root transform, external parent transforms keyed by PMX external parent ID, and post-physics
model transforms keyed by bone index. Unavailable dependencies are reported on affected
bones. Physics is solved by the caller; the evaluator receives the results.

`PmxMorphDependencies(skeleton).query(indices)` expands Group paths with accumulated weights
and reports shared morphs or bones. Flip and Impulse limitations appear as diagnostics.

`VmdCameraSampler` works with embedded or standalone camera tracks. It exposes
position, focus, orientation, projection mode and field of view, with optional
time mapping and a scene transform. Adjacent keys cut by default. Use the VMD
edit transaction to write exact track, key, or field edits.

`PmxEyeAim(skeleton).calculate(pose, eye_index, target)` uses the evaluated eye and parent
at the same frame. It returns a local animation rotation with yaw and pitch limits for
`MorphController.eyes.set_rotation`.

The morph and gaze queries reuse the compiled snapshot and never write to the model:

```python
from pypmxvmd import PmxEyeAim, PmxMorphDependencies, PmxPoseEvaluator

full = PmxPoseEvaluator(skeleton).evaluate(binding.sample(12.5))
morph_report = PmxMorphDependencies(skeleton).query([3])
gaze = PmxEyeAim(skeleton).calculate(full, 12, camera.position)
```

### VMD timeline and sampling

`VmdSelection` specifies segments, exact track names and a half-open frame interval.
`index_vmd_tracks()`, `select_vmd_frames()`, `shift_vmd_frames()`, and
`clip_vmd(motion, start_frame, end_frame, rebase=True)` work with semantic actions.
`remap_vmd_tracks()` selects the Bone, Morph, or IK name domain. `merge_vmd_tracks()` supports
key overlays and whole-track replacement. `retime_vmd()` accepts an explicit frame mapping and
rounding mode. `VmdSampler(document).sample(source_frame, output_frame=...)` evaluates the raw
records using each segment's interpolation rules. `resample({output_frame: source_time, ...})`
bakes explicit samples into a new document.

### Expression profiles and facial control

`get_expression_profile("tda_miku_v4x@1.00")` loads the 69 built-in Tda controls.
`expression_profile_from_pmx(source)` lists all controls and their original names, display
locations and references. Use `ExpressionPreset` to name a `MorphPose`,
`compose_morph_poses()` to combine poses, and `morph_pose_keys()` to generate keys, including
explicit zero releases. `save_expression_profile()` and `load_expression_profile()` preserve
versioned profiles. `resolve_expression_pose()` reports exact, mapped, approximate and omitted
components. Approximation and omission are enabled explicitly with `ExpressionFallbackPolicy`.

```python
from pypmxvmd import BlinkTiming, MorphController, apply_vmd_edit, load_vmd_document

face = MorphController.from_pmx("Tda式初音ミクV4X_Ver1.00.pmx")
face.look_at((0.8, 0.1, -4.0), frame=30)
face.blink(40, timing=BlinkTiming(2, 1, 3))
face.set_expression("笑い", frame=45, strength=0.8)
face.set_mouth_open(0.4, frame=46).close_mouth(frame=51)
plan = face.plan(load_vmd_document("dance.vmd"))
apply_vmd_edit(plan.require_edit_plan(), "dance-face.vmd")
```

For a different model, supply an explicit `MorphRigProfile` for the controls it exposes.
The `eyes`, `expressions` and `mouth` controllers share the plan, and `MorphControlPolicy` can
protect existing tracks or permit partial publication. Model and world gaze inputs require a
matching `GazeReferencePose`. The model path is hash-checked again during publication.

#### `MorphController`

`MorphController` binds one strictly parsed PMX to a single request set. Gaze, eyelids,
expressions and mouth shapes are queued on the same instance and finally summarized into one
reviewable `MorphControlPlan`.

```python
MorphController.from_pmx(
    source: PmxModel | PmxDocument | str | Path,
    *,
    rig: MorphRigProfile | None = None,
    expressions: ExpressionProfile | None = None,
) -> MorphController
```

- Passing a path keeps the source path and SHA-256 so the PMX is re-verified before publication.
- When `rig` is omitted, a source whose digest matches the built-in Tda V4X Ver1.00 uses
  `MorphRigProfile.tda_v4x()`; any other model gets an empty profile that only exposes the
  capabilities declared by that PMX.
- When `expressions` is omitted, the Tda match uses the built-in 69-entry catalog, otherwise
  `PmxExpressionProfile.from_pmx()` extracts a catalog from the target PMX.

All high-level methods return `self` and can be chained:

| Method | Key arguments | Written output |
| --- | --- | --- |
| `look_at(target, *, frame, space="head_local", reference_pose=None)` | Target point and space | Rotation keys on calibrated eye bones |
| `blink(start_frame, *, timing, side="both")` | `BlinkTiming`, `left`/`right`/`both` | Per-frame eyelid morph weights (close, hold, open) |
| `set_expression(name, *, frame, strength=1.0)` | Original name, unique lookup name or preset | One or more expression morph tracks |
| `set_mouth_open(amount, *, frame)` | `0..1` opening | Bound mouth-open morph |
| `close_mouth(*, frame)` | — | Zero keys on the mouth-open track plus the optional closed-lip pose |
| `set_pose(pose, *, frame)` | `MorphControlPose` | Dispatches fields to the methods above |
| `plan(source=None, *, model_name=None, policy=None)` | Base VMD, model name, policy | `MorphControlPlan` |

#### `EyeController`

Available as `morph.eyes`; it shares the same request set as the high-level methods.

| Method | Description |
| --- | --- |
| `set_lid_closure(*, frame, left=None, right=None)` | Independent `0..1` closure per side, `None` leaves that side untouched; equal values use the both-eyes morph when bound |
| `blink(start_frame, *, timing, side="both")` | Equivalent to the high-level `blink` |
| `set_rotation(bone_name, rotation_xyzw, *, frame)` | Exact local quaternion on a calibrated eye bone; registers `rotation_unbound` when the bone is not rotatable |
| `set_offset(bone_name, offset, *, frame)` | Local translation only when the binding allows it, otherwise `translation_unbound` |
| `look_at(...)` | Equivalent to the high-level `look_at` |

Gaze space rules:

- `head_local` (default) is solved directly in head-local space;
- `model` and `world` require a `GazeReferencePose` with the same frame and space, otherwise a
  `gaze_reference` capability gap is recorded;
- if both-eye control bones and single-eye bones are bound, one shared gaze request is rejected
  with `gaze_inheritance` instead of applying the same rotation twice.

#### `ExpressionController`

Available as `morph.expressions`.

| Method | Description |
| --- | --- |
| `set_named(name, *, frame, strength=1.0)` | Matches a preset name first, then a catalog original or unique lookup name |
| `set_pose(pose, *, frame)` | Requests a multi-track `MorphPose` directly |
| `set_morph_key(name, weight, *, frame)` | Writes a single track for one original name |
| `delete_keys(selection)` | Requests deletion of source VMD keys selected by `MorphKeySelection` |

Unbindable names register `expression_unavailable` instead of being skipped silently.

#### `MouthController`

Available as `morph.mouth`.

| Method | Description |
| --- | --- |
| `set_open(amount, *, frame)` | `0..1` opening scaled by the bound pose |
| `close(*, frame)` | Writes `0.0` to the mouth-open track and the closed-lip pose when bound |
| `set_viseme(viseme, *, frame, strength=1.0)` | Uses the bound mouth shape for an application-provided identifier |
| `set_morph_key(name, weight, *, frame)` | Writes a named mouth morph key |

Missing bindings register `mouth_open_unbound`, `mouth_close_unbound` or `viseme_unbound`.

#### `MorphControlPose`

Input to `set_pose()` for submitting several facial intents on one frame; `None` fields leave
that part untouched.

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `gaze_target` | `Vec3 \| None` | `None` | Gaze target point |
| `gaze_space` | `GazeSpace` | `"head_local"` | Target point space |
| `reference_pose` | `GazeReferencePose \| None` | `None` | Reference pose required outside head-local space |
| `left_lid` / `right_lid` | `float \| None` | `None` | Per-side eyelid closure |
| `expression` | `str \| MorphPose \| None` | `None` | Expression name or pose |
| `expression_strength` | `float` | `1.0` | Expression scale |
| `mouth_open` | `float \| None` | `None` | Mouth opening |
| `viseme` | `str \| None` | `None` | Mouth shape identifier |
| `viseme_strength` | `float` | `1.0` | Mouth shape scale |

#### `MorphControlPlan` and `MorphControlPolicy`

`plan()` returns an immutable plan:

| Field | Type | Meaning |
| --- | --- | --- |
| `capabilities` | `MorphControlCapabilities` | Writable morph names, rotatable/translatable eye bones, bone candidates, inheritance and issues |
| `bindings` | `tuple[MorphControlBinding, ...]` | `(section, name, frame, fields, source)` for every request |
| `diagnostics` | `tuple[MorphControlDiagnostic, ...]` | `code` / `detail` / `required`; a required gap makes the plan unpublishable |
| `edit_plan` | `VmdEditPlan \| None` | Validated VMD edit plan |

- `publishable` reports whether `edit_plan` exists;
- `require_edit_plan()` raises `ExpressionError` with every required diagnostic when the plan is
  unpublishable;
- common diagnostic codes include `pmx_stale`, `gaze_unbound`, `gaze_calibration` and `lid_unbound`.

`MorphControlPolicy` controls conflicts and protection:

| Field | Type | Default | Meaning |
| --- | --- | --- | --- |
| `expression` | `ExpressionFallbackPolicy` | strict | Approximation and omission rules for expression resolution |
| `bone_conflict` | `"error" \| "replace"` | `"error"` | Conflict handling for the same bone and frame |
| `protected_morph_tracks` | `frozenset[str]` | empty | Morph tracks that must not be overwritten |
| `protected_bone_tracks` | `frozenset[str]` | empty | Bone tracks that must not be overwritten |
| `allow_partial` | `bool` | `False` | Whether a partial result may be published when required capabilities are missing |

#### Binding profiles

```python
MorphRigProfile(
    head_bone=None, eye_bones=(), gaze_bones=(),
    left_lid=None, right_lid=None, both_lids=None,
    mouth_open=None, mouth_closed=None, visemes=(), source_sha256=None,
)
MorphRigProfile.tda_v4x()
EyeBoneBinding(bone_name, side, forward=(0, 0, -1), center=None,
               basis_xyzw=(0, 0, 0, 1), max_angle_degrees=60.0, allow_translation=False)
GazeReferencePose(frame, space, head_position=(0, 0, 0),
                  head_rotation_xyzw=(0, 0, 0, 1), inherited_rotations=())
BlinkTiming(close_frames, hold_frames, open_frames)
```

- `GazeSpace` is `head_local` / `model` / `world`; `EyeSide` is `left` / `right` / `both`.
- `BlinkTiming` requires at least one closing and one opening frame, with a non-negative hold.
- `source_sha256` binds a profile to one model version and prevents automatic reuse elsewhere.
- `EyeBoneBinding.max_angle_degrees` must be within `(0, 180]`; `forward` and `basis_xyzw` are
  normalized on construction.

**Publication check**: `plan()` re-reads the catalog fingerprint and bone bindings of the source
PMX. A replaced model or changed catalog records `pmx_stale` and makes the plan unpublishable.
Publication still uses `apply_vmd_edit(plan.require_edit_plan(), new_path)` and never overwrites
the input file.

#### `pypmxvmd.load_pmx(file_path, more_info=False, *, mode="strict", implementation="auto", strict_eof=None, track_spans=False)`

`mode="strict"` returns a complete `PmxModel` and always requires exact EOF.
`mode="partial"` returns `PmxParseResult`; set `strict_eof=True` if the caller
wants a result object only when it is complete. `implementation` accepts `auto`,
`python`, `fast`, or `cython`. `mode="document"` or `track_spans=True` returns a
source-backed `PmxDocument`; partial span tracking populates
`PmxParseResult.field_spans`.

PMX 2.0 is parsed through Spring 6DOF Joint. PMX 2.1 additionally supports QDEF,
Flip/Impulse Morph, all six Joint types, and the complete Soft Body record through
Anchor and Pin collections. Unknown enum values, invalid counts/references,
truncation, and trailing bytes fail closed.

```python
model = pypmxvmd.load_pmx("model.pmx")
result = pypmxvmd.load_pmx("model.pmx", mode="partial")
document = pypmxvmd.load_pmx("model.pmx", mode="document")
print(result.report.missing_sections)
```

---

#### `detect_material_vertex_limit_issues()` / `repair_material_vertex_limits()`

`detect_material_vertex_limit_issues(model_or_path, vertex_limit=65535)` counts
unique vertices in every contiguous PMX Material face range and returns an
immutable `MaterialVertexLimitReport`. It detects batches that overflow the
16-bit local submesh indices used by some game renderers.

`repair_material_vertex_limits(source_path, output_path, vertex_limit=65535,
batch_target=60000)` greedily splits oversized Materials without reordering
triangles. It preserves vertices, face order, UVs, weights, bones, and textures,
copies the source Material properties, and remaps Material Morph and Soft Body
Material references. The source is SHA-256 guarded and the output must be a new
non-existing `.pmx` path. The canonical output is strict-reparsed and checked
again before success is returned.

```python
report = pypmxvmd.detect_material_vertex_limit_issues("character.pmx")
for issue in report.issues:
    print(issue.name_jp, issue.unique_vertex_count, issue.overflow_count)

if report.has_issues:
    result = pypmxvmd.repair_material_vertex_limits(
        "character.pmx",
        "character_game_compatible.pmx",
    )
    assert not result.after.has_issues
```

---

#### `pypmxvmd.load_pmx_partial(file_path, more_info=False, implementation="auto", *, track_spans=False) -> PmxParseResult`

Explicitly load with `python`, `fast`, or `cython`. The result contains `model`
and an immutable `report` with loaded and missing sections, section byte spans,
final offset, file size and trailing byte count. Supported PMX 2.0/2.1 files can
both report `is_complete=True`. `auto` uses the bounds-checked Python Cursor.
Until the native ABI is completed, explicit `cython` returns the Cursor's
canonical semantic model; PMX 2.1 does not enter the incomplete native parser.
This legacy-compatible
helper is equivalent to `load_pmx(..., mode="partial")`. With
`track_spans=True`, `field_spans` contains the registered fixed-width fields and
`record_spans` contains exact existing Vertex, Face, Material, Bone, Morph,
Display Frame, Rigid Body, and Joint record ranges.

---

#### `pypmxvmd.load_pmx_document(file_path, more_info=False, *, implementation="auto", track_spans=True) -> PmxDocument`

Strict-load an immutable source snapshot, canonical model, parse report, section
evidence, fixed-width field spans, and exact existing Vertex/Face/Material/Bone/
Morph/Display Frame/Rigid Body/Joint record spans. The first
lossless stage registers selected directly mapped numeric, enum, index, flags, and
vector fields in existing Material, Bone, Rigid Body, and Joint records. Their
record spans support the W11a-W11d transactions; the additional record spans are
used as W12 source evidence. Soft Body records are not registered for editing.

```python
document = pypmxvmd.load_pmx_document("model.pmx")
span = document.span_for("bones[0].deform_layer")
consumer_span = document.field_span("bones", 0, "deform_layer")
document.model.bones[0].deform_layer = 2
pypmxvmd.save_pmx(document, "patched.pmx", mode="lossless_patch")
```

`field_span(section, index, field)` is the consumer-oriented locator used during
legacy migration. It returns a `PmxFieldSpan` with byte offset/size, section,
record index, field name, source SHA-256, and the exact little-endian encoding.
Unknown or variable-width fields raise `PmxPatchError`; the method never guesses
an offset.

`semantic_patch(before_model, after_model, operation_id=None)` returns JSON-safe
`SemanticPatch` entries for every changed model field. Passing a `PmxDocument` as
the before value enables lossless support only when its registered span matches
the source bytes; model-only comparisons and collection changes are marked
canonical-only. `old_value`, `new_value`, `canonical_reason`, and the optional
operation ID are intended for cross-project migration reports.

Lossless writing checks the model, exact `before` bytes, source bounds, fixed
length, non-overlap and registered field type before writing. It then strict-
reparses the patched bytes and compares the entire semantic model. A no-op write
returns the exact original bytes. Unsupported edits raise `PmxPatchError` before
the target is created or replaced.

#### W10 legacy fixed-width patch bridge

`LegacyPatchRecord` is a JSON-safe description of a same-length patch emitted
by an older PMX tool. The bridge also accepts a dependency-free object with a
`to_dict()` method, including the current PmxPhysicsRebuilder `PatchRecord`.
`adapt_legacy_patches()` maps records only to exact
registered `PmxDocument` spans; the default allowlist is
`bones[*].parent_index` for PMX 2.0, which covers the initial arm-IK parent
compatibility migration. It does not import the legacy tool's runtime and
rejects unknown offsets, mismatched `before` bytes, variable lengths, overlaps,
non-allowlisted fields, and PMX 2.1 input.

For a staged migration, edit the document model first, then compare both write
paths:

```python
document = pypmxvmd.load_pmx_document("model.pmx")
document.model.bones[12].parent_index = 6
legacy = pypmxvmd.make_legacy_bone_parent_patch(document, 12, 6)
audit = pypmxvmd.dual_write_legacy_patches(document, [legacy])
assert audit.outputs_match
```

`dual_write_legacy_patches()` returns patch metadata and source/output SHA-256
digests. A mismatch between raw legacy patching and
`PmxDocument.encode_lossless()` raises `PmxPatchError`; no target file is
created by this in-memory comparison.

For an integration that still owns a separate semantic model,
`verify_legacy_patch_engines()` compares the raw legacy algorithm with the
registered document patch engine without requiring a mirrored edit to
`document.model`. `write_legacy_patches()` then provides the staged writer
switch:

```python
document = pypmxvmd.load_pmx_document("model.pmx")
result = pypmxvmd.write_legacy_patches(
    document,
    rebuilder_patch_records,  # mappings or PatchRecord.to_dict() providers
    "model-repaired.pmx",
    mode="dual",              # legacy -> dual -> document
)
```

- `legacy` applies the validated old fixed-width algorithm and strict-reparses
  its output.
- `dual` (the default) requires byte-for-byte agreement with the document
  engine, then atomically writes the document-engine result.
- `document` is the single-write cutover and does not invoke the raw legacy
  algorithm.

Every mode rejects the source path. Existing outputs are also rejected unless
`overwrite=True`; failures occur before atomic replacement. Keep `legacy` as
the rollback setting for at least one consumer release. The initial release
still accepts only PMX 2.0 Bone parent fields; vertex weights, variable-length
records, PMX 2.1, and other Rebuilder patch families remain fail-closed until
their spans and semantic comparisons are separately approved.

---

#### `PmxDocument.edit_bones() -> PmxBoneEditor` / `pypmxvmd.edit_pmx_bones(document)`

Create an isolated transaction for editing existing PMX 2.0 Bone records. The
editor supports variable-length Japanese/English names, position, parent,
deform layer, rotatable/translatable/visible/enabled/after-physics flags, both
tail modes, rotation/translation/local inheritance, fixed and local axes,
external parent, and complete IK target/loop/angle/link/limit data.

```python
document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_bones()
editor.set_names(0, name_en="center")
editor.set_deform_layer(0, 2)  # PMXEditor "deform hierarchy"
editor.set_tail_bone(0, 1)     # or set_tail_offset(0, [0.0, 1.0, 0.0])
editor.set_ik(
    0,
    target_index=1,
    loop_count=40,
    angle_limit=0.5,  # radians
    links=[pypmxvmd.ik_link(1)],
)
result = editor.write_file("bone-edited.pmx")
print(result.changed_record_count)
```

Conditional flags and their payloads must be changed through the paired
`set_*`/`clear_*` methods. `encode()` returns a verified `PmxBoneEditResult`
without writing; `write_file()` verifies and atomically replaces the target.
Every transaction starts from a clean `PmxDocument`, rebuilds only changed Bone
records using the source encoding and Bone index width, validates the complete
model, strict-reparses the candidate bytes, and compares all model semantics.
Bone insertion, deletion, object replacement/reordering, and global index
renumbering are outside W11a and raise `PmxBoneEditError`.

---

#### `PmxDocument.edit_rigid_bodies() -> PmxRigidBodyEditor` / `pypmxvmd.edit_pmx_rigid_bodies(document)`

Create an isolated transaction for editing existing PMX 2.0 Rigid Body records.
The editor supports variable-length Japanese/English names, Bone references
including the `-1` sentinel, all sphere/box/capsule shapes, all three physics
modes, raw collision group/mask, size/position/rotation (rotation remains in
radians), and mass/move damping/rotation damping/repulsion/friction.

```python
from pypmxvmd.common.pmx import RigidBodyShape

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_rigid_bodies()
editor.set_names(0, name_en="body")
editor.set_bone(0, -1)
editor.set_shape(0, RigidBodyShape.CAPSULE)
editor.set_collision(0, collision_group=3, collision_mask=0xFFF7)
editor.set_rotation(0, [0.0, 0.25, 0.0])  # radians
editor.set_physical_parameters(0, mass=1.5, friction=0.6)
result = editor.write_file("rigid-body-edited.pmx")
print(result.changed_record_count)
```

`encode()` returns a verified `PmxRigidBodyEditResult` without writing;
`write_file()` validates and atomically replaces the target. The transaction
uses the source encoding and Bone index width, rebuilds only changed Rigid Body
records, strict-reparses the complete output, and compares all model semantics.
Rigid Body insertion, deletion, object replacement/reordering, and global index
renumbering are outside W11b and raise `PmxRigidBodyEditError`; existing Joint
Rigid Body indices therefore retain their meaning.

---

#### `PmxDocument.edit_joints() -> PmxJointEditor` / `pypmxvmd.edit_pmx_joints(document)`

Create an isolated transaction for editing existing PMX 2.0 Spring 6DOF Joint
records. It supports variable-length Japanese/English names, the Joint type,
Rigid Body A/B references including the `-1` sentinel, position/rotation,
translation/rotation min/max limits, and translation/rotation springs. Rotation
values and rotation springs remain in the raw radians-based PMX representation.

```python
from pypmxvmd.common.pmx import JointType

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_joints()
editor.set_names(0, name_en="spring joint")
editor.set_joint_type(0, JointType.SPRING6DOF)
editor.set_rigid_body_references(0, -1, 1)
editor.set_position_limits(0, [-1.0, -2.0, -3.0], [1.0, 2.0, 3.0])
editor.set_rotation_limits(0, [-0.5, -0.25, -0.1], [0.5, 0.25, 0.1])
editor.set_rotation_spring(0, [0.2, 0.3, 0.4])
result = editor.write_file("joint-edited.pmx")
print(result.changed_record_count)
```

`encode()` returns a verified `PmxJointEditResult`; `write_file()` validates and
atomically replaces the target. The transaction uses the source encoding and
Rigid Body index width, rebuilds only changed Joint records, strict-reparses the
complete output, and compares all model semantics. Limit setters require
component-wise `minimum <= maximum`. Direct model edits are also checked, but
unchanged inverted axes already present in legacy source files are preserved so
that unrelated Joint edits remain possible. Joint insertion, deletion, object
replacement/reordering, and PMX 2.1 Joint types are outside W11c and raise
`PmxJointEditError` or the existing unsupported-feature error.

---

#### `PmxDocument.edit_materials() -> PmxMaterialEditor` / `pypmxvmd.edit_pmx_materials(document)`

Create an isolated transaction for editing existing PMX 2.0 Material records.
The editor supports variable-length Japanese/English names and comments,
diffuse RGBA, specular RGB/strength, ambient RGB, all eight draw flags, edge
RGBA/size, Texture references, Sphere references and all four modes, separate or
shared Toon layouts, and raw face-index counts.

```python
from pypmxvmd.common.pmx import SphMode

document = pypmxvmd.load_pmx_document("model.pmx")
editor = document.edit_materials()
editor.set_names(0, name_en="skin")
editor.set_diffuse_color(0, [0.8, 0.6, 0.5, 1.0])
editor.sync_ambient_from_diffuse(0)  # explicit S3 command
editor.set_draw_flags(0, double_sided=True, edge_drawing=True)
editor.set_sphere_texture(0, -1, SphMode.DISABLED)
editor.set_shared_toon(0, 0)  # built-in toon01.bmp
result = editor.write_file("material-edited.pmx")
print(result.changed_record_count)
```

`set_texture()`, `set_sphere_texture()`, `set_separate_toon()`, and
`set_shared_toon()` keep the display paths synchronized with their serialized
indices and validate `-1` sentinels/ranges. `set_face_counts()` takes the complete
Material count sequence so every value remains a non-negative multiple of three
and the total still equals the model's face-index count. Ambient color is never
implicitly synchronized; only `sync_ambient_from_diffuse()` changes it.

`encode()` returns a verified `PmxMaterialEditResult`; `write_file()` validates
and atomically replaces the target. Only changed Material records are rebuilt
using the source encoding and Texture index width, then the complete output is
strict-reparsed and semantically compared. Material/texture-table insertion,
deletion, object replacement/reordering, and global renumbering are outside W11d
and raise `PmxMaterialEditError` or a validation error.

---

#### W12 collection editors: Vertex, Face, Morph, and Display Frame

The following factories create isolated collection-level transactions:

- `PmxDocument.edit_vertices()` / `pypmxvmd.edit_pmx_vertices(document)`
- `PmxDocument.edit_faces()` / `pypmxvmd.edit_pmx_faces(document)`
- `PmxDocument.edit_morphs()` / `pypmxvmd.edit_pmx_morphs(document)`
- `PmxDocument.edit_frames()` / `pypmxvmd.edit_pmx_frames(document)`

`PmxVertexEditor` edits geometry, Additional UV values, BDEF1/BDEF2/BDEF4/SDEF/
QDEF weights, SDEF vectors, edge scale, and Bone weight indices. Vertex insert,
delete, and reorder operations remap Face, Vertex/UV Morph, and Soft Body
Anchor/Pin references; deletion also removes dependent faces/items and updates
Material face counts.

`PmxFaceEditor` edits, inserts, deletes, and reorders triangles. Insert/delete
operations keep contiguous Material face ranges and `face_count` values in sync;
`remap_vertex_indices()` applies an explicit Vertex mapping. Reordering that
would interleave Material ranges is rejected.

`PmxMorphEditor` edits names, panels, and item collections for all PMX 2.0 Morph
types plus PMX 2.1 Flip/Impulse. Morph insert/delete/reorder remaps Group/Flip and
Display Frame references and removes references to an explicitly deleted Morph.

`PmxFrameEditor` edits names, item collections, and frame collections. Bone/Morph
items are validated after every transaction; no newly special frame may appear
after the first two positions.

```python
document = pypmxvmd.load_pmx_document("model.pmx")

vertices = document.edit_vertices()
vertices.set_edge_scale(0, 1.5)
vertices.write_file("vertex-edited.pmx")

faces = document.edit_faces()
faces.append_face([0, 2, 3], material_index=0)
faces.write_file("face-edited.pmx")
```

`encode()` returns the corresponding `Pmx*EditResult`; `write_file()` validates,
strict-reparses, semantically compares, and atomically replaces the target. A
no-op returns the exact source bytes. A changed W12 transaction uses canonical
whole-model encoding so index widths can grow safely; it preserves semantics
outside the declared edit, but does not promise source-byte or source-layout
equality. Invalid scope, reference, ordering, or field changes raise the matching
`PmxVertexEditError`, `PmxFaceEditError`, `PmxMorphEditError`, or
`PmxFrameEditError`. Soft Body record editing remains unsupported.

#### `pypmxvmd.edit_pmx(source, *, output_path=None) -> PmxEditTransaction`

Create one model-level transaction for composing operations that change several
PMX collections. `source` accepts a `PmxModel`, `PmxDocument`, or a PMX path.
All edits are made on a deep copy. Normal `with` exit validates the whole model,
canonical-encodes it, strict-reparses it, and atomically writes `output_path`;
an exception rolls back and leaves the target untouched. A path source cannot be
written back to itself.

```python
from pypmxvmd.common.pmx import MorphPanel

with pypmxvmd.edit_pmx("body.pmx", output_path="skirt.pmx") as tx:
    skirt_bone = tx.add_bone(name_jp="裙骨", parent_index=0)
    tx.paint_weights([120, 121, 122], skirt_bone, 0.8)
    tx.add_vertex_morph(
        name_jp="裙摆",
        offsets={120: [0.0, 0.15, 0.0]},
        panel=MorphPanel.OTHER,
        display_frame_index=1,
    )
    tx.merge_part("clothes.pmx")

result = tx.result
assert result is not None
```

For PMX 2.0 physics assembly, transactions also provide
`add_rigid_body()`, `add_spring6dof_joint()`, and
`add_physics_component()`. The low-level append methods accept existing indexes,
transaction-local references, or stable IDs and return `AddedRigidBodyRef` /
`AddedJointRef`. Their `final_index` is populated after commit. A component uses
`PhysicsComponentSpec` with anchor/dynamic bodies, Spring 6DOF Joints, optional
bone requests and vertex-weight operations:

```python
from pypmxvmd.common.pmx import RigidBodyPhysMode

component = pypmxvmd.PhysicsComponentSpec(
    anchor_bodies=(
        pypmxvmd.PhysicsBodySpec(
            name_jp="左脚アンカー", bone=12,
            physics_mode=RigidBodyPhysMode.BONE,
            stable_id="leg:left:anchor",
        ),
    ),
    dynamic_bodies=(
        pypmxvmd.PhysicsBodySpec(
            name_jp="左脚", bone=13, stable_id="leg:left:dynamic"
        ),
    ),
    joints=(
        pypmxvmd.PhysicsJointSpec(
            rigid_body_a="leg:left:anchor",
            rigid_body_b="leg:left:dynamic",
            stable_id="leg:left:joint",
        ),
    ),
)

with pypmxvmd.edit_pmx("input.pmx", output_path="candidate.pmx") as tx:
    physics = tx.add_physics_component(
        component,
        stable_id="component:leg:left",
        region="leg",
        side="left",
        confidence="confirmed",
    )

assert tx.result.index_map.index_for("leg:left:dynamic") == 1
assert pypmxvmd.validate_physics_component(tx.result.model, physics) == ()
```

Component addition is atomic inside the open transaction: invalid finite/range
values, non-positive shape dimensions, unresolved or duplicate stable IDs,
inverted limits, collision-policy conflicts, and orphan component records restore
the transaction-local model even if the caller catches the exception. The first
formal contract is PMX 2.0 plus Spring 6DOF; unsupported PMX 2.1 Joint types are
not downgraded. `PmxTransactionResult.index_map` contains identity mappings for
pre-existing append-only records and a stable-ID-to-final-index mapping for all
new records. Canonical encoding recalculates every header index width before the
strict reparse.

Use `ExistingIndex(index)` when an integration wants to make an existing-index
reference explicit; raw integers remain accepted for compatibility.

The unified mutation methods `update_rigid_body()`, `update_joint()`,
`update_bone()`, `set_vertex_weight()`, and `update_material_texture()` reuse the
transaction's finite/range/reference checks. `update_bone()` can explicitly
replace `ik_target_index`, `ik_loop_count`, `ik_angle_limit`, and the complete
`ik_links` sequence; targets and links must be existing non-self Bones, while
empty/duplicate links and parent+IK dependency cycles fail closed. The library
executes caller-supplied IK intent and does not infer arbitrary model repairs
from topology or Rigid Bodies. `validate_physics_component()` is a structural
and numeric audit only; it does not claim Bullet or target-player runtime behavior.

`add_bone()`/`append_bone()` append a validated Bone and return its index.
`bone(index)` returns the transaction-local Bone so existing fields can be
modified inside the same `with` block. `update_bone(index, position=...)`
updates Bone coordinates with finite vec3 validation and rollback. The final
commit validates all conditional fields and references together.
`clear_self_inherit_batch(indices)` is an explicit atomic repair for legacy
bones whose rotation/translation append parent points to themselves; it clears
the append flags and parent fields for only the requested indices.
`atomic_batch()` groups several existing-record edits under one validation and
rollback boundary, which is useful for large PMX updates.
`set_weight()` accepts explicit BDEF1/BDEF2/BDEF4/SDEF/QDEF layouts; QDEF is
restricted to PMX 2.1. `paint_weights()`/`set_vertex_weights()` paint a target
bone over a vertex collection, preserving the strongest previous influence as
the complementary BDEF2 weight by default. `add_morph()` accepts a typed
`PmxMorph`; `add_vertex_morph()` is a vertex-offset convenience API and can add
the new morph to a Display Frame so PMXEditor can show it in the T panel.

`set_weight_batch([PmxWeightEdit(...)])` atomically replaces complete vertex
weights in vertex-index order. It rejects duplicate indices, invalid references,
non-finite or non-normalized weights. SDEF requires explicit C/R0/R1 vectors.
Any failure restores vertices touched by that batch while preserving earlier
valid edits in the same transaction. Commit still strictly reparses and writes
the output atomically.

`merge_part()` is atomic within the open transaction: a rejected part restores the
transaction-local model, even when the caller catches the exception. It remaps
Vertex, Texture, Material, Bone, Morph, Rigid Body, Joint,
Soft Body, Morph item, and Display Frame references. Bones are matched by
Japanese/English name; other records are appended. It returns the core applied
index mappings. Display Frames are included by default; pass `include_frames=False`
only when the part has no frames. Version upgrades, invalid references, or any
unsafe structure fail with `PmxTransactionError` instead of dropping data.

`remove_part()`/`remove_materials()` remove one or more material-defined parts, and
`replace_part()`/`replace()` apply removal followed by an atomic `merge_part()`:

```python
with pypmxvmd.edit_pmx("body.pmx", output_path="result.pmx") as tx:
    tx.replace_part(
        "new_clothes.pmx",
        material_names=["旧衣"],
        compact_vertices=True,
    )
```

PMX has no explicit part record, so the boundary is each Material's contiguous
face range. By default orphan vertices, bones, and textures are retained. With
`compact_vertices=True`, only vertices used exclusively by removed faces are
deleted and all affected references are renumbered; live Morph or Soft Body
references cause `PmxTransactionError` instead of being silently dropped. These
operations are canonical whole-model transactions, not source-byte-preserving edits.

---

#### Outfit observation, extraction, and batch variants

`analyze_part(model, selection=..., dependency_policy="closed")` is a read-only
dependency closure over Material, Face, Vertex, Bone, Morph, Display Frame,
Rigid Body, Joint, and Soft Body references. `PmxDependencyGraph.report` is
JSON-serializable. Invalid references, cycles, ambiguous roots, and depth limits
are reported in `unresolved`; they are never silently discarded. `project`
records projected references as warnings, while `explicit` requires every
dependency to be supplied by the caller.

`extract_part()` preserves material face ranges, returns source-to-part mappings
for every section, and performs a canonical writer/strict-reparse check before
returning. `bind_part_to_target()` supports explicit, Japanese-name,
English-name, and alias matching plus `PmxCoordinateTransform`; unmatched source
bones append by default, while missing explicit targets follow the `missing`
policy and fail closed when configured as `error`.

For a static garment that must cover the target body surface, call
`fit_part_to_surface(part, target, config=...)` after Morph evaluation/baking.
The function builds a normal-aware point cloud from the selected target-skin
Material vertices and triangle centroids, then moves only vertices whose signed
surface distance is below `clearance`. Garments that are already outside the
body keep their loose silhouette. `PmxSurfaceFitConfig` controls neighbour
count, smoothing passes, displacement limits, and optional name prefixes for
moving garment rigid bodies and joints with the fitted geometry. The part is
copied and the target is never mutated. Install the optional `all` extra
(`pip install "pypmxvmd[all]"`) before calling this feature; it provides
`numpy` and `scipy`.

```python
fitted = pypmxvmd.fit_part_to_surface(
    baked.model,
    target,
    config=pypmxvmd.PmxSurfaceFitConfig(
        target_material_names=("Body", "足1", "足2"),
        clearance=0.035,
        rigid_body_name_prefixes=("Shirt_", "P3-Tag"),
    ),
)
```

The report's `inside_surface_before/after` counts vertices actually inside the
point-cloud surface. `below_clearance_before/after` also includes vertices
that are outside but closer than the requested garment allowance.

For isolated batch output use `PmxVariantBuilder`:

```python
builder = pypmxvmd.PmxVariantBuilder(
    target="body_target.pmx",
    source="clothing_source.pmx",
    selection=pypmxvmd.PmxPartSelection(material_names=("上衣",)),
    surface_fit=pypmxvmd.PmxSurfaceFitConfig(
        target_material_names=("Body", "足1", "足2"),
        clearance=0.035,
    ),
)
builder.add_variant("p1", morph_state={"上着P2": 0.0}, output_path="p1.pmx")
result = builder.build()
```

Each variant starts from the same target snapshot. All variants are preflighted
and encoded before any output is atomically replaced; inputs cannot be
overwritten and existing outputs are protected by default. High-level PMX 2.1
Flip/Impulse Morph and Soft Body extraction/baking remain fail-closed even though
canonical PMX 2.1 I/O is available.
When `surface_fit` is supplied, each variant applies the static surface envelope
after its Morph state is baked and includes the fit diagnostics in its report.

---

#### `PmxModel.validate()` / `validate_pmx_model(model, *, limits=..., strict_eof=True)`

Validate PMX semantics without relying on `assert`. The centralized validator
checks PMX 2.0 weight layouts, conditional fields, cross-section references,
Bone parent/inherit cycles, finite numeric values, resource limits and parse
report counts/EOF. Failures raise `PmxValidationError` with stable `field`,
`expected` and `actual` attributes.

```python
from pypmxvmd.common.pmx import PmxLimits, validate_pmx_model

model.validate()  # default strict EOF when parse_report is present
validate_pmx_model(
    model,
    limits=PmxLimits(max_count=2_000_000),
    strict_eof=False,  # diagnostic partial model; report/trailing bytes remain visible
)
```

`strict_eof=False` does not mark a partial parse complete and does not discard
trailing bytes. PMX 2.1 QDEF, Flip/Impulse Morph, all Joint types, and Soft Body
records are included in the centralized semantic contract.

---

#### `pypmxvmd.save_pmx(model_or_document, file_path, *, mode="canonical")`

Validate and atomically save a canonical PMX 2.0/2.1 file. The writer covers all
version-required sections through Joint/Soft Body, selects the smallest valid
index widths, and preserves the model's texture list and index order. Invalid,
incomplete, unknown-feature, or cross-reference-invalid input fails before the
target is replaced.

Canonical output guarantees semantic round-trip stability, not source-byte or
source-layout equality. `PmxParser.write_file_partial()` remains an explicit,
lossy fixture helper and rejects collections it cannot encode.

`write_pmx()` is the equivalent explicit writer name. Pass a `PmxDocument` with
`mode="lossless_patch"` for audited fixed-field updates. `preserve_layout` remains
unsupported, and using lossless mode without a document raises
`UnsupportedPmxFeatureError`; unknown mode names raise `ValueError`. All failures
occur before replacing the target.

| Operation | Available now | Result |
|---|---|---|
| Read `strict` | Yes | Complete PMX 2.0 `PmxModel` or fail closed |
| Read `partial` | Yes | `PmxParseResult` with completeness report |
| Read `document` / spans | Yes (PMX 2.0/2.1) | `PmxDocument`, fixed fields, and eight record-span families |
| Write `canonical` | Yes | Atomic semantic PMX 2.0/2.1 output |
| Write fixed-field `lossless_patch` | Yes | Audited atomic source-byte patch |
| Edit existing Bone records | Yes (PMX 2.0) | Transactional variable-record replacement |
| Edit existing Rigid Body records | Yes (PMX 2.0) | Transactional variable-record replacement |
| Edit existing Joint records | Yes (PMX 2.0 Spring 6DOF) | Transactional variable-record replacement |
| Edit existing Material records | Yes (PMX 2.0) | Transactional variable-record replacement |
| Edit Vertex/Face/Morph/Display Frame collections | Yes | Canonical W12 transaction with reference remapping |
| Compose part/Bone/weight/Morph edits | Yes | Model-level `with` transaction and atomic canonical commit |
| Remove/replace material-defined parts | Yes | Face-range strategy with optional exclusive-vertex compaction |
| Write `preserve_layout` | No | Fail closed |

---

#### `pypmxvmd.load_vpd(file_path, more_info=False) -> VpdPose`

Load a VPD pose file.

---

#### `pypmxvmd.save_vpd(pose, file_path)`

Save a VPD pose file.

---

### Text Files

PyPMXVMD also supports structured text format for viewing and editing.

#### `pypmxvmd.load_vmd_text(file_path, more_info=False) -> VmdMotion`

Load a VMD motion from text.

---

#### `pypmxvmd.save_vmd_text(motion, file_path)`

Save a VMD motion as text.

---

#### `pypmxvmd.load_pmx_text(file_path, more_info=False) -> PmxModel`

Load a PMX model from text.

---

#### `pypmxvmd.save_pmx_text(model, file_path)`

Save a PMX model as text.

---

#### `pypmxvmd.load_vpd_text(file_path, more_info=False) -> VpdPose`

Load a VPD pose from text.

---

#### `pypmxvmd.save_vpd_text(pose, file_path)`

Save a VPD pose as text.

---

#### `pypmxvmd.load_text(file_path, more_info=False) -> VmdMotion | PmxModel | VpdPose`

Auto-detect the text format and load.

---

#### `pypmxvmd.save_text(data, file_path)`

Auto-detect the data type and save in the corresponding text format.

---

## Data Models

### VMD Models

VMD (Vocaloid Motion Data) stores motion and camera data.

#### `VmdMotion`

**Attributes**:

| Field | Type | Description |
|------|------|------|
| `header` | `VmdHeader` | File header |
| `bone_frames` | `List[VmdBoneFrame]` | Bone keyframes |
| `morph_frames` | `List[VmdMorphFrame]` | Morph keyframes |
| `camera_frames` | `List[VmdCameraFrame]` | Camera keyframes |
| `light_frames` | `List[VmdLightFrame]` | Light keyframes |
| `shadow_frames` | `List[VmdShadowFrame]` | Shadow keyframes |
| `ik_frames` | `List[VmdIkFrame]` | IK keyframes |

---

#### `VmdHeader`

| Field | Type | Description |
|------|------|------|
| `version` | `int` | VMD version (1=old, 2=new) |
| `model_name` | `str` | Model name |

---

#### `VmdBoneFrame`

| Field | Type | Description |
|------|------|------|
| `bone_name` | `str` | Bone name (max 15 bytes) |
| `frame_number` | `int` | Frame index |
| `position` | `List[float]` | Position [x, y, z] |
| `rotation` | `List[float]` | Euler rotation [x, y, z] (degrees) |
| `interpolation` | `List[int]` | Interpolation curve (16 values) |
| `physics_disabled` | `bool` | Physics flag |

---

#### `VmdMorphFrame`

| Field | Type | Description |
|------|------|------|
| `morph_name` | `str` | Morph name (max 15 bytes) |
| `frame_number` | `int` | Frame index |
| `weight` | `float` | Weight (0.0-1.0) |

---

#### `VmdCameraFrame`

| Field | Type | Description |
|------|------|------|
| `frame_number` | `int` | Frame index |
| `distance` | `float` | Distance to target |
| `position` | `List[float]` | Target position [x, y, z] |
| `rotation` | `List[float]` | Camera rotation [x, y, z] (degrees, converted from radians on read) |
| `interpolation` | `List[int]` | Interpolation curve (24 values) |
| `fov` | `int` | Field of view (1-180) |
| `perspective` | `bool` | Perspective flag |

---

#### `VmdLightFrame`

| Field | Type | Description |
|------|------|------|
| `frame_number` | `int` | Frame index |
| `color` | `List[float]` | Light color [r, g, b] |
| `position` | `List[float]` | Light position [x, y, z] |

---

#### `VmdShadowFrame`

| Field | Type | Description |
|------|------|------|
| `frame_number` | `int` | Frame index |
| `shadow_mode` | `ShadowMode` | Shadow mode |
| `distance` | `float` | Shadow distance |

---

#### `VmdIkFrame`

| Field | Type | Description |
|------|------|------|
| `frame_number` | `int` | Frame index |
| `display` | `bool` | Display flag |
| `ik_bones` | `List[VmdIkBone]` | IK bones |

---

#### `VmdIkBone`

| Field | Type | Description |
|------|------|------|
| `bone_name` | `str` | IK bone name (max 20 bytes) |
| `ik_enabled` | `bool` | IK enabled |

---

### PMX Models

PMX (Polygon Model eXtended) stores 3D model data.

The public reader populates every PMX 2.0 section through Joint and every PMX 2.1
section through Soft Body. Use `parse_report`/`is_complete` to distinguish a
complete load from an explicitly partial diagnostic result.

#### `PmxModel`

| Field | Type | Description |
|------|------|------|
| `header` | `PmxHeader` | File header |
| `vertices` | `List[PmxVertex]` | Vertices |
| `faces` | `List[List[int]]` | Face indices (triangles) |
| `textures` | `List[str]` | Texture paths |
| `materials` | `List[PmxMaterial]` | Materials |
| `bones` | `List[PmxBone]` | Bones |
| `morphs` | `List[PmxMorph]` | Morphs |
| `frames` | `List[PmxFrame]` | Display frames |
| `rigidbodies` | `List[PmxRigidBody]` | Rigid bodies |
| `joints` | `List[PmxJoint]` | Joints |
| `softbodies` | `List[PmxSoftBody]` | Soft bodies (PMX 2.1) |
| `parse_report` | `PmxParseReport | None` | Parse completeness evidence |
| `is_complete` | `bool` | Whether every required section reached EOF |
| `loaded_sections` | `frozenset[str]` | Sections actually loaded |

---

#### `PmxHeader`

| Field | Type | Description |
|------|------|------|
| `version` | `float` | PMX version (2.0 or 2.1) |
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `comment_jp` | `str` | Japanese comment |
| `comment_en` | `str` | English comment |
| `encoding` | `PmxTextEncoding` | UTF-16LE or UTF-8 layout flag |
| `additional_uv_count` | `int` | Additional UV count (0–4) |
| `*_index_size` | `int` | Six PMX index widths (1, 2 or 4 bytes) |
| `global_flags` | `bytes` | Canonical eight-byte global layout |
| `raw_global_flags` | `bytes` | Original eight bytes for audit |

---

#### `PmxVertex`

| Field | Type | Description |
|------|------|------|
| `position` | `List[float]` | Position [x, y, z] |
| `normal` | `List[float]` | Normal [x, y, z] |
| `uv` | `List[float]` | UV [u, v] |
| `additional_uvs` | `List[List[float]]` | Additional UVs |
| `weight_mode` | `WeightMode` | Weight mode |
| `weight` | `List[List]` | Weights [[bone_idx, weight], ...] |
| `sdef_c` | `List[float] \| None` | Raw SDEF C vector |
| `sdef_r0` | `List[float] \| None` | Raw SDEF R0 vector |
| `sdef_r1` | `List[float] \| None` | Raw SDEF R1 vector |
| `edge_scale` | `float` | Edge scale |

---

#### `PmxMaterial`

| Field | Type | Description |
|------|------|------|
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `diffuse_color` | `List[float]` | Diffuse [r, g, b, a] |
| `specular_color` | `List[float]` | Specular [r, g, b] |
| `specular_strength` | `float` | Specular strength |
| `ambient_color` | `List[float]` | Ambient [r, g, b] |
| `flags` | `MaterialFlags` | Material flags |
| `edge_color` | `List[float]` | Edge color [r, g, b, a] |
| `edge_size` | `float` | Edge size |
| `texture_path` | `str` | Texture path |
| `texture_index` | `int` | Raw texture table index |
| `sphere_path` | `str` | Sphere texture path |
| `sphere_texture_index` | `int` | Raw sphere texture index |
| `sphere_mode` | `SphMode` | Sphere mode |
| `toon_path` | `str` | Toon texture path |
| `toon_sharing` | `ToonSharing` | Separate or shared Toon layout |
| `toon_texture_index` | `int` | Raw texture/shared Toon index |
| `comment` | `str` | Comment |
| `face_count` | `int` | Face count |

---

#### `MaterialFlags`

| Field | Type | Description |
|------|------|------|
| `double_sided` | `bool` | Double sided |
| `ground_shadow` | `bool` | Ground shadow |
| `self_shadow_map` | `bool` | Self shadow map |
| `self_shadow` | `bool` | Self shadow |
| `edge_drawing` | `bool` | Edge drawing |
| `vertex_color` | `bool` | Vertex color |
| `point_drawing` | `bool` | Point drawing |
| `line_drawing` | `bool` | Line drawing |

---

#### `PmxBone`

| Field | Type | Description |
|------|------|------|
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `position` | `List[float]` | Position [x, y, z] |
| `parent_index` | `int` | Parent bone index (-1 for none) |
| `deform_layer` | `int` | Deform layer |
| `bone_flags` | `BoneFlags` | Bone flags |
| `tail` | `int | List[float]` | Tail (bone index or offset) |
| `tail_bone_index` | `int | None` | Typed tail target view |
| `tail_offset` | `List[float] | None` | Typed relative-tail view |
| `inherit_parent_index` | `int` | Inherit parent index |
| `inherit_ratio` | `float` | Inherit ratio |
| `fixed_axis` | `List[float]` | Fixed axis |
| `local_axis_x` | `List[float]` | Local X axis |
| `local_axis_z` | `List[float]` | Local Z axis |
| `external_parent_index` | `int` | External parent index |
| `ik_target_index` | `int` | IK target index |
| `ik_loop_count` | `int` | IK loop count |
| `ik_angle_limit` | `float` | IK angle limit |
| `ik_links` | `List[PmxBoneIkLink]` | IK links |

`BoneFlags` exposes all defined PMX 2.x bits. The `inherit_local` field represents
bit `0x0080`; `local_append` is its compatibility alias. Unknown bits remain in
the raw `value` for lossless semantic round-tripping.

---

#### `PmxMorph`

| Field | Type | Description |
|------|------|------|
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `panel` | `MorphPanel` | Panel |
| `morph_type` | `MorphType` | Morph type |
| `items` | `List` | Typed Group/Vertex/Bone/UV/Material/Flip/Impulse items |

Bone Morph rotations are stored as raw `[x, y, z, w]` quaternions. Material
Morph items retain multiply/add operation plus all diffuse, specular, ambient,
edge and texture tint factors. Flip items retain Morph index/weight; Impulse
items retain Rigid Body index, local flag, velocity, and torque.

---

#### `PmxRigidBody`

| Field | Type | Description |
|------|------|------|
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `bone_index` | `int` | Bone index |
| `group` | `int` | Collision group |
| `nocollide_groups` | `List[int]` | No-collide groups |
| `collision_group` | `int` | Raw group value (0–15) |
| `collision_mask` | `int` | Raw uint16 collision mask |
| `shape` | `RigidBodyShape` | Shape |
| `size` | `List[float]` | Size [x, y, z] |
| `position` | `List[float]` | Position [x, y, z] |
| `rotation` | `List[float]` | Rotation [x, y, z] |
| `physics_mode` | `RigidBodyPhysMode` | Physics mode |
| `mass` | `float` | Mass |
| `move_damping` | `float` | Move damping |
| `rotation_damping` | `float` | Rotation damping |
| `repulsion` | `float` | Repulsion |
| `friction` | `float` | Friction |

---

#### `PmxJoint`

| Field | Type | Description |
|------|------|------|
| `name_jp` | `str` | Japanese name |
| `name_en` | `str` | English name |
| `joint_type` | `JointType` | Joint type |
| `rigidbody1_index` | `int` | Rigid body 1 index |
| `rigidbody2_index` | `int` | Rigid body 2 index |
| `rigid_body_a_index` | `int` | Clear alias for rigid body 1 |
| `rigid_body_b_index` | `int` | Clear alias for rigid body 2 |
| `position` | `List[float]` | Position |
| `rotation` | `List[float]` | Rotation |
| `position_min` | `List[float]` | Position min |
| `position_max` | `List[float]` | Position max |
| `rotation_min` | `List[float]` | Rotation min |
| `rotation_max` | `List[float]` | Rotation max |
| `position_spring` | `List[float]` | Position spring |
| `rotation_spring` | `List[float]` | Rotation spring |

---

#### `PmxSoftBody`

PMX 2.1 Soft Body records expose names, `shape`, Material reference, collision
group/mask, `flags`, B-link distance, cluster count, mass, margin, aerodynamics
model, and typed `config`, `cluster`, `iteration`, and `material` coefficient
records. `anchors` contains `PmxSoftBodyAnchor` objects; `pin_vertex_indices`
contains unsigned Vertex references. All nested counts, enum/flag values,
finite float32 values, and Material/Rigid Body/Vertex references are validated.

---

### VPD Models

VPD (Vocaloid Pose Data) stores a single-frame pose.

#### `VpdPose`

| Field | Type | Description |
|------|------|------|
| `model_name` | `str` | Model name |
| `bone_poses` | `List[VpdBonePose]` | Bone poses |
| `morph_poses` | `List[VpdMorphPose]` | Morph poses |

---

#### `VpdBonePose`

| Field | Type | Description |
|------|------|------|
| `bone_name` | `str` | Bone name |
| `position` | `List[float]` | Position [x, y, z] |
| `rotation` | `List[float]` | Quaternion [x, y, z, w] |

---

#### `VpdMorphPose`

| Field | Type | Description |
|------|------|------|
| `morph_name` | `str` | Morph name |
| `weight` | `float` | Weight (0.0-1.0) |

---

## Parsers

Use parser classes for more control. When available, they automatically use Cython fast paths.

### `VmdParser`

```python
from pypmxvmd.common.parsers.vmd_parser import VmdParser

parser = VmdParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
motion = parser.parse_file("motion.vmd", more_info=True)
parser.write_file(motion, "output.vmd")
```

### `PmxParser`

```python
from pypmxvmd.common.parsers.pmx_parser import PmxParser

parser = PmxParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
model = parser.parse_file("model.pmx", more_info=True)
parser.write_file(model, "output.pmx")
```

### `VpdParser`

```python
from pypmxvmd.common.parsers.vpd_parser import VpdParser

parser = VpdParser(progress_callback=lambda p: print(f"{p*100:.1f}%"))
pose = parser.parse_file("pose.vpd", more_info=True)
parser.write_file(pose, "output.vpd")
```

---

## Enums

### VMD

#### `ShadowMode`

| Value | Description |
|----|------|
| `OFF` (0) | Off |
| `MODE1` (1) | Mode 1 |
| `MODE2` (2) | Mode 2 |

---

### PMX

#### `WeightMode`

| Value | Description |
|----|------|
| `BDEF1` (0) | Single bone |
| `BDEF2` (1) | Two bones |
| `BDEF4` (2) | Four bones |
| `SDEF` (3) | Sphere deformation |
| `QDEF` (4) | Quaternion deformation |

---

#### `SphMode`

| Value | Description |
|----|------|
| `DISABLED` (0) | Disabled |
| `MULTIPLY` (1) | Multiply |
| `ADDITIVE` (2) | Additive |
| `SUBTEX` (3) | Sub texture |

---

#### `MorphType`

| Value | Description |
|----|------|
| `GROUP` (0) | Group |
| `VERTEX` (1) | Vertex |
| `BONE` (2) | Bone |
| `UV` (3) | UV |
| `EXTENDED_UV1` (4) | Extended UV1 |
| `EXTENDED_UV2` (5) | Extended UV2 |
| `EXTENDED_UV3` (6) | Extended UV3 |
| `EXTENDED_UV4` (7) | Extended UV4 |
| `MATERIAL` (8) | Material |
| `FLIP` (9) | Flip |
| `IMPULSE` (10) | Impulse |

---

#### `MorphPanel`

| Value | Description |
|----|------|
| `HIDDEN` (0) | Hidden |
| `EYEBROW` (1) | Eyebrow |
| `EYE` (2) | Eye |
| `MOUTH` (3) | Mouth |
| `OTHER` (4) | Other |

---

#### `RigidBodyShape`

| Value | Description |
|----|------|
| `SPHERE` (0) | Sphere |
| `BOX` (1) | Box |
| `CAPSULE` (2) | Capsule |

---

#### `RigidBodyPhysMode`

| Value | Description |
|----|------|
| `BONE` (0) | Follow bone |
| `PHYSICS` (1) | Physics |
| `PHYSICS_BONE` (2) | Physics + follow bone |

---

#### `JointType`

| Value | Description |
|----|------|
| `SPRING6DOF` (0) | 6DOF spring |
| `SIX_DOF` (1) | 6DOF |
| `POINT_TO_POINT` (2) | Point-to-point |
| `CONE_TWIST` (3) | Cone twist |
| `SLIDER` (4) | Slider |
| `HINGE` (5) | Hinge |

---

#### `SoftBodyShape`, `SoftBodyFlags`, `SoftBodyAeroModel`

- Shapes: `TRI_MESH` (0), `ROPE` (1).
- Flags: `B_LINK` (1), `CLUSTER` (2), `LINK_CROSS` (4); other bits are rejected.
- Aerodynamics: `V_POINT` (0), `V_TWO_SIDED` (1), `V_ONE_SIDED` (2),
  `F_TWO_SIDED` (3), `F_ONE_SIDED` (4).

---

## Examples

### Example 1: Read VMD motion and inspect

```python
import pypmxvmd

motion = pypmxvmd.load_vmd("dance.vmd", more_info=True)
print(f"Version: {motion.header.version}")
print(f"Model: {motion.header.model_name}")
print(f"Bone frames: {motion.get_bone_frame_count()}")
print(f"Morph frames: {motion.get_morph_frame_count()}")

for frame in motion.bone_frames[:5]:
    print(frame.bone_name, frame.frame_number, frame.position)
```

### Example 2: Build and validate an in-memory PMX model

```python
import pypmxvmd
from pypmxvmd.common.models.pmx import PmxModel, PmxHeader, PmxVertex, PmxMaterial

model = PmxModel()
model.header = PmxHeader(version=2.0, name_jp="Triangle", name_en="Triangle")
model.vertices = [
    PmxVertex(position=[0.0, 0.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[0.0, 0.0]),
    PmxVertex(position=[1.0, 0.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[1.0, 0.0]),
    PmxVertex(position=[0.5, 1.0, 0.0], normal=[0.0, 0.0, 1.0], uv=[0.5, 1.0]),
]
model.faces = [[0, 1, 2]]
model.materials = [
    PmxMaterial(name_jp="Material", name_en="Material", diffuse_color=[0.8, 0.8, 0.8, 1.0], face_count=3)
]

model.validate()
# Complete PMX output is intentionally unavailable until the canonical writer ships.
```

### Example 3: Modify VMD motion

```python
import pypmxvmd

motion = pypmxvmd.load_vmd("original.vmd")

for frame in motion.bone_frames:
    frame.position[1] += 10.0

for frame in motion.morph_frames:
    frame.weight *= 0.5

pypmxvmd.save_vmd(motion, "modified.vmd")
```

### Example 4: Convert VPD pose to VMD motion

```python
import pypmxvmd
from pypmxvmd.common.models.vmd import VmdMotion, VmdHeader, VmdBoneFrame, VmdMorphFrame

pose = pypmxvmd.load_vpd("pose.vpd")

motion = VmdMotion()
motion.header = VmdHeader(version=2, model_name=pose.model_name)

for bone_pose in pose.bone_poses:
    frame = VmdBoneFrame(
        bone_name=bone_pose.bone_name,
        frame_number=0,
        position=bone_pose.position,
        rotation=[0.0, 0.0, 0.0]
    )
    motion.bone_frames.append(frame)

for morph_pose in pose.morph_poses:
    frame = VmdMorphFrame(
        morph_name=morph_pose.morph_name,
        frame_number=0,
        weight=morph_pose.weight
    )
    motion.morph_frames.append(frame)

pypmxvmd.save_vmd(motion, "pose_as_motion.vmd")
```

### Example 5: Validate data

```python
import pypmxvmd

model = pypmxvmd.load_pmx("model.pmx")

try:
    model.validate()
    print("Model validation passed")
except pypmxvmd.PmxValidationError as e:
    print(f"Validation failed: {e}")
```

---

## Error Handling

PyPMXVMD uses standard Python exceptions:

| Exception | Description |
|----------|------|
| `FileNotFoundError` | File not found |
| `ValueError` | Invalid format or data |
| `IncompletePmxError` | A complete PMX read was requested but mandatory sections or EOF were not reached |
| `IncompletePmxWriterError` | The explicit legacy partial PMX writer would discard unsupported sections |
| `PmxValidationError` | A semantic model field failed validation; exposes `field`, `expected` and `actual` |
| `PmxPatchError` | A lossless patch failed path/type/range/before/reparse/semantic checks |
| `PmxBoneEditError` | A transactional Bone edit violated its field, layout, reference, or collection safety contract |
| `PmxVertexEditError` | A Vertex transaction violated its field, reference-remapping, or scope contract |
| `PmxFaceEditError` | A Face transaction violated topology or Material-range constraints |
| `PmxMorphEditError` | A Morph transaction violated item, type, reference, or scope constraints |
| `PmxFrameEditError` | A Display Frame transaction violated item references or special-frame constraints |
| `PmxTransactionError` | A composed model transaction failed validation, remapping, strict reparse, or atomic commit |
| `UnsupportedPmxFeatureError` | A recognized PMX version/mode is not implemented; exposes `feature` and `available` |
| `IOError` | I/O error |

```python
import pypmxvmd

try:
    model = pypmxvmd.load_pmx("missing.pmx")
except FileNotFoundError:
    print("File not found")
except ValueError as e:
    print(f"Format error: {e}")
```

---

## Compatibility

- **VMD**: Supports v1 and v2
- **PMX**: Supports 2.0 and 2.1
- **VPD**: Supports standard VPD text format
- **Encoding**: VMD uses Shift-JIS, PMX supports UTF-16LE/UTF-8, VPD uses Shift-JIS

---

## License

MIT License
