# 0008_ruff与ty存量基线清理

> 状态: 排队  |  优先级: 中  |  创建: 2026-09-04  |  完成: -
> 关联 checkpoint: -

## 背景

项目规范 v3.0 已将 Python 静态工具链从 Black/isort/flake8/mypy 收敛为
`ruff 0.16.6` 与 `ty 0.0.78`，并在 `pyproject.toml` 中启用完整 ruff 规则集和 ty 的四条
严格规则。首次只读检查确认源码存在跨多个历史阶段积累的存量问题：

- `ruff check . --statistics`：3253 条，其中 1881 条可用默认 `--fix` 修复；
- `ruff format --check .`：41 个文件待格式化，112 个文件已符合；
- `ty check pypmxvmd`：139 条诊断。

这些诊断不是本次规范升级引入的产品行为回归。为避免一次全仓自动改写掩盖语义变化，
本节点只建立严格配置与可复现基线，不批量修改源码，也不通过全局 ignore 或排除源码目录制造假绿。

## 目标（验收标准）

- [ ] `uv run ruff format --check .` 退出码为 0。
- [ ] `uv run ruff check .` 退出码为 0，除 `TRY003` 外没有新增全局 ignore。
- [ ] `uv run ty check pypmxvmd` 退出码为 0，四条严格规则保持 `error`。
- [ ] 每个清理节点只修改明确模块，回看自动修复差异并通过相关测试和相邻契约测试。
- [ ] 中间节点不得增加 ruff/ty 全局诊断数；新代码和本次改动文件不得新增诊断。
- [ ] 清理完成后更新动态 checkpoint，补全验证结果并归档本 todo。

## 分阶段计划

1. 按模块分批运行 `ruff format <明确路径>`，将纯格式变化与语义修复分开提交。
2. 按规则组和模块处理可安全自动修复项；每次 `--fix` 后审查 diff，不启用 `--unsafe-fixes`。
3. 手工处理未定义名称、异常流、路径、返回值和其他可能影响行为的 ruff 诊断。
4. 按 models -> io/parsers -> document/writer/validator -> editing/transaction -> 高层操作 API
   的依赖方向清理 ty 诊断，禁止用 `Any` 或裸 ignore 绕过。
5. 运行全量静态检查与非 benchmark 回归；格式层或三解析路径若被触及，按规则 10/12
   扩大到 parity、合成往返与只读语料验证。

## 阻塞 / 依赖

- 清理会形成大范围源码 diff，应独立于当前换装 proposal/edit/select 功能节点执行。
- `ty` 仍处于 0.0.x；升级版本前先记录版本和诊断差异，不通过回退版本消除告警。
- 真实 PMX/VMD/VPD 和 `tests/data/` 原件继续只读，所有 writer 验证只写 `tmp_path`。

## 完成记录

- 2026-09-04：建立 ruff/ty 严格配置与首份存量基线；未执行自动修复。
