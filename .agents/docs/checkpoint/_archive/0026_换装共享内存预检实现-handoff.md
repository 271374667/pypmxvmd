> 归档时间: 2026-09-04  |  归档原因: 已由0027加权静止姿态迁移交接取代  |  原路径: .agents/docs/checkpoint/0026_换装共享内存预检实现-handoff.md

# 0026_换装共享内存预检实现-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`、
> `.agents/docs/todo/0003_换装API补齐实施计划.md`  |  更新: 2026-09-04  |
> 进度: proposal/edit/select 与共享内存 preflight 完成，公共权重迁移策略待实现
> 最近代码 commit: `24acc5b`

## 已完成

- 新增公开不可变 `PmxOperationVariantPreflight`、`PmxOperationPreflight` 和
  `preflight_pmx_operation()`；从 `pypmxvmd.common.pmx` 与顶层 `pypmxvmd` 导出。
- preflight 重新验证 plan identity、selection 内容、source guards、路径或内存输入 hash、
  结构和候选 precondition，不信任调用方传回的旧 selection 或裸索引。
- selection 驱动既有 `analyze_part()`、`extract_part()`、`bind_part_to_target()`、
  `bake_morph_state()`、`fit_part_to_surface()`、`assemble_part()` 与 strict round-trip；
  没有重写 Phase 0.5-6 底层 API。
- 每个 variant 从同一只读 target 快照的独立深拷贝开始；返回实际 `predicted_counts`、count
  delta、source/Part/target Bone mapping、resource actions、阻断诊断、内存模型语义 hash 和
  稳定 `dry_run_fingerprint`。序列化报告不包含模型对象。
- 修正 planner 未传递 `dependency_policy` 的漂移；plan 与 preflight 现在使用同一策略。
  `removal_policy=` / `resource_policy=` 支持嵌套规范，与旧扁平字段冲突时 fail closed。
- Bone 候选仍以原 source 索引审计，执行前转换为 extract 后 Part 索引，避免绑定错位。
- preflight 不创建目录、不写 PMX；既有 output 只产生 `output_exists` 阻断诊断，仍完成内存
  计算且不改原字节。target 清理、外部纹理复制和 `weighted_bone_rest_pose` 继续 blocked。
- 代码以 `24acc5b feat(换装): 增加选择驱动的共享内存预检` 提交。因 `oco -y` 已多次生成
  与 staged diff 无关的 server/PORT 标题，本节点按规则 05 §4 降级手写提交，没有改写历史。

## 进行中（下一步从这里继续）

1. 将本地真实换装脚本中的 `weighted_bone_rest_pose` 算法审计为独立、可审计的公共策略；先以
   合成模型锁定 BDEF1/2/4、SDEF、QDEF 权重布局、source/target 静止姿态差和失败边界。
2. 该策略必须由现有 `weight_transfer:part` choice group 显式选择并进入同一 preflight；不能
   隐式改变 control mode、Bone mapping、geometry fit、物理或纹理策略。
3. 本节点仍不运行 `temp/0001_换装研究/scripts/build_variants.py`，不生成真实 PMX。target
   专属清理和外部纹理复制继续留作后续独立策略，不与权重迁移一起实现。
4. 加权策略、target 清理与纹理资产动作都进入同一 selection/preflight 后，再设计旧
   `apply_plan()` 消费 validated selection/preflight 的新路径；默认只允许不存在的新输出。

## 待办

- [ ] 公开并测试 `weighted_bone_rest_pose` 权重迁移策略。
- [ ] 将 target 旧服装清理提升为独立可执行候选。
- [ ] 将外部纹理复制和冲突处理提升为独立可执行候选。
- [ ] 让 selected apply 只消费同一快照的 validated preflight，默认不覆盖输出。
- [ ] 对真实副本只读生成候选 JSON，交调用方修改/选择后再决定是否生成 PMX。
- [ ] 最终另做 PMXEditor/MMD 的透明度、穿模、骨骼、纹理和物理人工验收。

## 关键决策与上下文（恢复任务必读）

- Botan 根链与脚 IK 已由用户确认正常，不重做；Botan 物理异常只属于 todo `0007`，不得进入
  换装、权重或 IK 候选。
- Rebuilder 冻结，不修改；Saba 仅作独立验证器。本节点没有触碰两个外部仓库。
- 真实 PMX/VMD/VPD 原件和 `temp/0001_换装研究/data/outputs/` 三份既有输出只读。
  `data/` 与来源不明的未跟踪 `0011_*handoff.md` 属于用户，不触碰、不暂存。
- static、`preserve_controls`、Bone mapping、权重迁移、物理、资源资产和 geometry fit 保持
  独立候选。blocked/unrepairable 不能由旧 `approve()` 绕过。
- `preflight_pmx_operation()` 返回已验证内存模型，但不是 writer 批准；旧 `apply_plan()` 没有
  修改，selection/preflight 仍不会生成 PMX。
- `PmxOperationVariantPreflight.model_sha256` 是 canonical 语义指纹，不代表源字节布局无损。
  PMX 2.1 高层 Flip/Impulse/Soft Body 限制和可选 numpy/scipy 边界不变。
- 不调用 `oco -y`：此前多次结果与 staged diff 明显无关，符合规则 05 §4 的手写降级条件；
  不 amend/reset/重写 `c0fd2a2` 或其他历史。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_outfit_api.py -n auto -ra
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_transactions.py tests/test_api_compatibility.py tests/test_api_integration.py -n auto -ra
uv run --python 3.11.12 --no-sync python -m compileall -q pypmxvmd tests
uv run --python 3.11.12 --no-sync ruff format --check pypmxvmd/common/pmx/outfit.py tests/test_pmx_outfit_api.py
uv run --python 3.11.12 --no-sync ruff check pypmxvmd/common/pmx/outfit.py --statistics
uv run --python 3.11.12 --no-sync ty check pypmxvmd/common/pmx/outfit.py
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
git status --short
```

本节点实测：换装 `47 passed`；transaction + API compatibility/integration `45 passed`，合计
`92 passed`（均 `pytest-xdist -n auto`）。全量非 benchmark 已在语义实现上通过 `842 passed`，
benchmark 2 项由 marker 排除（981.27 秒）；收尾只做等价 lint 改写，未重复全量。compileall、
`ruff format --check`、`git diff --check` 通过。`outfit.py` ruff 为既有 70 条，测试文件为既有
4 条；ty 为旧区域 19 条，新增 preflight 区无诊断。没有运行真实构建脚本或生成 PMX。
