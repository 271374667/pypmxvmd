# Changelog

All notable changes to PyPMXVMD are documented in this file.

## v2.12.0 (2026-12-14)

### Performance

- Enabled the resident native FK path when the current dependency closure excludes
  external-parent, post-physics, and invalid fixed-axis bones; closures that include
  those bones keep the Python fallback and its diagnostics
- Cached immutable VMD bone frames and decoded bone names; `VmdPoseBinding.bind()`
  now reuses the cached frames and performs a single name-conflict scan
- Reused original `VmdBoneKey` objects for same-frame samples and reduced per-frame
  pose input, rotation validation, and `VmdRecordIndex` overhead
- Cached `PmxEyeAim` bone constraints, IK blocking sets, and aim bases
- Merged PMX vertex-weight and morph fixed-width reads and streamlined PMX cursor
  unpacking and face index decoding

### Compatibility

- No public API changes: exported names, signatures, return types, and exception
  behavior remain compatible; existing calls need no migration
- The standard Python, fast Python, and Cython parser paths keep the same input,
  model, and rejection semantics
- Fixed benchmark on one Windows machine (`MMDAutoMorph` 5,378 frames, Rossi model,
  warm audio cache, serial pose evaluation): 20.284 s -> 12.626 s, with a
  byte-identical output VMD SHA-256; these are local trend measurements, not a
  cross-platform performance guarantee
- Supports CPython 3.11, 3.12, 3.13, 3.14, and 3.15 on Windows x64; the core
  package has no required third-party runtime dependencies

### Documentation

- Moved the release history from `README.md` to this `CHANGELOG.md`; `README.md`
  now links here for the complete history

## v2.11.0
- Moved the CCD IK solve loop into a native Cython kernel with no Python callbacks
- Added a resident whole-skeleton FK/IK workspace that only materializes the requested
  bones, keeping non-requested bones in C buffers
- Published benchmark tooling (`scripts/benchmark_ik.py`) and isolated wheel verification
  (`scripts/test_wheels.py`); the bundled scenarios measured roughly 18x-26x end-to-end
  and around 30x IK kernel speedup on one Windows machine
- Kept the Python fallback contract: native failures restore the chain state and retry
  with the Python solver
- No public API change; existing calls need no migration

## v2.10.0
- Added optional Cython acceleration for IK vector and quaternion calculations
- Restored the current pose state and retried with Python when an IK extension solve fails
- Included the IK extension in wheel build and distribution verification
- Expanded the supported Windows CPython wheel matrix to 3.11, 3.12, 3.13, 3.14 and 3.15
- Declared the supported runtime range as Python 3.11 through 3.15
- Kept Python 3.11.12 as the development baseline

## v2.9.0
- Added `PmxSkeleton`, an immutable PMX bone and morph snapshot with topological order,
  name lookup, IK lanes and per-index dependency closures
- Added `PmxPoseEvaluator` for read-only pose evaluation: FK, append transforms,
  fixed-axis twist, Bone/Group Morphs and constrained CCD IK with per-chain residuals
- Added `VmdPoseBinding` to map VMD bone, morph and IK tracks onto PMX indices, with
  explicit alias mappings plus diagnostics for duplicate names and encoding conflicts
- Added `VmdCameraSampler` for camera position, focus, orientation, projection and cut state
- Added `PmxEyeAim` and `PmxMorphDependencies` for gaze rotation and Group/Flip path queries
- Added `bone_curve` to `VmdSampler` so bone sampling can follow left-key Bézier handles

## v2.8.2
- `scripts/build_wheels.py` now builds each supported Python (3.11/3.12/3.13) with `uv build`
  and clears previous `outputs/01_dist` artifacts first
- Release rules require English notes and every supported wheel; builds below the minimum
  supported Python are untested and must not be published

## v2.8.1
- Added `MorphController` with eye, expression and mouth controllers, the built-in Tda V4X
  69-entry catalog and cross-model expression resolution
- Added general VMD editing: track index/selection, time transform, remap, merge and
  segmented sampling
- Extended PMX transactions to bone, rigid body, joint, material, texture, IK target and
  bone-morph appends, plus bulk vertex-weight batches and `atomic_batch()`
- Added outfit observation and weight transfer, motion diagnostics and protected repair plans
- Added `scripts/change_version.py` and published Windows wheels for CPython 3.11, 3.12 and 3.13
- Fixed setuptools writing `License-File` into `Metadata-Version: 2.2`, which blocked PyPI uploads

## v2.7.1
- Updated core parsers and binary I/O with Cython fast paths
- Restored the Windows CPython 3.11 native wheel build
- Improved text format auto-detection and test coverage

## v2.5.1
- Added optional Cython acceleration for core parsing and binary I/O
- Cython path averages ~3.7x faster than the previous implementation

## v2.0.0 (2024)
- Complete refactor to object-oriented architecture
- Added complete type annotations
- Support for text format export/import
- Improved error handling and validation
- Added progress callback support

## v1.x (Original)
- Based on Nuthouse01's original implementation
- Functional API
