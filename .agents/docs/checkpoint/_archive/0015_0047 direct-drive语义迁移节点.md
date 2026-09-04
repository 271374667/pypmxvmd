> 归档时间: 2026-09-04  |  归档原因: 已被第一阶段 AI 操作层路线及最新交接取代  |  原路径: .agents/docs/checkpoint/0015_0047 direct-drive语义迁移节点.md

# 0015_0047 direct-drive 语义迁移节点

> 关联任务: `.agents/docs/todo/0005_0047_PyPMXVMD后续任务清单.md`、
> `G:\CodingSpace\Project\PmxPhysicsRebuilder\.agents\docs\todo\0047_Rebuilder后续任务清单.md`
>  | 更新: 2026-09-04 | 进度: 1/4
> 最近 commit: Rebuilder `a31857e`；本节点实现未提交（按用户要求）

## 已完成

- 从 `0014_0047三项目后端迁移交接-handoff.md` 继续，核对三仓库均在 `dev`：
  PyPMXVMD `da91b23`（仅用户既有未跟踪 0011 交接文件）、Rebuilder `a31857e`（暂存区为空，
  保留全部混合工作树修改）、Saba `ac8cc25`（干净）。未执行 reset、checkout、clean 或 push。
- 盘点 Rebuilder 仍直接生成 `PatchRecord` 的路径。权重值/布局、QDEF 和 IK 可变长 link
  没有完整可冻结的生产者，继续 fail closed；候选 direct-drive 则已有完整的现有记录闭包。
- 在 `src/pmx_physics_rebuilder/services/conversion_service.py` 增加 direct-drive 语义计划：
  终端/共享刚体的 mode 与 bone binding、validated intermediate body release，以及已有
  Bone append removal 均带 stable operation ID、source SHA-256、before/after 和 confidence。
  Legacy 仍是默认，canonical 只在完整等价报告、strict reparse、源保护和 rollback 下写出。
- 在 `tests/test_pmx_backend.py` 增加 direct-drive plan/convert canonical 回归和 unsafe release
  拒绝矩阵；未改动 Saba、PyPMXVMD 解析器或生产 PMX/正式预设。

## 进行中（下一步从这里继续）

1. Rebuilder 仍未提交本轮混合工作树。下一步先按 diff 精确拆出一个可独立验证的正向
   `released_source_body_indexes` 多刚体 fixture，证明 release operation 的 Legacy/canonical
   等价、strict reparse、源保护和 rollback；不得把用户既有规则、参数表、脚本、本机配置、
   `uv.lock` 等混入提交。
2. 若正向 release 证据通过，再盘点 direct-drive 的 shared output、非默认 amplitude 和跨链
   候选拓扑；不完整的副作用闭包继续 blocked，不切换默认写出。

## 待办

- 正向中间刚体 release fixture 与 canonical/Legacy 等价回归。
- 仍未冻结的权重值/布局、QDEF、IK 可变长 link、Bone append 新增/重定向、任意资源复制和
  新物理组件生产者继续 fail closed。
- 调用方提供明确 Joint 越限、冲量、穿透、帧间位移、左右对称与视觉阈值后，才使用 Saba
  safety 请求验证；随后由用户在 PMXEditor/目标播放器人工验收。
- Rebuilder 代码不得在本任务内提交；待用户审查并明确授权后再按单一功能节点提交。

## 关键决策与上下文（恢复任务必读）

- Direct-drive semantic closure 只覆盖已有 PMX 2.0 rigid body/bone records：mode 2→1、
  bone binding、满足动态/同源/非终端条件的中间刚体解除骨骼绑定，以及已有 append 清除。
  它不代表追加组件、资源复制、权重值/布局或拓扑新增已开放。
- `build_conversion_mutation_plan()` 对候选 canonical 计划要求默认 physics amplitude；关节
  limit scaling 仍由 Legacy PatchRecord 生成，非默认幅度会因未完整等价而拒绝 canonical。
- 本轮实现位于 Rebuilder 工作树，不能通过复制到 PyPMXVMD 或 Saba 绕过仓库边界；Legacy
  仍为生产默认，canonical 仍是显式实验路径。

## 验证方式

- Rebuilder 定向新增：`uv run pytest -q tests/test_pmx_backend.py -k "complete_direct_body_drive or releasing_a_driven_or_terminal_body"` → `2 passed`。
- Rebuilder backend/workflow 相邻：`uv run pytest -q tests/test_pmx_backend.py tests/test_pmx_workflow.py` → `89 passed, 1 skipped`。
- Rebuilder 全量：`uv run pytest -q tests` → `177 passed, 1 skipped`（423.29 秒）。
- `uv run python -m compileall -q src tests` 通过；`git diff --check` 通过（仅有既有 CRLF 警告）。
- Saba 未修改、未重跑；其最近证据仍为 `ac8cc25` 的 VS2022 Release `saba_ai_gtests 80 passed`、
  CTest `2/2 passed`。本节点没有物理运行时或人工播放器验收结论。
