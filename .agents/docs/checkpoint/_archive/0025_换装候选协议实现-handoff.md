> 归档时间: 2026-09-04  |  归档原因: 共享内存预检节点已由 24acc5b 完成，交接由 0026 取代  |  原路径: .agents/docs/checkpoint/0025_换装候选协议实现-handoff.md

# 0025_换装候选协议实现-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`、
> `.agents/docs/todo/0003_换装API补齐实施计划.md`  |  更新: 2026-09-04  |
> 进度: proposal/edit/select 首个代码节点完成，共用 preflight 待实现
> 最近代码 commit: `76ac541`

## 已完成

- 在 `pypmxvmd/common/pmx/outfit.py` 为既有 `PmxOperationPlan` 增加不可变
  candidate edit/override、source guard、precondition、choice requirement、selection request
  和 selection result；没有另建平行换装底层 API。
- `plan_pmx_operation(operation="assemble_variants")` 现在生成独立候选组：
  `control_mode:<variant>`、`bone_binding:<source-bone>`、`weight_transfer:part`、
  `physics_policy:part`、`resource_assets:part`、`geometry_fit:part`，每组显式记录 `min/max=1`。
- 同一 source Bone 的多个同名 target 会分别成为稳定候选；无匹配时提供 blocked 显式 target
  edit 和可选择的 append，依赖闭包内 Bone 的 drop 保持 unrepairable。
- `edit_pmx_operation_candidate()` 只允许修改声明为 editable 的 `edit.after`；
  `select_pmx_operation_candidates()` 重新校验 plan 内容、路径或内存输入 hash、前置条件、候选
  受保护字段、choice group 基数、依赖和冲突，并按原计划顺序返回稳定 selection ID。
- 静态表面包络与 `preserve_controls` 明确冲突；表面包络候选依赖当前可执行的
  `preserve_source_weights`。加权静止姿态、target 专属物理清理和外部纹理复制仍为 blocked，
  没有把临时脚本能力伪装成公共实现。
- 新类型和两个函数已从 `pypmxvmd.common.pmx` 与顶层 `pypmxvmd` 导出。现有
  `PmxPlanApproval`/`apply_plan()` 兼容路径没有修改，selection 尚不触发写出。
- 合成测试覆盖确定性 JSON/plan ID、static 与 preserve controls 独立、多 target Bone、blocked
  mapping 显式编辑、组合选择、组基数、依赖/冲突、candidate/plan tamper、内存与路径 stale、
  顶层导出和选择前零 PMX 输出。

## 进行中（下一步从这里继续）

抽取 plan/selection/apply 共用的完整内存 preflight，仍先不对真实输入写 PMX：

1. 复用现有 `analyze_part()`、`extract_part()`、`bind_part_to_target()`、
   `bake_morph_state()` 和 `assemble_part()`，不要重写 Phase 0.5-6 底层逻辑。
2. 让 preflight 接受已验证 selection，并据此构造每个 variant 的实际内存规范；不同 variant
   必须从同一只读 target 快照独立开始。
3. 用 preflight 填充真实 `predicted_counts`、mapping/resource actions、阻断诊断和 dry-run
   fingerprint；plan 与未来 apply 必须消费同一结果，禁止另写估算路径。
4. `weighted_bone_rest_pose`、target 专属清理、纹理复制在公共策略落地前继续 blocked；不要在
   preflight 中调用本地脚本或隐式执行这些动作。
5. 先用合成模型锁定选择到 preflight 的数据流和 stale 失效；真实副本只允许生成 JSON 候选，
   必须等调用方修改/选择后才能进入后续 PMX 输出节点。

## 待办

- [ ] 抽取并测试 plan/selection/apply 共用内存 preflight。
- [ ] 将 `weighted_bone_rest_pose` 提升为显式、可审计的公共策略。
- [ ] 将 target 旧服装清理和外部纹理资产动作转为独立可执行候选。
- [ ] 让 `apply_plan()` 只消费同一快照的 validated selection；默认只创建不存在的新路径。
- [ ] 对真实副本只读生成候选 JSON，交调用方修改/选择。
- [ ] 最终另做 PMXEditor/MMD 的透明度、穿模、骨骼、纹理和物理人工验收。

## 关键决策与上下文（恢复任务必读）

- Botan 根链和脚 IK 已由用户确认正常，不重做；物理异常只属于 todo `0007`，不得进入换装候选。
- Rebuilder 冻结，Saba 仅作独立验证器；本任务不修改两个仓库。
- 真实 PMX/VMD/VPD 原件和 `temp/0001_换装研究/data/outputs/` 三份既有输出只读。本节点只写
  pytest `tmp_path` 合成文件，没有生成或覆盖真实 PMX。
- 未跟踪 `data/` 和来源不明 `0011_*handoff.md` 属于用户，不触碰、不暂存。
- 六类候选保持独立；选择 control mode、Bone mapping、权重、物理、资源或 geometry fit
  不能隐式改变其他组。blocked/unrepairable 不能由旧 `approve()` 绕过。
- 本节点刻意不改变 `apply_plan()`。因此旧 approval apply 仍是兼容路径，不代表新 selection
  已接入 writer；下一节点不得把“selection 可验证”写成“selected plan 可执行”。
- `oco -y` 已多次生成与 staged diff 明显无关的 server/PORT 标题；后续按规则 05 §4 手写
  中文 Conventional Commit 并记录降级原因，不 amend/reset/改写历史。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_outfit_api.py -n auto -ra
uv run --python 3.11.12 --no-sync pytest tests/test_api_compatibility.py tests/test_api_integration.py -n auto -ra
uv run --python 3.11.12 --no-sync python -m compileall -q pypmxvmd tests
uv run --python 3.11.12 --no-sync ruff format --check pypmxvmd/common/pmx/outfit.py tests/test_pmx_outfit_api.py
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
git status --short
```

当前证据：换装定向 `42 passed`，API compatibility/integration `27 passed`，全量非 benchmark
`837 passed, 2 deselected`；compileall、变更文件 `ruff format --check`、文档编号/引用检查和
`git diff --check` 通过。`outfit.py` ruff 存量从 HEAD 的 72 条降到 70 条，新增测试文件维持
HEAD 的 4 条存量；本节点新增代码区没有新增 ty 诊断。两份真实输入和三份既有 outfit 输出
SHA-256 已只读复核且与 `0024` 登记值一致，未运行真实构建脚本或生成 PMX。
