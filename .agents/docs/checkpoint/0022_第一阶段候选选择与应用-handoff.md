# 0022_第一阶段候选选择与应用-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: diagnose/propose/select/apply 协议完成，真实运行时验收待执行
> 最近 commit: `bbb191f`（选择节点文档同步；apply 节点待提交）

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
- `521219c` 新增 copy-on-write 候选编辑和显式选择协议：只有 `edit.after` 可覆盖，
  candidate ID、证据、source guard、precondition、置信度、依赖和冲突保持受保护。
- 选择时重新计算 `plan_id`，重新检查 PMX/VMD source hash 和字段 precondition；blocked
  名称映射只有在目标唯一、可平移且连接配置的身体锚点时才可解除，继续拒绝
  `センター -> 全ての親`。
- 根链可与左右脚 IK 组合；根链与同一根轨迹的名称映射互斥；blocked 脚 IK 与
  unrepairable 候选不可选择。定向验证更新为 `51 passed`。
- 真实只读选择 smoke：Botan 可选择根链和左右脚 IK，现有部分候选只选择根链，
  TDA/Fubuki 无候选；全部输入 hash 不变，没有 writer 或输出文件。
- 新增 `apply_pmx_motion_repairs()`、`PmxMotionRepairApplyRequest` 和不可变 apply result；
  apply 仅接受 hash-guarded 路径型 PMX/VMD source，绑定 selection/plan/diagnostic 身份。
- apply 复用 `PmxEditTransaction` 的深拷贝、集中验证、canonical 编码和 strict reparse；
  只通过排他发布创建不存在的 `.pmx` 新路径，既存目标、源路径和路径别名均拒绝。
- 根链实际追加 center/groove 并只重挂身体 branch；左右脚 IK 各自移除大腿 link 限位，
  控制器 parent 不移动。显式名称映射作为运行时数据返回，不写入 PMX/VMD。
- apply result 提供 source/output SHA-256、输出大小、具体最终索引 field path、before/after
  diff 和 runtime name mappings；发布失败或发布后 source guard 改变会清理新输出。
- 合成 `tmp_path` 的 apply/选择/诊断/API 定向为 `61 passed`；没有生成真实语料输出。

## 进行中（下一步从这里继续）

1. 提交 apply 代码节点并核对 commit message/范围；继续保留错误标题的 `521219c`，不改写历史。
2. 下一节点先设计真实 Botan 输出目录和批准边界，再由调用方显式选择根链/左右脚 IK；
   不默认选择名称映射，不覆盖或修改任何真实 PMX/VMD/VPD。
3. 对新输出执行 strict reparse 和结构差异复核后，再使用 Saba 做有限的相对根轨迹/IK
   验证；不得把 Saba 指标升级为视觉批准。
4. PMXEditor/MMD 人工验收仍需用户安排，现有 leg IK 候选继续只作为部分差异证据。

## 待办

- [x] 候选 copy-on-write 编辑与显式选择数据结构。
- [x] blocked 解除、依赖/冲突和 stale plan 校验。
- [x] 根链 + 左右脚 IK 可组合，根链与同一根轨迹名称映射互斥的测试矩阵。
- [x] 后续 apply 的事务、strict reparse、源保护、rollback 和差异报告。
- [ ] Saba 相对轨迹验证及 PMXEditor/MMD 人工验收（apply 之后）。

## 关键决策与上下文（恢复任务必读）

- diagnose/propose/select 保持只读；只有 `apply_pmx_motion_repairs()` 会在显式请求后生成
  一个不存在的新 PMX 路径，且只接受路径型 source hash guard。
- `edit_pmx_motion_repair_candidate()` 只允许 copy-on-write 修改 `edit.after`；其他候选字段
  不接受调用方覆盖。
- 根链候选只重挂从 `全ての親` 通向首个唯一身体锚点的 body branch，不移动脚 IK parent；
  其置信度为 medium，仍记录运行时验证未执行。
- 脚 IK 候选逐控制器独立，置信度为 low；现有 leg_ik_candidate 只用于差异证据，不是黄金答案。
- 名称映射永远先 blocked，目标不推断；缺少/歧义身体锚点返回 blocked，已存在但断开的
  center 链返回 unrepairable。
- Rebuilder/Saba 未修改；`data/` 和来源不明的未跟踪 `0011_*handoff.md` 保持不动。
- apply 使用 canonical 全模型编码，不承诺源字节布局保持；名称映射不嵌入 PMX，调用方需
  消费 apply result 的 `runtime_name_mappings`。本节点只验证合成 `tmp_path` 输出。
- `521219c` 由 `oco -y` 完成，但工具把完整推理和来源不明的 `server.ts/PORT` 上下文写进
  commit message，标题变成“根据代码差异，我将生成提交信息。”；提交实际范围仅为上述
  四个 Python/测试文件。未经用户明确许可不 amend/reset/改写历史；本会话后续提交可按
  `.agents/rules/05_git_and_commits.md` §4 的“与 staged diff 明显无关”条件手写降级。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync black --check pypmxvmd/common/pmx/motion_repair.py tests/test_pmx_motion_repair.py pypmxvmd/common/pmx/__init__.py pypmxvmd/__init__.py
uv run --python 3.11.12 --no-sync isort --check-only pypmxvmd/common/pmx/motion_repair.py tests/test_pmx_motion_repair.py pypmxvmd/common/pmx/__init__.py pypmxvmd/__init__.py
uv run --python 3.11.12 --no-sync mypy --follow-imports=skip pypmxvmd/common/pmx/motion_repair.py
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_repair.py tests/test_pmx_motion_diagnostics.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
```

最近结果：apply/选择/候选/诊断/API 定向 `61 passed`（`pytest-xdist -n auto`）；Black、
isort、局部 mypy、flake8（忽略 Black 冲突的 E203/E501 与顶层重导出 F401）、compileall
和 `git diff --check` 通过。apply 输出仅位于 pytest `tmp_path`；未执行真实写出、Saba、
PMXEditor/MMD 或视觉验收。
