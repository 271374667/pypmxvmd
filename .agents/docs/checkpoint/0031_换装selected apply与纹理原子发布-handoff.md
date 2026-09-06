# 0031_换装selected apply与纹理原子发布-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`、
> `.agents/docs/todo/0003_换装API补齐实施计划.md`  |  更新: 2026-09-06  |  进度: 0/3
> 最近代码 commit: `19217aa`；换装主线最近代码 commit: `4be18de`

## 已完成

- `PmxOperationPlan` 已有 control mode、Bone binding、weight transfer、target cleanup、
  physics、resource assets、geometry fit 七类独立候选和 choice group；edit/select 会校验
  identity、输入 hash、precondition、组基数、依赖和冲突。
- `preflight_pmx_operation()` 已按 selection 复用 analyze/extract/bind/bake/fit/assemble，
  每个 variant 从同一 target 快照独立构造，并返回实际计数、动作、诊断、语义 hash 与稳定
  dry-run fingerprint；加权静止姿态、target cleanup 和外部纹理路径/冲突审计均已接入。
- 外部纹理预检支持显式 source/target asset roots、路径和符号链接边界、缺失/来源冲突、
  目标文件/目录冲突、`error`/`keep`/`rename_and_report`、流式 SHA-256 与跨 variant 缓存；
  预检不创建目录、不复制纹理、不写 PMX。
- 插入的 PMX 解析与材质修复性能任务已由 `adc58e2`、`8bef823`、`19217aa` 完成，
  PyPMXVMD 与 Rebuilder 全量回归通过；不要重做该节点。

## 进行中（下一步从这里继续）

1. 让 selected apply 只消费同一 plan/selection、输入快照和 validated preflight，禁止重新
   推导候选、纹理目标名或冲突决策。
2. 在目标输出目录暂存 PMX 与纹理，复制后复核源快照和哈希，再发布到不存在的新路径；
   任一步失败都回滚本轮新建文件，不覆盖输入或既有目标。
3. 为 apply 增加成功、复制失败、源文件变化、已有同哈希目标复用和中途回滚的合成测试。

## 待办

- [ ] selected apply 消费 validated preflight，不重新执行规划或修改已批准选择。
- [ ] 实现 PMX/纹理受保护暂存、发布与失败回滚。
- [ ] 完成定向、相邻契约和失败路径回归；真实 PMX/纹理继续只读。

## 关键决策与上下文（恢复任务必读）

- 预检不是复制器；`result.ready` 只表示计划可执行，不表示已生成任何输出。
- `resource_assets`、target cleanup、physics、weights、Bone mapping 和 geometry fit 必须保持
  独立选择；apply 不得因复制纹理隐式修改其他策略负责的 section。
- `rename_and_report` 的哈希后缀和 destination 已由 validated preflight 决定；apply 必须
  原样消费映射，不能再次命名。已有同哈希目标可复用，不同内容按已批准策略处理。
- 纹理路径必须继续经过 asset root 与 symlink boundary 校验，禁止退回裸相对路径拼接。
- 不运行 `temp/0001_换装研究/scripts/build_variants.py`，不覆盖真实 PMX/VMD/VPD、纹理或
  既有输出；不触碰或提交未跟踪 `data/` 与 `0011_*handoff.md`。
- 该节点是静态 API/文件事务实现；Saba 不作为代码验收门槛，最终 PMXEditor/MMD 外观、
  穿模、骨骼、纹理和物理表现仍需独立人工验收。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_outfit_api.py tests/test_pmx_transactions.py tests/test_api_compatibility.py tests/test_api_integration.py -n auto -ra
uv run --python 3.11.12 --no-sync ruff format --check pypmxvmd/common/pmx/outfit.py tests/test_pmx_outfit_api.py
uv run --python 3.11.12 --no-sync ty check pypmxvmd
git diff --check
```
