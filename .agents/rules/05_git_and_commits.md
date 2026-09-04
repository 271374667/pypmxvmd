# 05 · Git 与交付规范

切分支、提交、忽略规则、交付说明前读本文件。

## 1. 分支策略

- **主分支（`master`）禁止任何开发提交。**
- 所有开发在 **`dev`** 分支进行；稳定后由用户手动合并到主分支。
- 会话开始先确认分支：

```bash
git branch --show-current     # 不是 dev → git switch dev
git status --short            # 识别已有修改、未跟踪文件和删除文件
```

- 判定流程：已在 `dev` → 继续；存在 `dev` 但不在其上 → 切换（有未提交改动先 `git stash` 并告知）；
  不存在 `dev` → 从主分支 `git switch -c dev`。
- 远程 `origin` 指向 GitHub；**未经明确许可绝不 `git push`**（含 force 与 tag）。

> 注：Git Bash 下若报 `detected dubious ownership`，先执行
> `git config --global --add safe.directory "G:/CodingSpace/Project/pypmxvmd"`。

## 2. 提交权限（默认授权自行提交）

**AI 应在关键节点自行执行 `git commit`。** 长任务、多功能点开发、大型重构
每完成一个可独立验证的节点就提交，方便出错时精确回退（`git revert` / 按路径回退）。

**只有以下三类仍需用户许可，不得自行操作：**

1. `git push`（含 force 与推送 tag）—— **远程同步权只在用户手里**。
2. release、打 tag、强推、历史改写、amend 已推送的提交。
3. `docs/` 下**非公开** Markdown 入库（`docs/API.md`、`docs/API_CN.md`、`docs/index.md`
   之外的）—— 需取得用户对本次提交的明确审批。

**自行提交时的范围纪律：**

- 用 `git add <明确路径>` 精确选择本次任务相关的文件，**不要 `git add -A`**。
- 工作树里来源不明的改动**默认属于用户**：不顺手提交、不撤销、不覆盖、不格式化；
  无法安全拆分时把它们留在工作树，并在交付说明中报告。
- 提交前各看一次 `git status --short` 与 `git diff --check`。
- 一次提交只含一个已完成阶段或一个紧密相关的问题组；**重构与功能改动分开提交**。

**提交身份**使用全局 git 配置（`Bemake <271374667@qq.com>`），**禁止**伪造或设置仓库级 local 覆盖。

## 3. Commit Message（中文 Conventional Commits）

```
<type>(<scope>): <中文简短描述>
```

| type | 用途 |
| --- | --- |
| `feat` | 新功能 |
| `fix` | 修复缺陷 |
| `refactor` | 重构（行为不变） |
| `perf` | 性能优化 |
| `test` | 测试相关 |
| `docs` | 文档 |
| `build` | 构建 / 依赖 |
| `ci` | 持续集成 |
| `chore` | 其他杂项 |

本仓库历史示例：

```text
test: 建立 VMD 语料清单和参数化读取测试
fix: 修复 ShadowMode 文本往返
build: 补全可复现开发依赖
ci: 分离纯 Python 与 Cython 测试任务
```

- 一次提交只包含一个已完成阶段或一个紧密相关的问题组。
- 描述**行为变化**，不写 "update files" 之类无法追溯的文字。
- 重构与功能改动**分开提交**。

## 4. 提交信息生成：优先使用 oco（opencommit）

**本地提交默认优先调用 opencommit 生成提交信息。**

```bash
git add <明确路径>          # 先按 §2 精确暂存本次文件
oco -y                      # 生成提交信息并完成提交；非交互环境必须带 -y
git log -1                  # 提交后核对信息与实际范围
```

- `-y`（`--yes`）是非交互环境的必需参数。不带它时，`oco` 会进入确认流程，Agent / CI
  等无 TTY 环境通常会以 `TTY initialization failed` 退出且不会产生提交。
- 只有 `oco -y` 命令不存在、非零退出、超时、配置或登录缺失，或者生成内容为空、乱码、
  与 staged diff 明显无关时，才改用 §3 的中文 Conventional Commits 手写提交信息。
  交付说明中需注明 `oco` 不可用的具体原因。
- `oco` 出现选择模型、输入 key 等人工交互提示时，视为调用失败，立即改用手写提交，
  不反复重试或让流程停在等待输入状态。
- 不得为了迁就 `oco` 改变提交范围；仍须一次提交一件事，并使用明确路径暂存。
- 提交后必须检查 `git log -1` 与 `git show --stat --oneline HEAD`，确认提交信息准确、
  未夹带来源不明的改动。
- 建议通过 `oco config set OCO_GITPUSH=false` 关闭工具自身的 push 询问；无论该配置如何，
  `oco` 都不改变 §2 的权限边界，**推送仍须用户明确许可**。

## 5. 变更范围

- 禁止顺便升级依赖、全仓格式化、改名或重排无关代码。
- 生成文件、缓存、虚拟环境、测试输出和本地私有语料不得混入源码变更。
- 修改公开行为时，同一变更必须包含测试和文档。
- 修改构建、依赖或 CI 时，必须在尽可能干净的环境验证对应命令。
- 提交测试数据前先完成来源、许可证、大小和哈希登记（见 `11_test_data_governance.md`）。

## 6. Git 安全（红线）

- 禁止未经用户明确要求执行 `git reset --hard`、`git checkout --`、`git clean` 或批量删除。
- 禁止为了得到干净状态而删除不认识的未跟踪文件。
- 交付前用 `git diff` 确认范围，用 `git diff --check` 检查空白错误。
- 回退首选 `git revert`；需要 reset/hard 时先说明并等确认。

## 7. 忽略规则与文档审批边界

- `.gitignore` 使用根锚定、目录明确的规则，避免 `data` 等泛化模式。
- 每次修改忽略规则都要检查：需要提交的文件可见、私有语料仍忽略、测试输出仍忽略。
- `.gitignore` 不是备份机制；被忽略的重要本地资产必须另有备份和清单。
- 不得通过忽略失败的测试输出掩盖测试污染；测试本身应写入临时目录。

**当前边界**：

| 路径 | 是否入库 |
| --- | --- |
| `docs/API.md`、`docs/API_CN.md`、`docs/index.md` | 公开文档，正常提交 |
| 根目录 `AGENTS.md`、整个 `.agents/` | **随仓库提交**（知识库随仓库分发、可跨机器使用） |
| `docs/` 下其他 Markdown | 提交前需用户明确审批 |
| `temp/`、`build/`、`dist/`、`site/`、`.venv/`、`.cache/` | 产物/临时，忽略 |
| `/tests/data/test_models/`、`/tests/data/test_vmds/` | 私有真实语料，忽略 |

> **已确认（2026-09-01）**：`/AGENTS.md` 与 `/.agents/` 的忽略规则已移除，两者纳入版本控制。
> 它们只进 Git，**不进发布包与文档站点**——分发范围由 `pyproject.toml`
> （`include-package-data = false`，`packages.find include = ["pypmxvmd*"]`）与 `MANIFEST.in` 控制。
> 不要重新把 `.agents/` 加回 `.gitignore`。

## 8. 完成标准（交付前自检）

1. 新行为有测试证明，缺陷修复有回归测试。
2. 相关测试运行完成，结果和 skip 数量已检查。
3. 没有覆盖或修改测试原件。
4. `git diff --check` 通过。
5. `git status --short` 中没有本次测试产生的垃圾文件。
6. 文档、配置和实际命令保持一致。
7. 动态交接页 `.agents/docs/checkpoint/0001_当前进度与接手指南.md` 已更新，
   能让新对话不依赖聊天历史继续工作。
8. 测试默认只运行本次修改直接影响的测试和相邻契约测试；只有大范围改动、底层
   reader/writer/model 契约改动或用户明确要求时才运行耗时全量。

无法运行某项验证时，必须在交付说明中**明确写出原因和残余风险**。

## 9. AI 交付说明模板

最终说明应简洁包含：

- 修改的行为和关键文件。
- 执行的验证命令及通过/失败/跳过结果（含并行参数）。
- 保留的已知问题、未运行项和数据/兼容性风险。
- 需要人类决定的许可证、发布或破坏性操作。
- 本地提交哈希、提交信息和当前工作树中保留的无关改动。

禁止只写"已完成""全部正常"，禁止把计划中的事项描述为已实现，
禁止把 canonical 读写描述成源字节无损编辑或 PMX 2.1 完整支持。
