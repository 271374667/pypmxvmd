> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0012_0047 Bone append canonical消费-handoff.md

# 0012_0047 Bone append canonical消费-handoff

> 关联任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、跨项目 Rebuilder 0047  |  更新: 2026-09-03  |  进度: append-removal 节点完成
> 最近 commit: PyPMXVMD `58fee41`；Rebuilder `a31857e`（含 `42d86f3`、`8b251ee`、`54309dc`）

## 已完成

- PyPMXVMD `PmxEditTransaction.update_bone()` 现在可显式清空已有 append 的
  `inherit_parent_index`/`inherit_ratio`；仍由集中 validator、事务 rollback 和 canonical writer 保护。
- Rebuilder `SetBoneAppend` 仅接受现有 Bone 的 append removal：flags 清除 `0x0300`，引用显式为
  `null`，Legacy 的 flags 两字节记录必须与 append 可变长删除记录成对出现；未知、过期、半套记录拒绝。
  转换计划仅在目标骨骼实际带 append 时添加清除操作，无 append 的普通输出骨不被误阻塞；显式
  `dominated_append_bone_indexes` 仍要求真实 append。
- Rebuilder canonical backend 实际消费上述操作，并完成 strict reparse、输入源保护、dual-write
  equivalent 与缺失可变记录拒绝测试；`build_conversion_mutation_plan()` 也会为直接/共享/dominated
  输出骨生成同一语义操作。Legacy 仍为默认。

## 进行中（下一步从这里继续）

1. 继续盘点并冻结追加物理组件、资源复制、复杂权重、可变长 IK link 和候选拓扑的完整副作用
   契约；append 新增/重定向仍 blocked，不得猜测 PatchRecord。
2. Saba `ac8cc25`（含 `0b40e20`/`13a0327`/`d473b9a`/`c30ec73`/`ea8384e`）已增加调用方显式 `safety` 阈值（Joint 越限、冲量、穿透、帧间位移、超时和
   产物缺失）并以 `saba_ai_gtests` `80 passed`、CTest `2/2` 验证；PMXEditor/目标播放器人工
   验收仍未执行，未配置阈值的既有请求仍不能自动批准。
3. 三项目代码/运行时节点收敛并经用户确认后，重新计算版本号/release notes；不提前发布、tag、push。

## 待办

- [ ] Rebuilder 追加物理组件、资源复制、复杂权重、可变长 IK 与候选拓扑契约及回滚矩阵。
- [x] Saba 调用方显式运行时硬安全阈值（`d473b9a`）；[ ] 播放器/PMXEditor 人工验收。
- [ ] 重新执行完整 Legacy/canonical 生产对照并保留审计产物。
- [ ] 用户确认后重新计算版本号/release notes；不执行 push。

## 关键决策与上下文（恢复任务必读）

- 只扩展“已有 Bone append 清除”，不开放 append 引用重定向、追加 Bone 或资源追加。
- canonical 操作仍要求完整等价、strict reparse、输入源未改变和失败 rollback；PMX 2.1、Soft Body、
  非 Spring Joint、复杂权重和资源追加继续 fail closed。
- Rebuilder 用户工作树中的规则、参数、脚本、配置、`.agents/docs`、`uv.lock` 等来源不明改动未提交，
  必须保留；本节点只提交 `src/.../pmx_backend.py`、其导出和 `tests/test_pmx_backend.py`。

## 验证方式

- PyPMXVMD: `uv run pytest -q tests/test_pmx_transactions.py tests/test_pmx_0047_ik_contract.py tests/test_pmx_physics_components.py` -> 通过（40 tests）。
- Rebuilder: `uv run pytest -q tests/test_pmx_backend.py` -> `43 passed`；全量最新 -> `167 passed, 1 skipped`。
- 两项目 `compileall` 与 `git diff --check` -> 通过。Rebuilder Black 基线文件本来即非 Black-clean；未因本节点格式化无关旧代码。
- 未完成：目标播放器人工验收、完整 Legacy/canonical 生产对照、版本号/release notes、发布和 push。
- 只读版本快照（2026-09-03）：PyPMXVMD 最近 tag `v2.7.1`，release window 统计 14 个 feat、
  32 个其他 typed entry，按版本技能规则为 `v2.21.32`；Rebuilder 最近 tag `v1.0.0`，7 个
  feat、9 个其他 typed entry，为 `v1.7.9`；Saba 无可达 `vX.Y.Z` tag，未猜版本。上述仅为
  快照，未修改版本常量、未打 tag、未发布。
- 既有 Faelynn 回放的回溯诊断（未使用新 safety 配置）仍观察到 `33856` 条 Joint limit
  violation 记录、最大 Joint impulse `89.3023`、最大接触穿透 `1.3647`（PMX 单位）；这些
  数值仅是风险证据，不能替代用户确认的硬阈值，也不能作为生产批准。
