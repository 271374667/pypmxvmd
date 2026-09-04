> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0007_0047P2安全语义family完成-handoff.md

# 0007_0047P2安全语义family完成-handoff

> 关联任务: 0047 P2 Rebuilder 适配层  |  更新: 2026-09-02  |  进度: P2 受控 canonical 单写、rollback 与 UI 配置完成
> 最近 commit: PyPMXVMD `7224497`；Rebuilder `c551e0c`

## 已完成

- 阶段提交已生成：PyPMXVMD 功能 `651d897`、checkpoint `7224497`；Rebuilder 适配层
  `8f41c2f`。均位于 `dev`，均未推送。
- Rebuilder 已有 `DualWriteDiagnosticConfig` / `DualWriteDiagnosticReport`、conversion 计划
  聚合器，以及只在内存中比较 `MutationPlan` 固定字段投影与 Legacy PatchRecord 结果的接口。
- 已迁移显式计划：手部父级、去油光 Material、腹部 C17、已识别胸部、下肢已有记录、头发、
  膝 IK、胸部碰撞掩码和臀部支点；这些固定字段已与 Legacy 结果对照。
- 已新增 `SetBoneIkFields` 及脚尖/足/膝 IK 计划。脚尖/足 IK 的 canonical 语义可表达，但 Legacy
  删除限位记录会改变长度，报告保持 `blocked`；膝 IK 固定字段为 `equivalent`。
- 合成 IK canonical 临时输出 strict reparse 通过；合法 Yuno PMX 2.0 + Spring 6DOF 下肢计划
  canonical 临时输出 strict reparse 通过，源哈希不变。
- 失败矩阵已覆盖：诊断 `different/blocked` 不改变默认 Legacy 输出；报告构造失败在目标创建前
  中止；没有 canonical 自动回退或第二份生产输出。
- 已完成受控写出：`ConversionParameters`/`ConversionPreferences` 持久化 `legacy`/`canonical`
  与 rollback；canonical 只接受与 Legacy 结果 `equivalent` 的完整计划，输出先写临时文件并
  strict reparse，后端审计或最终报告失败会清理/恢复目标和资源，不回退 Legacy。

## 进行中（下一步从这里继续）

- 用户要求交接，开发已冻结。Rebuilder 在 `8f41c2f` 后有 9 个 0047 P2 完成态文件尚未提交：
  `services/{__init__,pmx_backend,conversion_service,foot_ik_compatibility,breast_collision_service,lower_body_physics_tuning_service}.py`
  和 `tests/{test_pmx_backend,test_knee_ik_compatibility,test_pmx_workflow}.py`。
- 下一会话先核对两个仓库 status。不要把 Rebuilder 其它已有修改/未跟踪文件混入 0047；本阶段
  完成态已提交为 `3549ef5` 与 `c551e0c`。
- P2 受控写出节点已完成。后续若要迁移纹理追加、候选直驱/权重、追加布局或进入 Saba/Bullet，
  仍需独立语义契约与明确授权；默认继续 Legacy。

## 待办

1. 评估 canonical 单写在更多已迁移 family 上的扩展；继续保持默认 `legacy`，失败不回退 Legacy。
2. 纹理追加、肤色资源、候选直驱、子树权重和追加布局不能拆成遗漏副作用的局部计划；需独立
   完整语义契约后才能迁移，当前继续 fail closed。
3. 目标播放器/Saba/Bullet 动态验证未开始；只有用户明确授权后才能进入，不得写回生产 PMX。

## 关键决策与上下文（恢复任务必读）

- canonical writer 是语义 round-trip，不是源字节无损编辑。PMX 2.1、Soft Body、非 Spring
  Joint 仍在 Rebuilder P2 边界外。
- Legacy 始终是默认且唯一生产写出。dual-write 目前仅生成报告，不调用 canonical `apply()`。
- 真实输入只读；本轮所有 canonical 输出均位于 pytest/系统临时目录。未调用 Saba/Bullet。
- Vivian canonical 下肢输出仍因原模型已有 `bones[224].inherit_parent_index == 224` 自引用而拒绝；
  未绕过、未修复原件。Yuno 合法语料已补足 strict reparse 证据。
- Rebuilder 工作树还保留用户的规则、0041 参数表、Vivian 脚本、本机配置、0046 文档和 uv.lock；
  均不得清理或顺手提交。
- PyPMXVMD 源码工作树在阶段提交后保持干净；交接时仅 0001/0006/0007 checkpoint 有未提交更新。

## 验证方式

- PyPMXVMD 提交前定向：`82 passed`（`-n auto`，物理组件/事务/legacy patch/document/API）；
  Black、isort、compileall 通过。
- Rebuilder 阶段提交前：相邻集合 `94 passed, 1 skipped`。
- Rebuilder 完成剩余 family 后：相邻集合 `97 passed, 1 skipped`，包含合成 IK canonical 与 Yuno
  下肢 canonical 临时 strict reparse。
- Rebuilder canonical/rollback/UI 节点：backend、workflow、UI、analyzer、recognized 相邻集合
  `109 passed, 1 skipped`；backend/UI 定向集合 `53 passed`；ruff、compileall、diff-check 通过。
- Rebuilder 变更文件 ruff、compileall、`git diff --check` 通过。项目 `uv` 环境没有 black/isort；
  借用 PyPMXVMD 环境检查时发现 Rebuilder 既有格式基线不一致，因此未跨文件格式化。
