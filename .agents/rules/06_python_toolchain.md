# 06 · Python 工具链（uv + pytest + ruff + ty）

管理依赖、测试、类型检查、构建或发布前读本文件。

## 1. 版本与工具

| 项 | 约束 |
| --- | --- |
| Python | 元数据 `>=3.11,<3.16`，支持 CPython 3.11–3.15；开发与原生构建基线为 3.11.12 |
| 依赖管理 | `uv`；`pyproject.toml` + `uv.lock` 是唯一真源 |
| 测试 | `pytest`；默认 `-n auto`，benchmark 必须 `-n 0` |
| 格式化 / import / lint | 只用 `ruff`，禁止 black / isort / flake8 |
| 类型检查 | 只用 `ty`，禁止 mypy / pyright |
| 运行时依赖 | 核心为零；`numpy` / `scipy` 仅在 extras `all` |
| 目标平台 | Windows 10/11 64bit；wheel 矩阵 `cp311`–`cp315-win_amd64` |

`ruff` 与 `ty` 都是开发依赖，不得放进核心 `dependencies`。存量配置、依赖、pre-commit hook
或现行命令中不得继续调用 black / isort / flake8 / mypy / pyright。

## 2. 常用命令

```bash
uv sync --group dev --python 3.11.12
uv sync --all-extras
uv add <pkg>
uv add --dev <pkg>
uv remove <pkg>

uv run pytest
uv run pytest -m "not slow"
uv run pytest -n 0 -m benchmark

uv run ruff format .
uv run ruff check . --fix
uv run ruff check .
uv run ty check pypmxvmd
```

提交 `uv.lock`，不提交 `.venv/`。依赖变更按规则 09 先取得用户许可。

## 3. 测试分层

| 改动范围 | 验证范围 | 时机 |
| --- | --- | --- |
| 单文件 / 少数模块 | 直接相关测试 | 每次改完 |
| 公共接口 / 跨模块 | 相关测试 + 下游契约测试 | 每个功能点完成 |
| 大阶段、底层 reader/writer/model、发布 | 全量非 benchmark；必要时 corpus/Cython | 阶段收尾 |
| benchmark | `uv run pytest -n 0 -m benchmark` | 专门性能节点 |

- markers：`benchmark`、`corpus`、`cython`、`slow`。
- 测试语料规则见 `11_test_data_governance.md`，格式测试规则见 `10_testing_spec.md`。
- 缓存统一进 `.cache/`，不得把测试输出写进仓库根目录或覆盖输入语料。

## 4. ruff：唯一格式化与 lint 工具

配置位于 `[tool.ruff]` / `[tool.ruff.lint]`，行宽 88，目标 Python 3.11。规则集包括：
`E F W I UP B RUF SIM C4 PIE RET PERF TRY ASYNC PT PLC PLE PLW PTH DTZ T20`，仅全局忽略
`TRY003`，允许领域异常携带具体上下文。

```bash
uv run ruff format .
uv run ruff check . --fix
uv run ruff check .
uv run ruff format --check .
```

自动修复后必须查看 diff 并运行相关测试。豁免使用带规则号的 `# noqa: CODE`，禁止裸 `# noqa`。

## 5. ty：唯一类型检查工具

配置位于 `[tool.ty.*]`。下列默认较宽松的规则必须显式设为 `error`：

- `unsound-return-statement`
- `unsound-assignment`
- `dynamic-function-decorator-return`
- `missing-type-argument`

同时把 `unused-ignore-comment` 设为 `warn`。豁免使用带规则名和理由的
`# ty: ignore[rule-name]`，禁止裸 ignore。日常定向检查 `uv run ty check <文件或目录>`，
阶段收尾检查 `uv run ty check pypmxvmd`。

`ty` 仍处于 `0.0.x` 快速迭代期，开发依赖只设下限 `ty>=0.0.78`；升级产生的新告警应审查，
不得用回退版本或切换到 mypy/pyright 掩盖。

## 6. 构建与发布

```bash
python scripts/build_cython.py
python scripts/build_wheels.py
python scripts/verify_wheel.py outputs/01_dist
uv build --out-dir outputs/01_dist
```

- `.pyx` 变更必须重新编译并回归 Python fallback；Cython 是可选加速，不能成为核心必需依赖。
- `MANIFEST.in` 控制 sdist；`pypmxvmd/py.typed` 与 `*.pyi` 必须随包发布。
- 正式产物必须进入 `outputs/` 子目录，具体规则见 `13_packaging_and_outputs.md`。
- 文档站点为 `mkdocs.yml` + `docs/`；本地 `site/` 是忽略产物。

## 7. Windows 注意事项

- 文件读写显式 `encoding="utf-8"`；PMX/VMD 路径用 `pathlib.Path`，不要手工拼分隔符。
- 多进程入口必须用 `if __name__ == "__main__":` 保护。
- 不靠大小写区分模块名；外部工具必须确认有 Windows 64bit 支持。
