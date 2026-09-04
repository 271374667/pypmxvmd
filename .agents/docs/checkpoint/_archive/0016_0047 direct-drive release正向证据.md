> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0016_0047 direct-drive release正向证据.md

# 0016_0047 direct-drive release 正向证据

> 关联任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、
> `G:\CodingSpace\Project\PmxPhysicsRebuilder\.agents\docs\todo\0047_Rebuilder后续任务清单.md`
>  | 更新: 2026-09-04 | 进度: 2/4
> 最近 commit: PyPMXVMD `d698419`；Rebuilder `a31857e`（本节点实现按用户要求未提交）

## 已完成

- 在 Rebuilder `tests/test_pmx_backend.py` 扩展合成 PMX fixture，可选生成第二个动态刚体，
  并让 Spring 6DOF Joint 连接该中间刚体与终端刚体。
- 新增正向 `released_source_body_indexes` 契约测试：终端刚体由源骨骼迁移到目标骨骼，
  中间刚体解除骨骼绑定为 `-1`，其刚体记录和 Joint 两端索引保持不变。
- 证明完整计划与 Legacy PatchRecord 等价；canonical adapter 和 `convert_model()` 均完成
  strict reparse，输出字段符合计划且输入字节保持不变。
- 保留 Rebuilder 全部既有混合工作树，暂存区为空；未提交 Rebuilder，未修改或重跑 Saba，
  未写回生产 PMX、正式预设或发布物。

## 进行中（下一步从这里继续）

1. 为 direct-drive `shared_output_drives` 增加正向多刚体 fixture，验证共享输出刚体的 mode、
   bone binding、目标 Bone append removal、Legacy/canonical 完整等价和源保护。
2. 再审计非默认 `physics_amplitude` 与跨链候选拓扑的实际 PatchRecord 副作用闭包；不能完整
   映射的路径继续 `blocked`，不得切换 Legacy 默认写出。

## 待办

- Shared output 正向契约与失败矩阵。
- 非默认 amplitude、跨链候选拓扑、权重值/布局、QDEF、IK 可变长 link、Bone append
  新增/重定向和追加物理组件仍未冻结。
- 调用方明确 safety 阈值后再运行 Saba；最终仍需 PMXEditor/目标播放器人工验收。
- Rebuilder 实现继续保持未提交，除非用户明确授权。

## 关键决策与上下文（恢复任务必读）

- fixture 的终端刚体必须发生真实 bone binding 变化；若它预先已绑定目标骨骼，Legacy 会保留
  一个 before/after 相同的旧补丁，而 dual-write 诊断会按安全规则拒绝无法投影的 no-op 记录。
- 正向 fixture 因此设置终端刚体 `bone_index: 0 -> 1`，同时设置中间刚体
  `bone_index: 0 -> -1`。这不是放宽诊断，而是让测试覆盖真实迁移而非无变化写入。
- 当前闭包只覆盖已有 PMX 2.0 记录，不代表新建刚体/Joint、资源复制或任意拓扑已开放。
- Legacy 仍为生产默认；canonical 仍要求完整等价、strict reparse、源保护和 rollback。

## 验证方式

- 定向：`uv run pytest -q tests/test_pmx_backend.py -k "releases_valid_intermediate_body or complete_direct_body_drive or releasing_a_driven_or_terminal_body"`
  → `3 passed, 49 deselected`。
- Backend：`uv run pytest -q tests/test_pmx_backend.py` → `52 passed`。
- Backend/workflow：`uv run pytest -q tests/test_pmx_backend.py tests/test_pmx_workflow.py`
  → `91 passed, 1 skipped`。
- 全量：`uv run pytest -q tests` → `178 passed, 1 skipped`（397.97 秒）。
- `uv run python -m compileall -q src tests` 与 `git diff --check` 通过；diff-check 仅报告
  既有工作树的 LF/CRLF 提示。
- Saba 未修改、未重跑；最近证据仍为 `dev@ac8cc25`、`saba_ai_gtests 80 passed`、CTest `2/2 passed`。
