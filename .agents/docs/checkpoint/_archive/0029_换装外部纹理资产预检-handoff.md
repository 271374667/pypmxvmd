> 归档时间: 2026-09-06  |  归档原因: 预检节点已完成，后续由 0031 承接  |  原路径: .agents/docs/checkpoint/0029_换装外部纹理资产预检-handoff.md

# 0029_换装外部纹理资产预检-handoff

> 关联任务: `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`、
> `.agents/docs/todo/0003_换装API补齐实施计划.md`  |  更新: 2026-09-04  |  进度: 3/3
> 最近代码 commit: `4be18de`

## 已完成

- 已审计本地真实脚本 `temp/0001_换装研究/scripts/build_variants.py` 的
  `_write_referenced_textures()`：遍历完整 `model.textures`，按 source/target 资源根
  优先级选择并在首选缺失时回退；缺失只返回列表，目标内容冲突直接抛错；复制会创建目录并
  直接 `shutil.copy2()`，没有原子暂存、路径边界、符号链接或输入目录保护。真实 target
  纹理根位于 PMX 父目录之外，因此公共预检必须支持显式 `asset_roots.target`。
- `4be18de feat(换装): 接入外部纹理资产预检与冲突报告` 已将外部纹理动作收敛为独立
  `resource_assets:part` choice group：`report_paths_only` 与 `copy_referenced` 互斥，
  不改变 `target_cleanup`、`physics`、`weight_transfer`、`Bone mapping`、`geometry_fit`、
  `control mode` 或其他资源策略。
- `plan_pmx_operation()` 校验 flat/nested resource asset mode；`copy_referenced` 只有在
  file-backed source/target 和 workspace 计划输出存在时才提出为可选候选，否则保持 blocked。
  选择结果由共享 `preflight_pmx_operation()` 重新校验，不调用 writer。
- 预检从 PMX 父目录或显式 `asset_roots.source/target` 解析根目录，并拒绝空路径、NUL、绝对
  Windows/POSIX 路径、drive、`..` 穿越和解析后符号链接越界。缺失纹理、source/target 同路径
  不同内容、目标文件冲突、目标目录冲突、输出目录落入输入资产根和复制覆盖输入均产生结构化
  diagnostics；`copy_referenced` 在无法证明安全时 fail-closed。
- `texture_path_conflict` 的 `error` / `keep` / `rename_and_report` 决策写入每个 variant
  的 asset action。`rename_and_report` 使用源 SHA-256 的短后缀，复用同哈希目标文件，并在
  隔离的 preflight model 中同步纹理表和 Material 路径；不会修改输入模型或工作区。
- 外部资产哈希使用 1 MiB 流式 SHA-256，并以 size/mtime_ns 复核文件在读取期间未变化；同一
  文件跨 variant 复用缓存。预检返回 source/alternate/destination 路径、存在性、大小、哈希、
  fallback、冲突策略和 decision，便于报告审计。
- 合成模型覆盖：普通复制计划不写文件；缺失和非法边界；绝对路径；source/target 同路径
  内容冲突；显式外部 asset roots；输出目录输入根保护；目标文件/目录冲突；哈希命名目标复用；
  多 variant 哈希缓存。定向回归全部通过。

## 进行中（下一步从这里继续）

1. 让 selected apply 只消费同一 plan/selection、输入快照和 validated preflight，禁止重新
   推导纹理决策。
2. 在目标输出目录执行受保护的纹理复制：先暂存到同目录临时路径，复制完成后复核源快照和
   哈希，再与 PMX 输出一起原子发布；任一步失败都回滚本次新建文件，不覆盖输入。
3. 为 apply 增加复制成功、复制失败、源文件变化、已有目标复用和中途回滚的合成测试；继续
   保持真实 PMX/VMD/VPD、真实纹理和既有 outfit 输出只读。

## 待办

- [ ] selected apply 消费 validated preflight 并执行外部纹理复制与原子回滚。
- [ ] 对真实副本只读生成候选 JSON，交调用方修改/选择后再决定是否生成 PMX。
- [ ] 最终另做 PMXEditor/MMD 的透明度、穿模、骨骼、纹理和物理人工验收。

## 关键决策与上下文（恢复任务必读）

- 预检不是复制器：`preflight_pmx_operation()` 可以读取并哈希资产以形成复制计划，但不创建
  目录、不复制纹理、不写 PMX。不要把 `result.ready` 当成已生成输出。
- `resource_assets` 必须是单独 choice group；target cleanup 的删除集合和 resource policy
  的纹理表合并仍分别由各自策略负责。任何候选不得隐式删除目标资源或修改 physics/weights。
- 资产来源优先级沿用真实脚本：被 source part 选择引用的路径优先 source，否则优先 target；
  首选不存在时允许另一根回退，但会产生 warning/action_required 证据。两根都存在且同路径内容
  不同则拒绝 copy，避免把文件系统偶然顺序写成模型事实。
- 纹理路径是 PMX 内的相对资源名，不是任意文件路径。复制阶段必须继续复用规范化和 root
  boundary helper，不能退回裸 `Path(relative)`；必须防止 symlink、`..` 和输出覆盖输入。
- `rename_and_report` 只是在预检模型中改名并记录映射；apply 必须消费该映射复制到同一目标名，
  不能再次生成不同的 hash 后缀。目标已有同哈希文件可复用，已有不同内容按显式策略处理。
- `copy_referenced` 要求 plan 有输出路径，且 source/target 均为 file-backed 输入或显式 asset
  roots；`report_paths_only` 可对内存模型做只读路径报告，不读取大文件。
- 不运行 `temp/0001_换装研究/scripts/build_variants.py`，不生成真实 PMX，不修改 Rebuilder、
  Saba、真实 PMX/VMD/VPD、既有 outfit 输出；不触碰或提交来源不明的 `data/` 与
  `0011_*handoff.md`。
- `oco -y` 曾生成无关 `server/PORT` 标题；本节点已按 rules/05 §4 使用手写中文 Conventional
  Commit，后续同类情况继续记录降级原因，不 amend 或改写历史。

## 验证方式

```powershell
uv run --python 3.11.12 --no-sync pytest tests/test_pmx_outfit_api.py tests/test_pmx_transactions.py tests/test_api_compatibility.py tests/test_api_integration.py -n auto -ra
uv run --python 3.11.12 --no-sync python -m compileall -q pypmxvmd tests
uv run --python 3.11.12 --no-sync ruff format --check pypmxvmd/common/pmx/outfit.py tests/test_pmx_outfit_api.py
git diff --check
```

实测结果：`121 passed`；`compileall`、定向 `ruff format --check` 和 `git diff --check` 通过。
未运行全量 benchmark、真实构建脚本、Saba/PMXEditor/MMD 或任何真实 PMX 生成。
