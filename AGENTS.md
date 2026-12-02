# PyPMXVMD

> **本文件是本项目 AI 协作的唯一入口。**
> 任何 AI（Codex / Claude Code / WorkBuddy / Cursor / 其他 Agent）在阅读或修改本项目之前，
> **必须先完整读完本文件**，再读 `.agents/ARCHITECTURE.md` 的必读区（第 1、2、3、6 节），
> 并读取本次任务需要的细则，以及 todo 索引和动态交接页。
> 未读本文件就动手改代码，视为违规操作。
>
> 本文件刻意保持精简：只放索引与不可协商的硬约束，细节全部下沉到 `.agents/rules/`，
> 以避免每次会话无谓地消耗上下文。
>
> 本文件与整个 `.agents/` 目录**纳入版本控制**（随仓库提交，知识库可跨机器使用），
> 但**不进发布包与文档站点**。分发范围由 `pyproject.toml` 与 `MANIFEST.in` 控制。

---

## 1. 项目速览

> 当前战略（2026-12-02）：PyPMXVMD 是三项目主线，先建设 Python AI 操作层。2.10.0 增加 IK Cython
> 数值加速、纯 Python 自动回退，并扩展 Windows CPython 支持至 3.11–3.15；第一阶段按损坏 IK、换装/权重迁移、PMXEditor 常用 API、空物理生成
> 继续推进。当前执行清单见 `.agents/docs/todo/0006_PyPMXVMD第一阶段AI操作层路线.md`，战略说明见
> `.agents/docs/knowledge/software/0004_三项目战略路线_以PyPMXVMD为主线.md`，动态状态见
> `.agents/docs/checkpoint/0001_当前进度与接手指南.md`。

| 项目 | 内容 |
| --- | --- |
| 名称 | `pypmxvmd` 2.11.0 |
| 简介 | MikuMikuDance 的 PMX / VMD / VPD 文件读写与编辑库 |
| 技术栈 | 支持 CPython 3.11–3.15；开发与原生构建基线 Python 3.11.12 + uv + setuptools + Cython（可选加速）+ pytest |
| 代码入口 | `pypmxvmd/__init__.py`（公开 API 与便捷函数） |
| 能力索引 | 骨架求值、VMD 绑定与可选 Cython IK 在 `pypmxvmd/common/kinematics/`；换装、诊断与修复在 `pypmxvmd/common/pmx/`；公开用法见 `docs/API_CN.md` 对应章节 |
| 运行时依赖 | **无**（核心解析零依赖）；`numpy` / `scipy` 为可选 extras `all` |
| 环境同步 | `uv sync` |
| 测试 | `uv run pytest`（默认 `-n auto` 并行；benchmark 必须 `-n 0`） |
| 构建 | `python scripts/build_cython.py` → `python scripts/build_wheels.py` |
| 目标平台 | Windows 10/11 64bit（`uv build` 覆盖 cp311/cp312/cp313/cp314/cp315） |
| 远程 | `origin` → https://github.com/271374667/pypmxvmd.git |
| 规范版本 | v5.1（2026-12-02：发布需同步 `master` 并推送，见 `rules/05` §1.1；v5 基线为 2026-11-27 对齐 project-ai-normalize v1.0.0：中文注释、新增模块强制 OOP、分阶段分支、无 AI trailer、只装 pre-commit、temp 五类归位） |
| **架构总览** | **`.agents/ARCHITECTURE.md`——每次会话无条件必读**（目标、模块职责、交互与关键不变量） |

**目录地图**

```
pypmxvmd/
├── AGENTS.md            # ← 你正在读的入口
├── pypmxvmd/            # 库源码（包名即目录名，不要搬到 src/）
├── tests/               # 测试；tests/data/ 是只读语料
├── scripts/             # 构建与维护脚本
├── docs/                # 公开文档（API.md / API_CN.md / index.md）
├── config/              # 本机配置；*.local.* 与本地 .env 忽略，示例模板可跟踪
├── data/                # 本地真实模型/动作语料，默认忽略且原件只读
├── temp/                # 临时工作区，规则见 rules/08
├── outputs/             # 构建与运行输出统一根（dist/build 收敛于此，规则见 rules/13）
├── .githooks/           # 只放 pre-commit：对暂存 .py 跑 ruff + ty（规则见 rules/05 §11）
└── .agents/
    ├── ARCHITECTURE.md  # 架构总览：活文档，不编号不归档，每次会话必读（rules/15）
    ├── rules/           # 14 份细则，按需加载
    ├── tools/           # 本地文档编号与 todo 调度工具
    ├── skills/          # 本项目专属技能（Codex 项目级 skills 同名约定）
    └── docs/
        ├── knowledge/   # 精华知识（software/ 子分类） + _archive/
        ├── questions/   # 已修复问题的全程复盘 + _archive/
        ├── checkpoint/  # 0001 当前进度与接手指南（动态状态唯一来源）
        ├── todo/        # README.md 调度索引、排队与进行中的任务 + _archive/
        └── explore/     # 调研与可行性报告 + _archive/
```

---

## 2. 规则索引（按需加载，不要全读）

| # | 规则文件 | 什么时候**必须**读 |
| --- | --- | --- |
| 01 | `.agents/rules/01_session_workflow.md` | **每次会话开始**（唯一无条件必读项） |
| 02 | `.agents/rules/02_code_style.md` | 编写或修改任何代码、命名、注释、docstring |
| 03 | `.agents/rules/03_architecture.md` | 新增模块/类、调整目录、跨模块调用、重构 |
| 04 | `.agents/rules/04_docs_system.md` | 新建/编号/归档/引用 `.agents/docs/**` 下文档 |
| 05 | `.agents/rules/05_git_and_commits.md` | 切分支、提交、忽略规则、写交付说明 |
| 06 | `.agents/rules/06_python_toolchain.md` | 依赖、测试、类型检查、构建、发布 |
| 07 | `.agents/rules/07_task_tracking.md` | 长任务、多功能点、大型重构、中断恢复 |
| 08 | `.agents/rules/08_layout_and_temp.md` | 新建目录、临时文件、大文件（>100MB） |
| 09 | `.agents/rules/09_dependencies_and_platform.md` | 想引入第三方库、判断平台/构建兼容性 |
| 10 | `.agents/rules/10_testing_spec.md` | **写测试、跑测试、判断测试是否充分** |
| 11 | `.agents/rules/11_test_data_governance.md` | 使用或新增测试语料 |
| 12 | `.agents/rules/12_format_safety.md` | **动解析器、写入器、任何 PMX/VMD/VPD 字节级逻辑** |
| 13 | `.agents/rules/13_packaging_and_outputs.md` | 打包、发布、处理构建产物、bin/ 二进制依赖 |
| 15 | `.agents/rules/15_architecture_doc.md` | 更新 `.agents/ARCHITECTURE.md`、判断某段是否应进入总览 |

**加载纪律**：一次任务通常只需 1–3 份。例如"修一个 PMX 解析 bug" → 01 + 02 + 10 + 12；
"加一个公开 API" → 01 + 02 + 03 + 10。**禁止**为了省事一次性读整个 rules 目录。

**动态状态**：`.agents/docs/checkpoint/0001_当前进度与接手指南.md` 是唯一动态交接页，
每次会话都要读，全文不超过 80 行，任务结束都要更新。每次会话还须先读
`.agents/docs/todo/README.md` 确认唯一激活任务和队列。

**架构状态**：`.agents/ARCHITECTURE.md` 是架构唯一真源，不放当前任务流水；每次会话无条件必读。

---

## 3. 不可协商的硬约束（违反即停工）

### 流程类

1. **先读后做**：任何需求（改代码或只是查看）都先读本文件 + `.agents/ARCHITECTURE.md` + 对应规则，再动手。
2. **分支纪律**：按项目阶段走——用户说过"项目稳定了"之前**直接在 `dev` 上开发并提交**，不开特性分支；
   说稳定后每个任务开 `feat/*` / `fix/*`；主分支任何阶段都禁止直接提交（详见 `rules/05` §1）。
   **用户说「发布」即视为授权把 `master` 快进到 `dev` 并推送**，与 tag / Release / PyPI 同批执行（`rules/05` §1.1）。
3. **禁止推送**：未得到明确许可，**绝不** `git push`（含 force 与 tag）。远程同步权只在用户手里；
   但**提交本身应当在关键节点自行执行**（见第 6 条）。
4. **提交身份**：使用全局 git 配置（`Bemake <271374667@qq.com>`），不伪造、不设仓库级 local 覆盖。
5. **中文提交**：Conventional Commits + 中文描述，一次提交一件事。
6. **节点自行提交**：长任务 / 多功能点 / 大型重构，每完成一个可独立验证的节点就
   `git commit`（中文 Conventional Commits，一次一事，用 `git add <明确路径>` 而非 `-A`）。
   提交信息由 AI 手写，**只描述改动本身**：**不写任何 AI 来源字段**（`AI-Used-For` / `AI-Prompt` /
   `Co-authored-by` AI 工具 / `Tool:` `Model:` 等替代字段一律禁止），需要留痕写进 checkpoint 或交付说明
   （见 `rules/05` §4）。提交时 `.githooks/pre-commit` 会对暂存的 `.py` 跑 ruff + ty。
   需征询用户的只有三类：`git push`、release / tag / 强推 / 历史改写、`docs/` 非公开文档入库
   （详见 `rules/05` §2）。工作树里来源不明的改动默认属于用户，不顺手提交。

### 数据与格式类（本项目的高危区）

7. **真实 PMX/VMD/VPD 原件只读**；writer 测试只能写临时路径，禁止覆盖输入文件或语料原件。
8. **不静默丢弃**未知字段、未支持 section 或解析异常；不把不完整模型标记为完整。
9. **不把 canonical 读写描述成源字节无损编辑或 PMX 2.1 完整支持。**
10. **禁止在没有测试证据时写"完整支持""无损""全部通过"或确定的性能倍数。**
11. 三条解析路径（标准 / fast / Cython）必须同输入、同结果、同拒绝条件。

### 工程纪律类

12. **依赖决策权在用户**：引入第三方库前先说明收益与代价，等拍板，不默认自己造轮子也不默认装库。
13. **根目录洁癖**：新东西一律进子目录；临时产物进 `temp/NNNN_用途/`，**禁止**在 `temp/` 根下建文件；
    新建的临时测试目录内部分 `scripts/` `outputs/` `reference/` `docs/` `data/` 五类，
    并带齐四件套（`docs/尝试记录.md`、原始文件、`outputs/`、`docs/经验总结.md`，见 `rules/08` §5.1）。
    配置进 `config/`、运行时数据进 `data/`（见 `rules/08` §3–4）。
14. **长任务留痕**：完成一个功能点/到达关键节点 → 更新 checkpoint + 关键节点提交；排队任务 → 写 todo。
15. **不清理、不覆盖来源不明的工作树修改**；不用破坏性 git 命令（`reset --hard` / `clean`）。
16. **公开边界**：`AGENTS.md` 与 `.agents/` **随仓库提交**（知识库随仓库分发），
    但不进发布包与文档站点；`docs/` 下非三件套的 Markdown 入库需用户审批。
17. **不主动改说明类文档**：未得到明确要求，不动 `README.md` 等说明文档
    （改了功能也先不动笔，记入交付说明或 todo）；说明类文档必须标注
    适用版本号或基线 commit 哈希（见 `rules/02` §10）。
18. **打包三要素与 outputs/**：打包必须明确入口文件 + 版本（全局常量 `__version__`，
    要显示在 GUI 标题栏 / CLI 输出里），且打包方式固化成用户可自行运行的脚本；
    `dist/`、`build/` 与一切正式输出收敛到根目录 `outputs/` 的子文件夹，
    **禁止**在 `outputs/` 根下直接放文件（见 `rules/13`）。
    **版本号只通过 `scripts/change_version.py <版本>` 修改**（一次同步 pyproject、`__version__`、
    uv.lock、README 徽章、公开文档与架构总览），**禁止**手工逐处替换。
    **新版本流程**：用户给出版本号时原样采用；未给出时根据上一正式版本、提交记录和变更内容按 SemVer 自动选择。
    用 `change_version.py` 后更新英文 README、`docs/API.md`、中文 `docs/API_CN.md`、`docs/index.md` 和受影响的双语文档，
    在 `outputs/01_dist/release-notes-v<版本>.md` 写英文说明，再构建并核验完整 wheel 矩阵和 sdist。
    本地构建成功后报告版本、提交与产物并停止，等用户检查并明确授权，才可推送 GitHub、创建 Release 或发布 PyPI。
    细则见 `rules/13` §6。
19. **交接优先**：用户表示「上下文过长 / 要开始新的对话」或类似意思时，**立即停下手上的任务**，
    先检查并更新架构总览，再写交接 checkpoint 到 `.agents/docs/checkpoint/` 并同步动态交接页（0001），
    再输出可复制的新对话启动提示词（流程与模板见 `rules/01` §7）；不许边继续干活边交接。
20. **架构总览是活文档**：`.agents/ARCHITECTURE.md` 不编号、不归档、原地更新；会话交接、
    阶段/里程碑完成、模块/依赖/接口变化、依赖/运行/交付形态变化时按 `rules/15` 更新。
21. **注释与 docstring 一律中文**：函数 / 类 / 模块 docstring 和代码注释不得用英文（Google 结构关键字
    `Args` / `Returns` 等与专有名词保留原文）；存量英文注释按模块分批改写，只动注释文字不动代码语义（见 `rules/02` §4）。
22. **新增模块强制 OOP**：新写的 `.py` 业务函数一律入类，并有与模块同名的门面类；`pypmxvmd/` 现有公开 API
    属存量例外，不迁移、不顺手重构（见 `rules/02` §2.1）。
23. **新版本发布需用户检查**：版本准备必须更新 release notes 并完成全矩阵本地构建和产物核验；用户检查前不得推送、创建 GitHub Release 或上传 PyPI（见 `rules/13` §6）。

---

## 4. 编码基线（速查，细节见 rules/02）

- **范式**：面向对象优先，类封装状态与行为，组合优于继承，跨模块数据用 `dataclass` / `TypedDict`。
  新增模块：函数入类 + 同名入口类门面（存量公开 API 除外，见 `rules/02` §2.1）。
- **类型注解**：所有公开函数、方法、类属性必须有完整注解；**不得用 `Any` 隐藏未理解的数据结构**；
  `ty` 开启严格规则，类型告警视为未完成。
- **Docstring**：Google 风格，含 `Args` / `Returns` / `Raises` / `Attributes` / `Note`，**正文一律中文**；代码注释同样只用中文。
- **风格**：格式化、import 排序和 lint 只用 `ruff`，行宽 88；PMX/VMD 固定术语保留英文；文件一律 UTF-8。
- **错误处理**：禁止吞异常；错误要带 section / 偏移 / 字段上下文。

---

## 5. 文档与知识沉淀（细节见 rules/04）

| 场景 | 写到哪 | 命名 |
| --- | --- | --- |
| 项目目标、模块职责与交互、数据流向、关键不变量 | `.agents/ARCHITECTURE.md` | 固定名，不编号不归档 |
| 架构、领域知识、为什么这样设计、常改点怎么改、已跑通流程 | `.agents/docs/knowledge/software/` | `NNNN_*.md` |
| 一个 bug 从现象到根因到修复的完整过程 | `.agents/docs/questions/` | `NNNN_*.md` |
| 用户要求调研 / 验证某个方案是否可行 | `.agents/docs/explore/` | `NNNN_*.md` |
| 排队或进行中的任务 | `.agents/docs/todo/` | `NNNN_*.md` |
| 长任务进度快照 / 动态交接页 | `.agents/docs/checkpoint/` | `NNNN_*.md` |

**判定口诀**：knowledge 只放"换个会话接手会因不知道而做错"的精华；
questions 只放真正的 bug 复盘；**常规功能改动两者都不进**。

**归档**：todo 完成 → 补全结论与完成日期 → 移入 `todo/_archive/`；
explore 被确认可行 → 归档 + 建 todo；知识过时 → 移入对应 `_archive/` 并删除引用。

编号与引用校验用 `python .agents/tools/newdoc.py new <category> <标题> [--sub 子分类]`；
todo 的新增、激活、优先级、完成和废弃一律用 `.agents/tools/taskmgr.py`，并检查索引同步。

---

## 6. 技能目录

本项目专属技能放 `.agents/skills/`（同时也是 Codex 项目级 skills 约定目录），
每个技能一个目录，内含带 frontmatter 的 `SKILL.md`。AI 读取项目技能时从这里读。

---

## 7. 常用命令

```bash
uv sync                          # 同步锁定环境
uv run pytest                    # 测试（默认 -n auto）
uv run pytest -n 0 -m benchmark  # 性能测试必须单进程
uv run ruff format .             # 格式化
uv run ruff check . --fix        # lint + import 排序 + 自动修复
uv run ty check pypmxvmd         # 类型检查
python scripts/build_cython.py   # 编译 Cython 扩展
python scripts/build_wheels.py   # 打包 cp311-cp315-win_amd64 wheel 到 outputs/01_dist/
python scripts/change_version.py 2.8.1  # 统一改版本号；--check 校验各处是否一致
python .agents/tools/taskmgr.py list         # 查看激活任务与队列
python .agents/tools/newdoc.py --root . check # 校验文档编号、链接与任务索引
# 提交时 .githooks/pre-commit 自动对暂存的 .py 跑 ruff check / format --check / ty check（缺工具时警告放行）
```

---

## 8. 维护本文件

- 本文件是**索引**，不是百科。新增细则写进 `.agents/rules/NN_*.md` 并在第 2 节补一行。
- 修改引用后运行校验：

```bash
python .agents/tools/newdoc.py --root . check
python .agents/tools/taskmgr.py check
```

- 旧版规范（`.agents/01-07` 平铺结构）已迁移；原文保存在
  `temp/0002_规范化迁移/backup/` 与 `snapshot_agents_before/`。
- v5 升级（2026-11-27）被替换的规则、入口与钩子原文备份在 `temp/0005_规范化升级/backup/`。
