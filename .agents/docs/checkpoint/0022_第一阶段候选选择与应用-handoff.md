# 0022_第一阶段候选选择与应用-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: 诊断与只读候选完成，选择/apply 待设计
> 最近 commit: `618d820`（只读多候选修复协议）

## 已完成

- `305e2fe` 已提供只读 `diagnose_pmx_motion()` 及不可变诊断报告。
- `618d820` 新增 `pypmxvmd/common/pmx/motion_repair.py` 和公开
  `propose_pmx_motion_repairs()`；计划 schema 为 `pypmxvmd-motion-repair-plan/v1`。
- 候选包含稳定 ID、类别、`proposed/blocked/unrepairable`、定性置信度、PMX/VMD source
  guard、字段前置条件、before/after edits、证据、依赖/冲突及阻塞原因。
- 标准 center/groove 根链、显式 VMD 名称映射、左右脚大腿 IK link 去限位分别成项；
  `センター` 名称映射目标保持 `None` 和 blocked，不会自动映射到 `全ての親`。
- 合成/API 定向 `43 passed`；路径哈希过期拒绝、不可变/JSON/确定性、blocked 与
  unrepairable 均有测试。四模型 + PV809 真实只读 smoke 哈希不变。

## 进行中（下一步从这里继续）

1. 先设计 caller edits/selects 的不可变输入协议：候选 copy-on-write 编辑、显式选择、冲突与
   依赖校验、blocked 候选解除条件；不要直接进入 writer。
2. 为显式名称映射定义目标 Bone 校验：唯一精确名称、可平移、连接预期身体子树；继续禁止
   默认 `センター -> 全ての親`。
3. 冻结选择结果与 apply 请求之间的 source hash、diagnostic fingerprint、plan ID 和字段
   precondition 契约，并补 stale/冲突/组合矩阵测试。
4. 只有选择协议单独验证后，才设计 apply 事务、新输出路径、strict reparse、rollback 和 diff；
   不覆盖真实原件，不把候选当成运行时批准。

## 待办

- [ ] 候选 copy-on-write 编辑与显式选择数据结构。
- [ ] blocked 解除、依赖/冲突和 stale plan 校验。
- [ ] 根链 + 左右脚 IK 可组合，根链与同一根轨迹名称映射互斥的测试矩阵。
- [ ] 后续 apply 的事务、strict reparse、源保护、rollback 和差异报告。
- [ ] Saba 相对轨迹验证及 PMXEditor/MMD 人工验收（apply 之后）。

## 关键决策与上下文（恢复任务必读）

- 当前实现只读：没有 selection/apply API，不调用 writer，不生成 PMX/VMD。
- `PmxMotionRepairCandidate` 冻结；调用方可用 `dataclasses.replace()` 创建修改后的副本。
- 根链候选只重挂从 `全ての親` 通向首个唯一身体锚点的 body branch，不移动脚 IK parent；
  其置信度为 medium，仍记录运行时验证未执行。
- 脚 IK 候选逐控制器独立，置信度为 low；现有 leg_ik_candidate 只用于差异证据，不是黄金答案。
- 名称映射永远先 blocked，目标不推断；缺少/歧义身体锚点返回 blocked，已存在但断开的
  center 链返回 unrepairable。
- Rebuilder/Saba 未修改；`data/` 和来源不明的未跟踪 `0011_*handoff.md` 保持不动。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync black --check pypmxvmd/common/pmx/motion_repair.py tests/test_pmx_motion_repair.py pypmxvmd/common/pmx/__init__.py pypmxvmd/__init__.py
uv run --python 3.11.12 --no-sync isort --check-only pypmxvmd/common/pmx/motion_repair.py tests/test_pmx_motion_repair.py pypmxvmd/common/pmx/__init__.py pypmxvmd/__init__.py
uv run --python 3.11.12 --no-sync mypy --follow-imports=skip pypmxvmd/common/pmx/motion_repair.py
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_repair.py tests/test_pmx_motion_diagnostics.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
```

最近结果：`43 passed`；Black、isort、局部 mypy、flake8、compileall、文档检查和
`git diff --check` 通过。真实 smoke 仅只读解析与内存计划生成，未执行 Saba/MMD。
