> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0010_0047三项目后端迁移与Saba诊断-handoff.md

# 0010_0047三项目后端迁移与Saba诊断-handoff

> 任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、跨项目 0047 | 更新: 2026-09-03 | 进度: Rebuilder fixed existing-record 与固定 BDEF1/BDEF2 权重路由 canonical 迁移完成；Saba Runner/VPD/日志节点与 Faelynn 对照已完成；追加/资源与运行时硬阈值/人工验收未完成
> 最近 commit: PyPMXVMD `3f07bb1`；Rebuilder `07eda24`（含 `3b49034`、`7d1f21b`、`537dc00`、`38fd335`、`13a7ad4`、`1bec4c0`）；Saba `87a9ba9`（含 `bfc430d`、`a1f15f6`、`c3888ff`）

## 任务背景与目标

用户要求持续推进，最终使 PmxPhysicsRebuilder 的 MMD 操作基于 PyPMXVMD，保持既有功能行为，
并在 PyPMXVMD、Rebuilder、Saba 三个项目中清空可执行待办且以测试/运行时证据证明功能正常。
本次交接发生在长任务中途，必须从“Rebuilder 后端逐项迁移”继续，不要把现有通过的诊断节点误报为最终完成。

## 已完成

- PyPMXVMD 0047 IK 安全矩阵、四类 hand/toe/foot/knee 显式计划 fixture、三路径非法输入拒绝、
  模型级 `update_bone(ik_target_index=...)` 已提交：`0b5a3a1`、`c181b2a`、`2819ed3`、
  `bb99b7e`、`da53076`。该库只执行调用方显式 IK 意图，不推断任意模型修复。
- PyPMXVMD 定向集合 `126 passed`；此前非 benchmark 全量 `770 passed`、benchmark `2 passed`；
  MkDocs strict、Black/isort、compileall、文档编号检查通过。
- Saba `PMXModel.cpp` Group Morph 修复已提交 `3522c24`：合法索引 `0` 不再误报，负数/越界
  引用记录错误并阻止后续非法索引访问；新增 3 个 PMXModel 回归测试。
- Saba Runner 既有 VPD 支持已构建并通过；本轮新增结构化 `model_load_diagnostics` manifest
  采集与独立 Runner manifest 测试，构建后的 `saba_ai_gtests` 全套 `75 passed`。
- Saba 本轮用户工作树已按归属拆分为独立提交：VPD 请求/安全解析/姿态应用为 `a1f15f6`、
  `c3888ff`，PMX loader 日志到 manifest 为 `bfc430d`；Saba `dev` 工作树现已干净。
- Rebuilder 当前 backend/转换仍有 Legacy 与 canonical 两条路径；Legacy 仍为默认。Rebuilder
  的四类 IK canonical 计划和 abdomen/胸部/下肢/头发等部分计划已存在，固定 BDEF1/BDEF2
  权重路由已迁移；复杂候选、资源、追加和复杂权重仍生成 `PatchRecord`，尚未全面迁移到 PyPMXVMD。
- Rebuilder `13a7ad4`/`1bec4c0` 已完成现有记录 canonical 消费边界：Bone parent/flags/IK、Rigid Body、
  Joint、Material texture 均由 canonical transaction 实际应用；`ik_target_index` 已补齐
  Legacy offset、canonical 视图与等价对照测试。Legacy 仍是默认，追加/资源/复杂权重和可变长
  IK link family 继续 fail closed。
- Rebuilder `38fd335`/`537dc00`/`7d1f21b`/`3b49034` 已接入受限 `SetVertexWeights`：固定 BDEF1/BDEF2 单槽位骨骼索引变更可由
  canonical transaction 消费，并由转换计划为 `subtree_route` 生成；BDEF4/SDEF/QDEF、非默认幅度、
  直接候选和其它跨 section 副作用仍保持 blocked；非固定布局/过期 before 值有拒绝回归。
  Rebuilder `tests` 全量为 `165 passed, 1 skipped`，权重/拒绝/Composer 定向测试 `5 passed`。
- Rebuilder `07eda24` 进一步拒绝权重操作未知字段，并对多个候选重复权重槽位/预载 Joint
  fail closed；Python 3.11.12 下全量测试仍为 `165 passed, 1 skipped`。
- Saba 新提交后的 Faelynn Legacy/canonical 固定动作回放均 `run`、`inspect` 成功，各有 3 个
  artifact；121 条 trajectory（忽略 run_id）逐条相等，帧 0/60/120 PNG 逐字节相同。两侧
  `model_load_diagnostics` 均为 2 条 info、0 error、0 warning；目标 Joint 越限仍是运行时风险，
  不能据此宣称物理或视觉验收通过。

## 进行中（下一步）

1. Rebuilder conversion `conversion_service.py` 的 canonical 单写目前要求 plan 与 Legacy
   结果 `equivalent`；可变长 IK link、append/resource/新增物理组件和复杂权重仍应保持 `blocked`，
   直到有完整副作用契约。下一优先级是逐项冻结追加、资源与权重 family 的副作用契约，
   不把 PatchRecord 猜测成固定 span。
2. Rebuilder 代码节点已按明确路径提交 `13a7ad4`、`1bec4c0`、`38fd335`、`537dc00`、`7d1f21b`、`3b49034`；后续提交仍不得混入规则、参数表、脚本、
   本机配置、`.gitignore`、`.mcp.json`、`uv.lock` 等未跟踪内容。
3. Saba `saba-src` 的 VPD、Runner、控制面和日志采集修改已按归属拆分为 `a1f15f6`、
   `c3888ff`、`bfc430d`、`87a9ba9`，当前工作树干净；固定 VPD 回放的 run -> inspect
   成功，重复运行 trajectory SHA-256 与 model_load_diagnostics 均一致；后续只剩运行时安全/人工验收。
4. 运行时 Joint 越限、最大冲量、穿透、NaN/Inf、超时和目标播放器人工验收仍未收敛；Saba heuristic
   metrics/轨迹等价不能自动升级为生产物理通过，也不能写回生产 PMX/正式预设。

## 待办

- [x] Rebuilder backend 对所有可安全 existing-record operation 提供 PyPMXVMD canonical 应用和
  Legacy 等价对照；新增/可变长/资源/权重 family 未完成前继续 fail closed。
- [x] Rebuilder 用户既有 `pmx_backend.py`/测试改动拆分确认并提交；保持 Legacy 默认。
- [ ] Rebuilder 追加物理组件、资源复制、append 和复杂权重/候选拓扑的完整语义契约与回滚测试。
- [x] Saba 拆分并提交 Runner VPD/日志采集用户修改；完整 gtest 与 CTest 回归通过，describe/
  validate/run/inspect 固定 VPD 回放通过；完整 Legacy/canonical 生产对照仍待 Rebuilder 追加
  family 完成后进行。
- [ ] Saba 固定硬安全阈值并完成人工播放器验收；当前目标 Joint 越限仍为残余风险。
- [ ] 三项目代码与文档阶段完成后重新计算版本号/release notes；不提前 tag、发布或 push。

## 关键决策与上下文（恢复任务必读）

- 三仓分支均为 `dev`；当前 HEAD：PyPMXVMD `3f07bb1`，Rebuilder `07eda24`，Saba `87a9ba9`。
- PyPMXVMD 工作树含本交接页修改；Rebuilder 与 Saba 工作树干净，禁止 reset/checkout/clean 或顺手提交来源不明内容。
- Saba 构建使用 VS2022 Community CMake `3.31.6`；旧默认 cmake 为 VS2017 `3.12`，直接调用会报
  “could create CMAKE_GENERATOR Visual Studio 17 2022”，后续使用显式 VS2022 CMake 路径。
- Saba Group Morph 检查位于 `src/Saba/Model/MMD/PMXModel.cpp:837` 附近；合法/非法/cycle 回归在
  `tools/saba_ai/tests/SabaAIPMXModel.test.cpp`。Runner VPD 与日志采集已拆分提交至
  `a1f15f6`、`c3888ff`、`bfc430d`、`87a9ba9`。
- 不调用 Saba/Bullet 不得声称动态效果已验证；调用后必须区分结构通过、运行通过和人工验收。

## 验证方式

- PyPMXVMD 最近：`uv run --python 3.11.12 --no-sync pytest -n auto -ra tests/test_pmx_0047_ik_contract.py tests/test_pmx_transactions.py tests/test_pmx_physics_components.py tests/test_pmx_bone_reader.py tests/test_pmx_validator.py` -> `126 passed`。
- Rebuilder 最近回归：`uv run --python 3.11.12 --no-sync pytest -q tests` -> `165 passed, 1 skipped`；backend/workflow/hand/knee/物理服务 -> `110 passed, 1 skipped`；backend -> `40 passed`。
- Saba 显式 VS2022 构建 `saba_ai_gtests`/Runner 成功；VPD/manifest 定向 `6 passed`；完整
  `saba_ai_gtests.exe` -> `75 passed`；CTest -> `2/2 passed`；固定 VPD 双跑 trajectory 与诊断 JSON 一致。
- 未运行：Rebuilder `black`/`isort`（环境无对应可执行文件）；复杂追加/资源/权重 family 的完整生产对照；
  三项目最终人工播放器验收（仍缺硬阈值/人工标准）。

> 关联任务: todo/NNNN_xxx.md  |  更新: 2026-09-03  |  进度: 0/N
> 最近 commit: -

## 已完成

## 进行中（下一步从这里继续）

## 待办

## 关键决策与上下文（恢复任务必读）

## 验证方式
