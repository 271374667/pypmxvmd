> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0008_0047canonical单写rollbackUI完成-handoff.md

# 0008_0047canonical单写rollbackUI完成-handoff

> 关联任务: 0047 P2/P3 Rebuilder 适配与现有拓扑 canonical 证据  |  更新: 2026-09-02  |  进度: P3 现有拓扑等价节点完成，冻结 family 继续 fail closed
> 最近 commit: PyPMXVMD `7224497`；Rebuilder `c551e0c`

## 已完成

- 已按用户授权完成 Rebuilder 0047 P2 受控写出节点；阶段 family 提交为
  `3549ef5 feat(pmx): 补全安全语义计划族`，本节点提交为
  `c551e0c feat(conversion): 增加 canonical 单写与失败回滚`。
- `ConversionParameters` 增加 `write_mode: legacy|canonical` 和
  `rollback_on_failure`；`ConversionPreferences` 通过 QSettings 持久化，默认仍为 Legacy。
- `convert_model()` 的 canonical 单写只接受 `MutationPlan` 与 Legacy PatchRecord 结果
  `equivalent` 的完整语义计划；`blocked/different` 在目标创建前拒绝，不自动回退 Legacy。
- canonical 写出使用同目录临时文件和 strict reparse；canonical 后端审计失败会清理临时目标，
  最终报告失败会恢复既有目标并清理/恢复材质资源。
- UI 设置页新增 PMX 写出模式和 Canonical 失败回滚控件；Canonical 强制保持 rollback 开启，
  转换确认和 Markdown 报告记录写出模式/后端/回滚状态。
- 新增 backend、conversion、UI、报告与回滚测试；未写回真实 PMX。
- 后续会话已在 Rebuilder canonical 后端增加前置 operation kind 能力门：只允许
  `SetBoneParent`、`SetBoneFlags`、`SetBoneIkFields`、`SetRigidBodyFields`、
  `SetJointFields` 和 `SetMaterialTexture` 进入事务。`SetBoneAppend`、`SetVertexWeights`、
  `AppendTexture/Bone/RigidBody/Joint` 与 `AddPhysicsComponent` 在目标创建前拒绝。
- 新增失败矩阵同时锁定 PMX 2.1、Soft Body 与非 Spring Joint 在目标创建前拒绝；
  Rebuilder 正式测试由 153 项增至 161 项。
- 已获用户授权调用 `G:\MMD\Saba`，并完成 Faelynn 左右小腿既有拓扑 Legacy/canonical
  对照：4 个语义操作与 8 个 Legacy 补丁为 `equivalent`，两份输出 PMX SHA-256 均为
  `b22ebccb125959ead0b133ab8ed8d87d263dbdfd805356cfc6900335e8006955`，本样本逐字节相同。
  这只是该样本证据，不能泛化为 canonical 保留源布局。
- Saba `dev@9dda025` / Bullet 3.25 对两份输出使用同一 VMD、0..120 帧、30/120 FPS、
  4 子步、重力 `(0,-98,0)`、种子 47 运行成功；忽略 `run_id` 后 121 条完整轨迹
  逐条相同，帧 0/60/120 的 PNG 逐字节相同，finite check 每帧通过。运行和审计位于
  Rebuilder `temp/0030_0047canonical运行时对照/`，未写回源 PMX。
- 追加的 canonical 隔离运行显示：无 VMD、物理开启时目标 Joint 22/23 越限 53/56 帧；
  无 VMD、物理关闭、0 帧静态基线时为 0/0。动作会放大输入拓扑/重力本身已有的越限，
  但不能据此宣称参数已通过生产物理验收。
- 受控限位 override 候选（不写 PMX）已完成：仅放宽位移为 115/110，仅放宽旋转为
  119/119，同时放宽为 112/99；三者最大冲量、接触采样、最大穿透和最大帧间位移均
  与动作基线相同。当前没有证据授权任何候选进入正式预设。

## 进行中（下一步从这里继续）

- 本节点代码尚未提交：Rebuilder 只新增
  `src/pmx_physics_rebuilder/services/pmx_backend.py` 与 `tests/test_pmx_backend.py` 修改；
  提交前按 Rebuilder 规则等待用户确认范围。不要把 `temp/0030_*` 大型运行产物加入 Git。
- 下一步优先处理运行时证据的残余风险，而不是放宽 family：Saba 控制台在每次运行都报告
  `Invalid morph index: group=0, morph=18`，但 manifest 未收录；源码定位为 Group Morph
  环检测使用 `>0`，合法索引 0 被误报。动作 run 中目标 Joint 22/23 分别有 120/119 帧越限，
  no-VMD run 仍有 53/56 帧；两边数值完全一致，所以只证明迁移等价，不证明参数达到生产验收门槛。
- 限位候选仍只停留在 `temp/0030_0047canonical运行时对照/`；若继续调参，应先固定
  目标播放器/动作验收标准，不能把 Saba 启发式 metrics 或越限计数自动转成生产参数。
- 纹理追加、肤色资源、候选直驱/权重、Bone append/新增记录、追加布局、PMX 2.1、
  Soft Body 和非 Spring Joint 继续 fail closed。

## 待办

1. 保持生产默认 `legacy`，仅在明确语义计划与等价诊断通过时使用 canonical。
2. 如需迁移新的 PatchRecord family，先建立完整副作用语义契约和失败矩阵，再补计划与回归。
3. Saba 调用已获本会话授权；后续运行仍只写独立临时目录，不得写回生产 PMX。
4. 若要把运行时等价升级为生产物理验收，需先解释/收敛目标 Joint 越限，并在目标播放器人工确认。

## 关键决策与上下文（恢复任务必读）

- 项目根目录：`G:\CodingSpace\Project\pypmxvmd`；消费方仓库：
  `G:\CodingSpace\Project\PmxPhysicsRebuilder`。
- 两仓库当前均为 `dev`。PyPMXVMD HEAD 为 `7224497`，工作树保留
  `.agents/docs/checkpoint/0001_当前进度与接手指南.md`、
  `.agents/docs/checkpoint/0006_0047P2语义入口与事务校验-handoff.md` 的已有修改，
  并新增本文件 `0008`；没有修改 PyPMXVMD 源码。
- Rebuilder HEAD 为 `c551e0c`，工作树仅保留用户既有规则、参数表、Vivian 脚本、0046 文档、
  本机配置和 `uv.lock` 等修改/未跟踪文件；不要清理、覆盖或顺手提交。
- Rebuilder 的 canonical 单写是实验/显式模式，不是源字节无损编辑；Legacy 仍是默认生产路径。
- 本轮只生成 `temp/0030_*` 审计候选和 Saba 运行产物，未覆盖输入原件、未生成生产候选。
- Saba 源码仓库为 `dev@9dda025`，已有 7 个用户修改文件；本轮只调用既有 Runner，
  未修改、清理、构建或提交 Saba 工作树。

## 验证方式

- Rebuilder 正式测试：`uv run pytest -q tests` -> `161 passed, 1 skipped`（395.17 秒）。
- 定向 backend：`38 passed`；相邻 backend/workflow/recognized/abdomen/hair/knee：
  `101 passed, 1 skipped`（379.80 秒）。
- 变更文件 Ruff、Ruff format check、compileall 与 `git diff --check` 通过。
- Saba 两个请求 validate/run/inspect 均成功；121 条轨迹忽略 `run_id` 后语义相等，
  三张预览 PNG 逐字节相同。visual metrics 均要求人工复核；Joint 越限仍是残余风险。
- 相邻回归：backend、workflow、UI、analyzer、recognized -> `109 passed, 1 skipped`；backend/UI
  定向 -> `53 passed`。
- 变更 Python 文件 `ruff`、`compileall`、`git diff --check` 通过；测试 Ruff 按项目既有约定忽略
  `E402`。
- 根目录递归 `uv run pytest -q` 仍受 `temp/0003_pypmxvmd_review` 旧版 pypmxvmd 路径污染，
  造成 canonical API 缺失；另有 1 个既有 VMD 文本枚举测试失败。该临时树未修改，不能把递归
  结果写成全绿。
