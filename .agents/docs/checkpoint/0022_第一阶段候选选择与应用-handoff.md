# 0022_第一阶段候选选择与应用-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`  |  更新: 2026-09-04  |  进度: Botan 新输出与 Saba 有限轨迹验证完成，人工视觉验收待执行
> 最近 commit: `ee61cc7`（运动修复 apply 交接）；Botan 兼容写出节点待提交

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
- 前一合成节点的 apply/选择/诊断/API 定向为 `61 passed`；当时没有生成真实语料输出。
- PMX 2.0 规格禁止 Group Morph 再引用 Group Morph；Botan Morph 37 的 `+Shoes` 以 `-1.0`
  引用 Morph 36 `+Socks`，因此 validator 保持严格，不自动改写或放宽该问题。
- apply 新增受限兼容路径：合法源继续走 canonical 事务；只有源模型全部 validator 问题
  均为既有 Group-to-Group Morph 时，才在保持 Bone index width 的前提下重建完整 Bone
  section。输出 strict reparse 后比较非 Bone 字节和全模型语义，apply result 明确报告
  `write_mode=source-preserved-bone-section` 与 `preserved_source_validation_issues`；需要扩宽
  Bone index 时 fail closed。
- 显式选择根链和 Bone 4/7 脚 IK 候选后，Botan 新输出位于忽略的
  `temp/0003_第一阶段Botan模拟/data/`。输出 SHA-256 为
  `80d719fc9644a90332a6a0049c4de305d675bc4530e40cb4c54420eafbd10ec7`，Bone `275 -> 277`，
  未选择 `name-map:センター`；源 PMX/VMD hash 保持登记值。
- Saba 对原件和修复输出均完成 validate/run/inspect。关闭物理，physics frame `0..120`
  每 30 帧采样：原件 `腰` 相对 frame 0 五点全零，修复输出 `腰/センター/グルーブ`
  三者位移完全一致；左右足 IK 控制器两份轨迹相同。完整本地证据见
  `temp/0003_第一阶段Botan模拟/saba/trajectory-comparison.json`。

## 进行中（下一步从这里继续）

1. 由用户使用 PMXEditor v0.2.2.2 和 MMD 对本地 Botan 新输出做人工加载与视觉验收；重点
   检查根位移、膝朝向、足底接触及整段动作，不覆盖任何原件。
2. 在人工验收前，只能把当前结果表述为独立加载和有限轨迹验证，不能批准 leg IK 候选为
   黄金答案或把 Saba 指标升级为视觉批准。
3. 代码节点提交后可进入路线第二项换头/换衣服与权重迁移；继续保持候选化、显式选择和
   新输出路径边界，不修改 Rebuilder 或 Saba。

## 待办

- [x] 候选 copy-on-write 编辑与显式选择数据结构。
- [x] blocked 解除、依赖/冲突和 stale plan 校验。
- [x] 根链 + 左右脚 IK 可组合，根链与同一根轨迹名称映射互斥的测试矩阵。
- [x] 后续 apply 的事务、strict reparse、源保护、rollback 和差异报告。
- [x] Saba 相对轨迹验证（apply 之后）。
- [ ] PMXEditor/MMD 人工验收。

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
- apply 默认使用 canonical 全模型编码；受限 source-preserved 路径只为保留源模型既有的
  Group-to-Group Morph 违规而重建 Bone section，不是通用 lossless writer，也不把完整模型
  标记为 validated。名称映射不嵌入 PMX，调用方需消费 `runtime_name_mappings`。
- `521219c` 由 `oco -y` 完成，但工具把完整推理和来源不明的 `server.ts/PORT` 上下文写进
  commit message，标题变成“根据代码差异，我将生成提交信息。”；提交实际范围仅为上述
  四个 Python/测试文件。未经用户明确许可不 amend/reset/改写历史；本会话后续提交可按
  `.agents/rules/05_git_and_commits.md` §4 的“与 staged diff 明显无关”条件手写降级。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync black --check pypmxvmd/common/pmx/motion_repair.py pypmxvmd/common/pmx/validator.py tests/test_pmx_motion_repair.py
uv run --python 3.11.12 --no-sync isort --check-only pypmxvmd/common/pmx/motion_repair.py pypmxvmd/common/pmx/validator.py tests/test_pmx_motion_repair.py
uv run --python 3.11.12 --no-sync mypy --follow-imports=skip pypmxvmd/common/pmx/motion_repair.py pypmxvmd/common/pmx/validator.py
uv run --python 3.11.12 --no-sync pytest -n auto tests/test_pmx_motion_repair.py tests/test_pmx_motion_diagnostics.py tests/test_pmx_validator.py tests/test_pmx_model_validation.py tests/test_pmx_transactions.py tests/test_api_compatibility.py tests/test_api_integration.py -ra
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
```

最近结果：修复单测 `28 passed`；运动修复、诊断、validator、model validation、transaction
与 API 定向组合 `148 passed`（均 `pytest-xdist -n auto`）。Black、isort、局部 mypy、
flake8（忽略 E203/E501/F401/W503）、compileall、文档引用检查和 `git diff --check` 通过。
Botan 新输出和 Saba 审计只位于忽略的 `temp/0003_第一阶段Botan模拟/`；未执行
PMXEditor/MMD 或视觉验收。
