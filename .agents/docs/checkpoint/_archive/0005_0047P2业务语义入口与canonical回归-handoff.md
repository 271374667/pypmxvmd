> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0005_0047P2业务语义入口与canonical回归-handoff.md

# 0005_0047P2业务语义入口与canonical回归-handoff

> 关联任务: 0047 P2 Rebuilder 适配层  |  更新: 2026-09-02  |  进度: 手部 IK、腹部 C17、已识别胸部、下肢与头发语义入口已完成，形状校验缺陷已修复，受控写出切换未开始
> 最近 commit: -

## 已完成

- 会话已按要求冻结；未提交、未推送、未发布，未调用 Saba/Bullet，未写回生产 PMX。
- 两个仓库均保持在 `dev`；既有用户/上一阶段工作树修改全部保留。
- Rebuilder `src/pmx_physics_rebuilder/services/hand_ik_compatibility.py` 新增
  `build_arm_ik_parent_compatibility_plan()`，将已审计的腕 IK Bone `parent_index`
  PatchRecord 转换为 `MutationPlan`/`SetBoneParent`；原 PatchRecord API 和 Legacy 默认写出不变。
- Rebuilder `tests/test_pmx_backend.py` 新增 canonical Bone parent、Spring 6DOF Joint
  限位/弹簧、Material 纹理/球面模式字段级 semantic patch 报告回归；适配器仍只开放
  `SetBoneParent`，其它 patch family 继续 fail closed。
- Rebuilder `src/pmx_physics_rebuilder/services/abdomen_physics_tuning_service.py` 新增
  `build_abdomen_physics_plan()`：复用 C17 腹部 7 条 PatchRecord 的字段校验，生成
  `SetRigidBodyFields` + `SetJointFields` 两个 canonical-only 操作；显式校验目标索引、
  名称、绑定关系和 source span，Legacy 默认写出保持不变。
- Rebuilder `src/pmx_physics_rebuilder/services/breast_physics_tuning_service.py` 新增
  `build_recognized_breast_physics_plan()`：只接受识别器确认的直接胸部目标，将已有刚体
  参数和主 Spring 6DOF Joint 限位/弹簧生成 canonical-only 语义操作；候选链、权重、碰撞
  掩码和材质修复不在该入口范围内。
- Rebuilder `tests/test_pmx_backend.py` 新增腹部语义计划 canonical strict reparse 回归；
  计划 before/after 字段、源哈希、操作种类和 `allow_lossless_patch=false` 均有断言。
- Rebuilder `src/pmx_physics_rebuilder/services/breast_physics_tuning_service.py` 新增
  `build_recognized_breast_physics_plan()`：仅接受识别器确认的直接胸部目标，将已有刚体
  质量/阻尼/接触参数和主 Spring 6DOF Joint 限位/弹簧转换为 canonical 语义操作；候选
  物理链、权重、碰撞掩码和材质修复不在该入口范围内。
- Rebuilder `tests/test_recognized_physics.py` 新增真实只读模型的胸部语义计划回归，覆盖
  目标一致性、操作种类、源哈希和 canonical-only 标记；未写出真实模型。
- Rebuilder `src/pmx_physics_rebuilder/services/lower_body_physics_tuning_service.py` 新增
  `build_lower_body_physics_plan()`：仅接受下肢拓扑识别器确认的目标，将已有臀部/大腿/小腿
  刚体参数与主 Spring 6DOF Joint 限位/弹簧生成 canonical-only 语义操作；同心臀部支点重建、
  候选链、权重和集合结构变更不在该入口范围内。
- Rebuilder `tests/test_pmx_workflow.py` 新增 Yuno 下肢计划回归，覆盖目标索引集合、源哈希、
  canonical-only 标记和过期目标拒绝；未写出真实模型。
- Rebuilder `src/pmx_physics_rebuilder/services/hair_physics_tuning_service.py` 新增
  `build_hair_physics_mutation_plan()`：复用已求解的头发模态计划，仅将已有刚体线性/角阻尼
  与主 Joint 角弹簧转换为 canonical-only 语义操作；头发拓扑、跨链关节和其它字段不在范围内。
- Rebuilder `tests/test_hair_physics_tuning_service.py` 新增千咲真实只读模型的头发语义计划回归，
  覆盖 body/joint 目标集合、源哈希和 canonical-only 标记；未写出真实模型。
- 真实胸部 canonical 临时写出首次暴露 PyPMXVMD 形状校验缺陷：合法 Sphere 的未使用 Y/Z
  尺寸为 0 时被事务误拒。PyPMXVMD `transaction.py` 现按 Sphere/Capsule/Box 实际消费的
  尺寸轴校验，新增组件回归并记录 `.agents/docs/questions/0002_canonical刚体形状尺寸校验误拒球形原件.md`。
- Rebuilder 真实胸部 canonical 计划已在临时目录成功写出并 strict 重解析，源 PMX 未变化；
  输出字段与计划 after 值逐项核对通过。
- Rebuilder 下肢 canonical 计划已在 Yuno 上生成 12 个操作；另在 Vivian 上尝试临时 canonical 写出时，
  因源模型已有 `bones[224].inherit_parent_index == 224` 自引用而被 PyPMXVMD 全模型事务
  安全拒绝。未绕过该拒绝，未写回源文件；下肢 canonical strict reparse 仍待合法源模型。
- 已盘点 `conversion_service._build_patches()` 的主要生成族：候选直驱/子树权重与追加标志、
  胸部/臀腿/头发/腹部刚体与 Joint 参数、胸部碰撞掩码、脚/膝/脚尖 IK 限位、材质纹理与
  皮肤修复。除腹部本轮入口外，其余仍保留原 PatchRecord 生成，原因是涉及顶点权重、变长
  字段、材质资源或尚未建立逐字段 semantic before/after 回归，未作猜测性转换。
- PyPMXVMD `pypmxvmd/common/pmx/transaction.py` 修复 `update_material_texture()`：
  纹理索引变更后同步 `texture_path`/`sphere_path`，`-1` 哨兵映射为空字符串。
  `tests/test_pmx_transactions.py` 已加入对应事务回归。
- 已记录缺陷复盘：`.agents/docs/questions/0001_canonical材质纹理事务派生路径未同步.md`。

## 进行中（下一步从这里继续）

- 业务服务尚未切换默认写出到 `MutationPlan`；当前仅完成手部 IK `SetBoneParent`、腹部
  C17 `SetRigidBodyFields`/`SetJointFields`、已识别胸部直接物理、下肢已有物理记录和头发
  已求解字段的显式计划构造入口。
- 腹部入口尚未接入 `conversion_service` 的默认流程；Legacy 字节补丁仍是唯一默认写出，
  没有 dual-write、配置开关或 rollback。
- 不要把 Joint/Material canonical 回归误解为 PatchRecord 适配器已开放这些语义；当前
  PatchRecord -> MutationPlan 映射白名单仍只有精确 Bone `parent_index`。
- 不要把 Material semantic report 的 `lossless_supported=false` 误报为失败；纹理索引
  当前没有登记固定宽度 source span，因此报告应保留 canonical-only 原因。

## 待办

1. 继续盘点 recognized physics、lower body、hair 和其它兼容性服务的 PatchRecord 生成点；
   每次只转换有明确 semantic kind、字段校验和回归证据的 family，未知操作继续拒绝。
   腹部 C17 已完成入口但尚未接入默认转换。
2. 设计业务配置开关、dual-write 报告、单写切换和 rollback；未经用户明确授权不改变默认路径。
3. 如需扩大 Joint/Material 语义操作，先补字段级 before/after、版本边界、回滚和 canonical
   strict reparse 证据，再决定是否开放适配器白名单。
4. 继续目标 MMD/渲染器人工验收；当前仍无播放器/Saba/Bullet 动态验证、候选 PMX 或 VMD。

## 关键决策与上下文（恢复任务必读）

- PyPMXVMD：`G:\CodingSpace\Project\pypmxvmd`；当前分支 `dev`，基线记录为 `08f6300`，
  工作树包含既有修改与本轮修改。Rebuilder：`G:\CodingSpace\Project\PmxPhysicsRebuilder`；
  当前分支 `dev`，相对 `origin/dev` ahead 4（最新用户提交 `cd735f4`），工作树包含既有修改与本轮修改。
- Rebuilder `MutationPlan` 通过源 SHA、显式索引 target、before/after、reason、confidence
  进行审计；canonical-only 视图没有可猜测的源 offset。Legacy 仍是默认写出后端。
- `compile_mutation_plan()`/`LegacyBytePatchBackend.compile_plan()` 当前只接受注册且等长的
  Bone `parent_index` PatchRecord；变量长度、未知 offset、陈旧 before bytes、其它 family 均拒绝。
- canonical 后端已有显式 `SetJointFields`/`SetMaterialTexture` 执行能力，但本阶段只补回归
  和报告；腹部入口直接生成 `SetRigidBodyFields`/`SetJointFields`，没有扩大 PatchRecord
  适配范围或引入业务配置切换。
- 本轮没有修改生产 PMX、真实语料或生成候选输出；测试输出均使用临时路径。

## 验证方式

- Rebuilder：`uv run pytest -q -ra tests/test_pmx_backend.py tests/test_hand_ik_compatibility.py`
  -> `18 passed`（此前基线）。
- Rebuilder 本轮定向：`uv run pytest -q -ra tests/test_pmx_backend.py
  tests/test_abdomen_physics_tuning_service.py tests/test_hand_ik_compatibility.py`
  -> `23 passed`。
- Rebuilder 相邻服务：backend/hand/physics analyzer/recognized/hair/knee/abdomen/shadow/
  skin/oily/untextured 集合 -> `75 passed`（最终代码状态）。
- Rebuilder 扩展相邻 workflow：上述集合加 `tests/test_pmx_workflow.py` -> `113 passed, 1
  skipped`；跳过项为本机缺少外部 Ellen PMX。
- Rebuilder：`uv run python -m compileall -q src tests` 通过；`uvx black --target-version py311
  --check src/pmx_physics_rebuilder/services/abdomen_physics_tuning_service.py
  tests/test_pmx_backend.py` 和对应 `isort --check-only --profile black` 通过；本轮未运行
  全局 mypy；`uvx mypy --follow-imports=skip` 对 `abdomen_physics_tuning_service.py` /
  `pmx_backend.py` 两文件通过。
- PyPMXVMD：`uv run pytest -p no:xdist -o addopts='' -q -ra tests/test_pmx_transactions.py
  tests/test_pmx_material_editing.py` -> `58 passed`（此前基线）；本轮
  `uv run --python 3.11.12 --no-sync pytest -p no:xdist -o addopts='' -q -ra
  tests/test_pmx_physics_components.py tests/test_pmx_transactions.py` -> `33 passed`。
- PyPMXVMD 本轮扩展：上述命令加 `tests/test_pmx_material_editing.py` -> `76 passed`；
  compileall、Black/isort 和 `git diff --check` 通过。
- PyPMXVMD：`uv run python -m compileall -q pypmxvmd tests`、`git diff --check`、
  `python .../newdoc.py --root . check` 通过。
- Rebuilder 显式 `-n auto` 不可用（该仓库环境 pytest 未注册 xdist 参数）；已用默认单进程
  定向回归验证。全仓回归、benchmark、Saba/Bullet 和播放器验收未运行。
