# PyPMXVMD

PyPMXVMD reads, validates, edits and writes MikuMikuDance PMX, VMD and VPD files from
Python. The core package has no required third-party runtime dependencies, and the optional
Cython extensions fall back to pure Python when they are unavailable.

## Features

- PMX 2.0/2.1 parsing with canonical and source-backed writers
- VMD and VPD parsing, text conversion and transactional VMD editing
- Transactional PMX editing for bones, rigid bodies, joints and materials
- Read-only pose evaluation: FK, append transforms, fixed-axis twist, Bone/Group Morphs,
  constrained CCD IK, VMD binding, camera sampling and bounded gaze rotation
- Facial control with the built-in Tda V4X catalog and cross-model expression resolution
- Outfit observation, weight transfer, motion diagnostics and protected repair plans

## Install

```bash
pip install pypmxvmd          # core parser/writer
pip install "pypmxvmd[all]"   # surface fitting with numpy and scipy
```

## Quick start

```python
import pypmxvmd

motion = pypmxvmd.load_vmd("motion.vmd")
pypmxvmd.save_vmd(motion, "edited.vmd")

model = pypmxvmd.load_pmx("model.pmx")
skeleton = pypmxvmd.PmxSkeleton.compile(model)
pose = pypmxvmd.PmxPoseEvaluator(skeleton).evaluate(pypmxvmd.PmxPoseInput())
```

## Documentation

- [English API reference](API.md)
- [中文 API 参考](API_CN.md)

## Development

```powershell
uv sync --group dev --python 3.11.12
uv run pytest -m "not benchmark" -ra
uv run python scripts/build_cython.py
uv build
```

The `pypmxvmd` package is tested on Windows with CPython 3.11, 3.12 and 3.13.
