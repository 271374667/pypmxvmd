# 0006_PyPMXVMD第一阶段 AI 操作层路线

> 状态: 进行中 | 优先级: 最高 | 创建: 2026-09-04 | 完成: -
> 关联 checkpoint: `.agents/docs/checkpoint/0031_换装selected apply与纹理原子发布-handoff.md`
> 战略依据: `.agents/docs/knowledge/software/0004_三项目战略路线_以PyPMXVMD为主线.md`

## 背景

项目目标已从“把 Rebuilder 的后端迁移到 PyPMXVMD”调整为：先把 PyPMXVMD 做成可由
AI 调用的 PMX/VMD/VPD 编辑层，逐步覆盖 PMXEditor 的代码层能力。Rebuilder 在
PyPMXVMD 足够成熟之前冻结，Saba 当前只作为独立验证器，不再扩展优化选项。

所有真实模型和动作只读；每个请求先生成可审计候选，调用方选择后才允许应用到新输出路径。
格式层与推断层都放在 PyPMXVMD 仓库内，但模块边界必须清楚：格式层负责解析、语义模型、
事务、引用闭包、验证与写出；推断层负责诊断、映射、候选和置信度，不能把猜测伪装成格式事实。

## 第一阶段目标与顺序

### 1. 损坏 IK 自动恢复（最高优先级）

- 建立 `diagnose -> propose candidates -> caller edits/selects -> apply` 的 Python API。
- 以狮白牡丹损坏模型为主样本，以 TDA 和 Fubuki 都作为健康参考；候选修复版本仅作差异样本，
  不能当作黄金答案。
- 使用 `PV809_ANU_P1_00_out.vmd` 检查完整 IK 及根位移；全角色根位移不动必须单独诊断，
  不能只归因于脚部 IK。根位移按健康基线比较非零、方向和时序等相对轨迹，不要求跨模型
  绝对 PMX 单位完全相同。
- 覆盖骨骼 parent/append/IK target/link/limit、显示状态、中心/全ての親及 VMD 名称映射，
  并为无法安全推断的情况保留 `unrepairable` 候选与证据。

### 2. 换头、换衣服与权重迁移

- 资源复制、材质/Toon/Sphere 路径、骨骼映射、顶点权重迁移和 Morph/Display Frame 依赖闭包。
- 支持静态烘焙与保留控制面板两种候选，不覆盖输入模型。

### 3. PMXEditor 常用编辑 API 全面覆盖

- PMX 2.0/2.1、Soft Body、Morph、Display Frame、VMD/VPD。
- 模型合并、拆分、删除、重排；任意资源复制；复杂权重值/布局、QDEF、可变长 IK link；
  以及 Python API 可表达的材质、骨骼、刚体、Joint 操作。

### 4. 空物理模型自动生成

- 从骨骼/几何/权重推断完整刚体、Joint 与骨骼拓扑。
- 任意新增物理组件均以候选形式输出，记录来源、置信度、引用闭包和运行时验证状态。

## 统一验收标准

- 输出可由 PMXEditor v0.2.2.2 64-bit 重新打开。
- 修改区域与 PMXEditor 保存结果语义一致；未修改区域尽可能保留源字节，不能把 canonical
  全量重写描述成字节无损。
- 输出可被 MikuMikuDance 或同类播放器读取并正常播放；Saba 优先做结构/动作验证，最终仍需
  目标播放器人工确认。
- 每个候选都提供 dry-run、计划 JSON、候选字段可编辑入口和差异报告；调用方自行选择候选。

## 阻塞 / 依赖

- 真实语料只读且不提交；输出只写 `temp/` 下独立候选目录。
- Saba 不是写出器，不新增优化参数或把启发式指标升级为生产批准。
- Rebuilder 在本路线完成前不修改；其长期目标只记录在自身 todo。

## 完成记录

- 2026-09-04：用户确认本路线及优先顺序；尚未开始实现。
- 2026-09-04：完成首轮五输入只读诊断，证据见
  `.agents/docs/explore/0002_狮白牡丹IK与根位移只读诊断.md`。根位移根因定位为损坏模型
  缺失 VMD 实际驱动的 `センター`；脚部 IK 单独保留“大腿 link 去限位”候选，尚未实现
  诊断 API、生成修复候选或执行运行时验收。
- 2026-09-04：完成公开只读 `diagnose_pmx_motion()`（`305e2fe`），报告分离根位移、精确
  名称映射、IK target/link/limit/parent/append、PMX Display Frame 与 VMD display/IK 开关；
  合成/API 定向 `35 passed`，IK/VMD/parser 扩展集合 `85 passed`。真实输入仅作本地只读
  smoke 且哈希不变；尚未生成修复候选或执行 Saba/MMD 运行时验收。
- 2026-09-04：完成公开只读 `propose_pmx_motion_repairs()`（`618d820`），以不可变
  `pypmxvmd-motion-repair-plan/v1` 输出稳定 ID、定性置信度、source guard、前置条件、
  before/after edit、证据、依赖/冲突和 blocked/unrepairable 原因。根链、显式名称映射、
  左右脚 IK 限位均为独立候选；名称映射不自动选择目标。合成/API 定向 `43 passed`；
  四模型真实只读 smoke 与登记结论一致且输入哈希不变。尚未实现选择、apply 或运行时验收。
- 2026-09-04：完成候选 copy-on-write 编辑与显式选择协议（`521219c`）。调用方只能覆盖
  `edit.after`，选择时校验计划身份、PMX/VMD source hash、字段 precondition、冲突和依赖；
  blocked 名称映射需显式提供唯一、可平移且连接身体锚点的目标，仍禁止
  `センター -> 全ての親`。定向 `51 passed`，真实选择 smoke 保持全部输入哈希不变；
  尚未实现 apply 或运行时验收。该提交标题由 `oco -y` 错误生成，未获许可不改写历史。
- 2026-09-04：完成受保护 `apply_pmx_motion_repairs()` 的合成验证（`f92cca9`）。apply 绑定 selection、
  plan、diagnostic fingerprint 与 PMX/VMD hash，只向不存在的新 `.pmx` 路径排他发布；
  事务内完成根链/左右脚 IK 修改、集中验证、canonical 编码与 strict reparse，返回具体
  before/after diff。名称映射作为 runtime 数据返回且不写 VMD。定向 `61 passed`；尚未
  对真实 Botan 生成新输出或执行 Saba、PMXEditor/MMD 验收。
- 2026-09-04：完成 Botan 受限兼容写出和 Saba 五点轨迹验证（`d8379b5`）。validator
  继续拒绝规格禁止的 Group-to-Group Morph；apply 仅在源模型全部问题均属该既有违规时
  重建 Bone section，保留并报告违规，Bone index 需扩宽则拒绝。显式选择根链和左右脚 IK
  后生成独立新输出，源 PMX/VMD hash 不变；Saba 关闭物理验证原件 `腰` 五点相对位移全零，
  修复输出 `腰/センター/グルーブ` 同步接收根轨迹。定向组合 `148 passed`；PMXEditor/MMD
  人工加载、膝朝向、足底接触和整段视觉验收仍待用户执行。
- 2026-09-04：首个输出被 PMXEditor 否决：末尾追加的 `グルーブ(276)` 成为低索引
  `腰(2)` 的同层 parent，PMXEditor 中根骨到原点且身体不随 `センター` 移动；Saba 的递归
  更新掩盖了该问题。`51bc758` 已把新增根控制骨和既有全局父骨后代的变形层调整纳入显式
  候选 diff、stale guard、选择校验和 apply，真实修正输出静态顺序及 Saba 回归通过。
  定向组合 `149 passed`；修正输出仍待 PMXEditor/MMD 人工验收，不能据此批准脚 IK 候选。
- 2026-09-04：用户确认变形顺序修正输出的 IK 已正常，路线第 1 项完成当前验收。物理异常
  明确延后并独立登记为 `.agents/docs/todo/0007_Botan物理异常后续诊断.md`；主路线下一项
  转入换头/换衣服与权重迁移。
- 2026-09-04：完成路线第 2 项首个只读差距审计。Phase 0.5-6 的依赖/提取/绑定/烘焙/组装
  底层能力继续复用；缺口收敛为 `PmxOperationPlan` 尚无多候选、copy-on-write 编辑和显式
  selection，真实换装脚本的加权静止姿态迁移、target 清理和纹理复制也尚未进入计划协议。
  审计未生成或覆盖 PMX，Botan 物理、Rebuilder 和 Saba 均未混入。
- 2026-09-04：`76ac541` 完成换装 proposal/edit/select 首个代码节点。`assemble_variants` 计划现生成六类
  独立候选、稳定 identity 和 choice group；Bone binding 支持同一 source Bone 的多个 target
  候选及受限显式编辑。选择会校验计划内容、source/target hash、precondition、基数、依赖与
  冲突，且不调用 writer。现有 `apply_plan()` 暂不消费 selection。
- 2026-09-04：`24acc5b` 完成 selection 驱动的共享内存 preflight。新公开
  `preflight_pmx_operation()` 重验 plan/selection/source guard/hash/precondition，复用既有
  analyze/extract/bind/bake/fit/assemble 和 strict round-trip，返回实际计数、Bone/资源动作、
  阻断诊断、语义 hash 与稳定 dry-run fingerprint；每个 variant 从同一 target 快照独立开始，
  不创建目录或写 PMX。该节点尚未实现的独立策略由后续节点继续补齐。
- 2026-09-04：`269a224` 将 `weighted_bone_rest_pose()` 提升为公共 translation-only 策略，
  通过 `weight_transfer:part` 显式选择进入同一 preflight。合成模型覆盖 BDEF1/2/4、SDEF、
  QDEF、静止姿态差、未映射父链继承和非法布局/映射/数值/cycle；报告记录输入快照、Bone
  delta、权重模式/和与影响计数。RigidBody/Joint 不由权重策略移动，物理选择保持独立。
  target 清理、外部纹理复制和旧 apply 接线当时仍 blocked；target 清理已由后续节点完成。
- 2026-09-04：`e6f72bf` 将 target Material/Face/Vertex/Morph 与依赖闭合的 Bone/Rigid Body/Joint
  清理提升为独立 `target_cleanup:part` 候选，并接入同一共享内存 preflight。合成模型覆盖
  共享资源保留、孤立 Vertex、Material Morph/Soft Body 引用、stale guard 和 fail-closed；
  清理报告记录删除索引与前后计数。
- 2026-09-04：`4be18de` 将外部纹理处理提升为独立 `resource_assets:part` 候选并接入共享
  preflight。合成模型覆盖显式 source/target asset roots、缺失/路径边界/符号链接、来源内容
  冲突、目标文件/目录冲突、`error`/`keep`/`rename_and_report`、流式哈希缓存和输出保护；预检
  只生成复制计划，不创建目录、复制纹理或写 PMX。下一步让旧 apply 消费同一 validated
  preflight 并执行受保护复制；当前交接见
  `.agents/docs/checkpoint/0031_换装selected apply与纹理原子发布-handoff.md`。
- 2026-09-06：插入的 PMX 解析与材质修复性能任务由 `adc58e2`、`8bef823`、`19217aa`
  完成，Rebuilder 接入及正式测试隔离由 `7ae951f`、`f89595b` 完成。真实 Remielle White
  的三入口语义、65,982 个 Body 独立顶点、60,000/7,071 分批、strict reparse、源哈希和
  非 Material 语义均通过验收；主线现返回 selected apply 与纹理原子发布。
