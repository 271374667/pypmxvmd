> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0017_0047 shared-output 正向证据.md

# 0017_0047 shared-output 正向证据

> 关联任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、
> `G:\CodingSpace\Project\PmxPhysicsRebuilder\.agents\docs\todo\0047_Rebuilder后续任务清单.md`
>  | 更新: 2026-09-04 | 进度: 2/4
> 最近 commit: PyPMXVMD `aa4cf9c`；Rebuilder `a31857e`（本节点实现按用户要求未提交）

## 已完成

- 扩展 Rebuilder 合成 fixture：可选增加 `shared` 骨骼（位移追加、源骨骼为 `root`）和
  BDEF2 顶点引用；复用第二个刚体作为共享输出辅助刚体。
- 新增 `shared_output_drives` 正向契约：终端刚体真实迁移到 `child`，共享辅助刚体从
  mode 2 改为 mode 1 并绑定到 `shared`，`child` 与 `shared` 的追加记录均清除。
- Legacy PatchRecord 与 MutationPlan 完整等价；canonical adapter 和 `convert_model()` 均
  strict reparse，输入字节保持不变，BDEF2 引用仍指向共享骨骼。
- 保留 Rebuilder 全部混合工作树，暂存区为空；未提交 Rebuilder，未修改或重跑 Saba，
  未写回生产 PMX、正式预设或发布物。

## 进行中（下一步从这里继续）

1. 审计非默认 `physics_amplitude` 在 direct/shared output 计划中的实际 Joint PatchRecord
   副作用；只有完整 semantic closure 才能解除 canonical blocked。
2. 盘点跨链候选拓扑，分别覆盖可证明等价和必须 fail closed 的边界，不切换 Legacy 默认写出。

## 待办

- 非默认 amplitude 与跨链候选拓扑契约/拒绝矩阵。
- 权重值/布局、QDEF、IK 可变长 link、Bone append 新增/重定向和追加物理组件仍未冻结。
- 调用方明确 safety 阈值后再运行 Saba；最终仍需 PMXEditor/目标播放器人工验收。
- Rebuilder 实现继续保持未提交，除非用户明确授权。

## 关键决策与上下文（恢复任务必读）

- `shared_output_drives` 只允许已有共享骨骼、已有动态刚体和已有 Spring 6DOF Joint 记录；
  本节点没有开放追加刚体、追加 Joint、资源复制或集合重排。
- 共享输出必须清除其现有 Bone append，且辅助刚体的 mode/bone binding 变化要与 Legacy
  PatchRecord 一一对应；BDEF2 顶点引用仅作为未改动的引用闭包背景。
- Legacy 仍为生产默认；canonical 仍要求完整等价、strict reparse、源保护和 rollback。

## 验证方式

- 定向：`uv run pytest -q tests/test_pmx_backend.py -k "direct_body_drive or shared_output_drive or releasing_a_driven_or_terminal_body"`
  → `3 passed, 50 deselected`。
- Backend：`uv run pytest -q tests/test_pmx_backend.py` → `53 passed`。
- 全量：`uv run pytest -q tests` → `179 passed, 1 skipped`（399.42 秒）。
- `uv run python -m compileall -q src tests` 与 `git diff --check` 通过；diff-check 仅报告
  既有工作树的 LF/CRLF 提示。
- Saba 未修改、未重跑；最近证据仍为 `dev@ac8cc25`、`saba_ai_gtests 80 passed`、CTest `2/2 passed`。
