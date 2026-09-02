# 06 · Python 工具链

运行依赖、测试、类型检查、构建前读本文件。

## 1. 环境

| 项 | 值 |
| --- | --- |
| 包管理器 | **uv**（`uv.lock` 已锁定，必须提交） |
| Python | **3.11.12**（元数据 `>=3.11`；CI 与原生构建固定 3.11） |
| 配置文件 | `pyproject.toml`（PEP 621 + `[dependency-groups]`） |
| 开发依赖组 | `dev`（`[tool.uv] default-groups = ["dev"]`，执行 `uv sync` 即安装） |
| 运行时依赖 | **无**（核心解析零依赖）；可选 `numpy` / `scipy` 走 extras `all` |
| 目标平台 | Windows 10/11 64bit（`cibuildwheel` 仅 `cp311-win_amd64`，跳过 `*-win32`） |

## 2. 常用命令

```bash
uv sync                       # 按 uv.lock 同步开发环境（含 dev 组）
uv sync --all-extras          # 额外装 numpy/scipy（表面贴合等数值功能需要）
uv add <pkg>                  # 加运行时依赖
uv add --dev <pkg>            # 加开发依赖
uv remove <pkg>

uv run pytest                 # 跑测试（addopts 已含 -ra -q --strict-markers -n auto）
uv run pytest -q -x           # 快速失败
uv run pytest -m "not slow"   # 跳过慢测试
uv run pytest -n 0 -m benchmark   # benchmark 必须单进程

uv run black .                # 格式化（行宽 88）
uv run isort .                # 导入排序（profile=black）
uv run mypy pypmxvmd          # 类型检查（严格：disallow_untyped_defs 等）
```

## 3. 测试

- 测试目录 `tests/`，文件匹配 `test_*.py` / `*_test.py`。
- markers：`benchmark`（性能，须 `-n 0`）、`corpus`（依赖本地真实 PMX/VMD）、
  `cython`（需要已编译扩展）、`slow`（大输入/耗时）。
- 默认用 `pytest-xdist` 的 `-n auto` 并行；**benchmark 必须显式 `-n 0`**，否则计时无效。
- 测试范围策略与分层要求见 `10_testing_spec.md`；语料使用见 `11_test_data_governance.md`。
- 缓存目录统一在 `.cache/`（`pytest` 与 `mypy` 都已配置），不污染根目录。

## 4. 构建与发布

```bash
python scripts/build_cython.py    # 编译 Cython 扩展（.pyx → .pyd）
python scripts/build_wheels.py    # cibuildwheel 打包（cp311-win_amd64）
python scripts/verify_wheel.py    # 校验 wheel 内容与导入
python -m build                   # sdist / wheel
```

- 修改 `.pyx` 后必须重新编译并回归；同时检查 Python fallback 与无扩展环境。
- `MANIFEST.in` 控制 sdist 内容；`pypmxvmd/py.typed` 与 `*.pyi` 必须随包发布。
- 构建产物落在 `build/`、`dist/`、`pypmxvmd.egg-info/`，均已被忽略。

## 5. 文档站点

- `mkdocs.yml` + `docs/`（公开三件套：`API.md`、`API_CN.md`、`index.md`）。
- `.readthedocs.yaml` 配置 Read the Docs；本地构建输出在 `site/`（已忽略）。
- `uv run mkdocs serve` 本地预览；`docs/requirements.txt` 供 RTD 使用。

## 6. Windows 注意事项

- 文件读写一律显式 `encoding="utf-8"`；控制台必要时 `sys.stdout.reconfigure(encoding="utf-8")`。
- PMX/VMD 路径常含中文与日文，用 `pathlib` 处理，不要手工拼字符串。
- 长路径（>260）用 `pathlib` 并注意 Windows 长路径支持。
- 多进程/并行测试入口需 `if __name__ == "__main__":` 保护。
- 大小写不敏感：不要只靠大小写区分两个模块名。
