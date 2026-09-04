> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0018_0047 amplitude与跨链拒绝证据.md

# 0018_0047 amplitude 与跨链拒绝证据

> 关联任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、
> `G:\CodingSpace\Project\PmxPhysicsRebuilder\.agents\docs\todo\0047_Rebuilder后续任务清单.md`
>  | 更新: 2026-09-04 | 进度: 2/4
> 最近 commit: PyPMXVMD `22db888`；Rebuilder `a31857e`（本节点实现按用户要求未提交）

## 已完成

- 扩展合成 fixture，提供带静态支撑的终端刚体与非零 Joint limits，确保 amplitude 审计覆盖
  真实限位字节变化而不是 no-op。
- 新增非默认 `physics_amplitude=0.8` direct-drive 证据：Legacy 生成 Joint limit patch，
  但当前 semantic projection 未登记该 fixed span，dual-write 返回 `blocked`；canonical
  `convert_model()` 拒绝且目标文件不存在，源字节保持不变。
- 新增跨链候选重复分配拒绝：两个候选不能共享同一个终端刚体，计划在构建阶段抛出
  `ConversionError`，不产生输出计划。
- 本节点没有放宽 canonical 能力门，没有伪造 `SetJointFields`，没有切换 Legacy 默认；
  Rebuilder 既有混合工作树与空暂存区保留，Saba 未修改，未写回生产 PMX/正式预设/发布物。

## 进行中（下一步从这里继续）

1. 盘点剩余直接生成 `PatchRecord` 的业务服务，优先确认是否存在真实追加物理组件生产者；
   没有完整记录/引用闭包时继续 fail closed。
2. 若发现新的可迁移 family，先定义字段语义、stable ID、source precondition、before/after、
   Legacy 编译、canonical 应用和失败矩阵，再实现最小 fixture。

## 待办

- 追加物理组件生产者与引用闭包仍未冻结。
- 权重值/布局、QDEF、IK 可变长 link、Bone append 新增/重定向及任意资源复制继续 blocked。
- 非默认 amplitude 的 Joint semantic family 暂不开放；跨链候选只接受现有分配校验。
- 调用方明确 safety 阈值后再运行 Saba；最终需 PMXEditor/目标播放器人工验收。
- Rebuilder 实现继续保持未提交，除非用户明确授权。

## 关键决策与上下文（恢复任务必读）

- 非默认 amplitude 的 Legacy 行为会缩放终端刚体相连主 6DoF Joint limits；当前 canonical
  existing-record 白名单没有对应 `SetJointFields` 固定字段投影，因此报告必须是 `blocked`，
  不能通过忽略限位或猜测字节跨度伪造等价。
- 跨链候选的 body/output assignment 是全局唯一约束；同一刚体重复驱动多个输出属于不确定
  拓扑，必须在计划构建前拒绝，不能依赖后写覆盖或静默合并。
- 本节点只新增测试 fixture/拒绝证据，没有新增生产 PMX 写入能力；Legacy 仍为默认。

## 验证方式

- 定向：`uv run pytest -q tests/test_pmx_backend.py -k "non_default_amplitude or cross_chain_duplicate_body_assignment or direct_body_drive or shared_output_drive or releasing_a_driven_or_terminal_body"`
  → `5 passed, 50 deselected`。
- Backend：`uv run pytest -q tests/test_pmx_backend.py` → `55 passed`。
- 全量：`uv run pytest -q tests` → `181 passed, 1 skipped`（404.04 秒）。
- `uv run python -m compileall -q src tests` 与 `git diff --check` 通过；diff-check 仅报告
  既有工作树的 LF/CRLF 提示。
- Saba 未修改、未重跑；最近证据仍为 `dev@ac8cc25`、`saba_ai_gtests 80 passed`、CTest `2/2 passed`。
