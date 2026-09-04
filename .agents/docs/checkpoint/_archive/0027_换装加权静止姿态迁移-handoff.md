> 归档时间: 2026-09-04  |  归档原因: 加权静止姿态迁移节点已完成，由0028目标清理候选交接取代  |  原路径: .agents/docs/checkpoint/0027_换装加权静止姿态迁移-handoff.md

# 0027_换装加权静止姿态迁移-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`、
> `.agents/docs/todo/0003_换装API补齐实施计划.md`  |  更新: 2026-09-04  |
> 进度: proposal/edit/select、共享内存 preflight 与公共权重迁移完成，target 清理待实现
> 最近代码 commit: `269a224`

## 已完成

- 审计 `temp/0001_换装研究/scripts/build_variants.py` 的本地
  `_retarget_upper_clothing()`，将其加权 Bone 静止位置差算法提升为公开
  `weighted_bone_rest_pose()`，并从 `pypmxvmd.common.pmx` 和顶层 `pypmxvmd` 导出。
- 算法只处理 translation：mapped Bone 使用 target-source 静止位置差，未映射 Bone 继承最近
  mapped parent 的 delta，未映射 root 使用零；Vertex 使用原权重的 delta 加权和，Bone
  position 同步平移。权重模式、系数、法线、Morph offset 和其他 section 不被改写。
- BDEF1/BDEF2/BDEF4/SDEF/QDEF 均逐布局校验；QDEF 仅允许 PMX 2.1。允许零权重 `-1`
  sentinel，拒绝错误行数、非法索引、非有限/越界权重、和不为 1、非法 mapping、非有限静止
  位置、缺失 SDEF C/R0/R1、parent 越界与 cycle。
- SDEF C/R0/R1 与对应 Vertex 使用同一加权 delta，保持四者相对偏移。RigidBody 与 Joint
  明确保留原值并在报告记为 unchanged，避免 weight-transfer 选择隐式执行 physics 策略。
- 返回报告包含 source/target 快照、显式 source-to-target mapping、每个 Bone delta、权重模式
  计数/权重和、受影响 Vertex/SDEF/Bone 数、零物理影响数和 strict round-trip 证据；输入
  `PmxPartResult` 的既有 section mapping 会保留。
- `weight-transfer:part:weighted-bone-rest-pose` 已由 blocked 提升为 proposed，选择校验接受该
  模式；preflight 在 bind 后、bake/geometry fit 前执行一次，并将报告复用到各独立 variant。
  preflight schema 升到 `pypmxvmd-operation-preflight/v2`。
- 代码节点已提交为 `269a224 feat(换装): 增加可审计加权静止姿态迁移`。按既有记录，`oco -y`
  多次生成与 staged diff 无关的 server/PORT 标题，本节点依规则 05 §4 直接手写提交信息。

## 进行中（下一步从这里继续）

1. 将 target 旧服装的安全清理提升为独立、可审计候选；先审计真实脚本 `_sanitize_target()`，
   以合成模型锁定 Material/Face/Vertex、Morph/Frame、Bone/RigidBody/Joint 的删除闭包、共享资源
   保留和 fail-closed 边界。
2. 清理策略必须使用自己的 choice group/显式选择并进入同一 preflight；不得隐式改变 control
   mode、Bone mapping、weight transfer、physics、resource assets 或 geometry fit。
3. 本节点仍不运行 `temp/0001_换装研究/scripts/build_variants.py`，不生成真实 PMX。外部纹理
   复制继续留作再下一个独立策略；旧 `apply_plan()` 暂不接 selection/preflight。

## 待办

- [ ] 将 target 旧服装清理提升为独立可执行候选。
- [ ] 将外部纹理复制和冲突处理提升为独立可执行候选。
- [ ] 让 selected apply 只消费同一快照的 validated preflight，默认不覆盖输出。
- [ ] 对真实副本只读生成候选 JSON，交调用方修改/选择后再决定是否生成 PMX。
- [ ] 最终另做 PMXEditor/MMD 的透明度、穿模、骨骼、纹理和物理人工验收。

## 关键决策与上下文（恢复任务必读）

- Botan 根链与脚 IK 已由用户确认正常，不重做；Botan 物理异常只属于 todo `0007`。Rebuilder
  冻结，Saba 仅作独立验证器，本节点均未触碰。
- 真实 PMX/VMD/VPD 原件和既有 outfit 输出只读。本节点只读取真实换装脚本，没有运行它，
  没有生成 PMX。未跟踪 `data/` 与来源不明 `0011_*handoff.md` 属于用户，未触碰、未暂存。
- static、`preserve_controls`、Bone mapping、weight transfer、physics、resource assets 与
  geometry fit 是独立候选。`weighted_bone_rest_pose` 依赖已经显式选择的 mapping 来计算，
  但不改变 mapping 选择；它也不移动刚体/Joint，物理对齐必须另行候选化。
- 当前 SDEF 契约是 C/R0/R1 与 Vertex 同移以保持相对偏移；没有通过真实运行时姿态证明旋转
  变形等价，因此只声明 translation-only 静止姿态迁移，不描述为通用蒙皮重算。
- preflight 仍只返回内存模型和语义 hash，不是 writer 批准。target 清理、纹理复制和 selected
  apply 尚未实现；不得用旧 `approve()` 绕过 blocked/unrepairable 或选择验证。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_outfit_api.py tests/test_pmx_transactions.py tests/test_api_compatibility.py tests/test_api_integration.py -n auto -ra
uv run --python 3.11.12 --no-sync python -m compileall -q pypmxvmd tests
uv run --python 3.11.12 --no-sync ruff format --check pypmxvmd/__init__.py pypmxvmd/common/pmx/__init__.py pypmxvmd/common/pmx/outfit.py tests/test_pmx_outfit_api.py
uv run --python 3.11.12 --no-sync ruff check pypmxvmd/common/pmx/outfit.py --statistics
uv run --python 3.11.12 --no-sync ruff check tests/test_pmx_outfit_api.py --statistics
uv run --python 3.11.12 --no-sync ty check pypmxvmd/common/pmx/outfit.py
python C:\Users\Administrator\.codex\skills\project-ai-normalize\scripts\newdoc.py --root G:\CodingSpace\Project\pypmxvmd check
git diff --check
git status --short
```

实测聚焦组合为 `108 passed`（`pytest-xdist -n auto`），换装 API 单文件为 `63 passed`；
compileall、四文件 ruff format check 与 `git diff --check` 通过。`outfit.py` ruff 保持既有
70 条，测试文件保持既有 5 条；ty 为旧区域 19 条，新增策略/preflight 区无诊断。没有运行
全量、benchmark、真实构建脚本、Saba/PMXEditor/MMD 或生成 PMX。
