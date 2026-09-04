> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0020_第一阶段只读诊断API-handoff.md

# 0020_第一阶段只读诊断API-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: 只读诊断 API 已完成
> 最近 commit: `305e2fe`（只读 PMX/VMD 运动诊断 API）

## 已完成

- 已完成五个指定输入的 strict 只读解析、哈希快照和根位移/脚部 IK 分离诊断；证据见
  `.agents/docs/explore/0002_狮白牡丹IK与根位移只读诊断.md`。
- 工作树已新增只读 `diagnose_pmx_motion()`、不可变报告数据结构、JSON 转换和顶层惰性公开导出。
- 合成测试已覆盖缺失活跃 `センター`、健康身体根链、足 IK 大腿 link 限位、VMD display/IK
  开关、路径输入 SHA-256 与输入不变性。
- 前次定向验证曾达到 34 passed；真实 smoke 显示 Botan/现有候选因缺失 `センター` 为
  `ready=False`，TDA/Fubuki 为 `ready=True`。这些是结构诊断，不是运行时或视觉批准。
- 配置入口现已 fail fast 拒绝错误 epsilon 类型、bool、非有限值、负值，以及非 tuple、空、
  含空字符串或重复项的名称集合；错误类型的 falsey `config` 不再被默认配置静默替代。
- 活跃根轨迹命中模型 Bone 但未连接身体锚点时，现返回 error 和 `ready=False`，并有独立合成回归。
- 功能代码与测试已提交为 `305e2fe`。

## 进行中（下一步从这里继续）

1. 从 `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md` 继续设计
   `diagnose -> propose candidates -> caller edits/selects -> apply` 的候选协议。
2. 候选层先只生成 dry-run/计划 JSON，必须并列根链候选、显式名称重映射和
   `unrepairable`/`blocked`，不自动写 PMX/VMD。
3. 根位移候选与脚部 IK 候选保持独立审批、独立 diff，调用方可组合但不可互相替代。

## 待办

- [x] 完成诊断 API 边界测试与静态检查。
- [x] 完成相关解析/IK/VMD 扩展回归。
- [x] 完成真实五输入只读 smoke 与原件哈希复核。
- [x] 提交诊断 API 功能节点 `305e2fe`。
- [ ] 下一节点设计多候选推断协议；本节点不生成或应用修复文件。

## 关键决策与上下文（恢复任务必读）

- 根位移与脚部 IK 必须分开：VMD 的活跃整角色轨迹位于 `センター`，Botan 和现有候选均
  缺少该 Bone；候选仅删除左右足 IK 的大腿 link 限位。
- Display Frame、PMX visible/enabled 是编辑器状态，不能误当作 VMD 运行时 IK 开关。
- `ready` 只表示确定性结构绑定/拓扑检查无 error，不表示 Saba/MMD 回放或视觉验收通过。
- 不修改 Rebuilder/Saba，不覆盖或提交 `data/`、外部候选或任何真实 PMX/VMD；现有候选不是黄金答案。
- 工作树另有来源不明的未跟踪 `0011_*handoff.md`，保持不动且不纳入本节点提交。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync black --check pypmxvmd/common/pmx/motion_diagnostics.py tests/test_pmx_motion_diagnostics.py
uv run --python 3.11.12 --no-sync isort --check-only pypmxvmd/common/pmx/motion_diagnostics.py tests/test_pmx_motion_diagnostics.py
uv run --python 3.11.12 --no-sync mypy --follow-imports=skip pypmxvmd/common/pmx/motion_diagnostics.py
uv run --python 3.11.12 --no-sync flake8 --max-line-length=88 pypmxvmd/common/pmx/motion_diagnostics.py tests/test_pmx_motion_diagnostics.py
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_diagnostics.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
git diff --check
```

实际结果：

- 诊断/API 定向：`35 passed`（`pytest-xdist -n auto`）。
- 诊断、0047 IK、VMD 与 parser parity 扩展集合：`85 passed`（`pytest-xdist -n auto`）。
- Black、isort、局部 mypy、flake8、compileall、`git diff --check`：通过。
- Botan/TDA/Fubuki/现有候选与 PV809 真实只读 smoke：4/4 完成；PMX/VMD SHA-256
  均与登记值一致。Botan 和候选 `ready=False`，TDA/Fubuki `ready=True`。
