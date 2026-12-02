# 13 · 打包、版本与输出目录

打包、发布、处理构建产物、引入二进制文件前读本文件。

## 1. 打包三要素（缺一不可）

打包（产出可执行 / 可安装物）之前，必须先明确三件事，缺任何一件不许动手：

1. **入口文件**：程序从哪里启动（`main.py` / CLI 入口函数 / GUI 主窗口模块），
   **写死在打包脚本里**，不许每次口述或临时找。
2. **版本号**：来自全局常量位置（见 §2），不现场编。
3. **打包脚本**：打包必须落成**可重复执行的脚本**
   （`scripts/build_xxx.py` / `.bat` / `.ps1`），**用户自己也能一键运行**。
   **禁止每次由 AI 临时拼命令打包**——打包方式一旦确定就固化成脚本。

## 2. 全局常量与 `__version__`

- 项目要有一个**存放全局常量的模块**（如 `constants.py`、`_version.py`、`_constants.py`），
  集中放 `__version__` 等全局常量，避免版本号散落在多个文件里。
- `__version__` 必须是**单一真源**：打包配置（pyproject / setup / 打包脚本）从它读取或同步；
  两处手写时必须有一致性检查，防止漂移。
- **修改版本号必须走脚本**：`python scripts/change_version.py <版本>` 一次同步
  `pyproject.toml`、`pypmxvmd/__init__.py`、`uv.lock`、`AGENTS.md`、`README.md`、
  `docs/API.md`、`docs/API_CN.md` 与 `.agents/ARCHITECTURE.md`；`--check` 校验一致性，
  `--dry-run` 先看计划，`--no-sync` 跳过 `uv sync`。**禁止手工逐处替换**——
  脚本在声明缺失或匹配到多处时直接报错，不会静默漏改。
- **版本号必须出现在软件里**，让用户看得到自己在用哪一版：

| 形态 | 要求 |
| --- | --- |
| GUI 程序 | **标题栏**显示版本（如 `我的工具 v1.2.3`） |
| 命令行程序 | `--version` 参数 + 启动横幅 / 帮助信息中显示 |
| Python 库 | `__init__.py` 导出 `__version__` |

## 2.1 用户提出“创建新版本”时的版本准备流程

1. 用户提供版本号时使用该版本号。用户未提供时，检查当前版本、最近正式版本、提交记录和已有变更日志，按 SemVer 自动选择：不兼容变更升主版本，向后兼容的新能力升次版本，修复、性能和文档变更升补丁版本。信息不足以证明不兼容时，按已确认变化选择最小合理的递增，并在交付报告中说明依据，不因此中断版本准备。
2. 只用 `python scripts/change_version.py <版本>` 同步版本声明，然后检查 `python scripts/change_version.py --check`。
3. 更新英文 `README.md`、`docs/API.md`、中文 `docs/API_CN.md`、`docs/index.md`，以及本次变更影响的其他公开文档。中英文文档中的功能和限制保持一致。
4. 编写 `outputs/01_dist/release-notes-v<版本>.md`，使用英文，列出本版本实际变化和兼容信息。该说明留在分发输出目录，供用户审阅及 GitHub Release 使用。
5. 完成文档后运行 `python scripts/build_wheels.py`。脚本清理旧 wheel 和 sdist，构建 `PYTHON_VERSIONS` 中每个 Python 版本的 Windows wheel 和一个 sdist，并核对每个 wheel 的版本、解释器标签、类型文件与原生扩展。
6. 构建成功后核对 `outputs/01_dist/` 中本版本的完整资产集合及英文 release notes。执行 `python scripts/verify_wheel.py outputs/01_dist`，确认每个 wheel、sdist 和 release notes 均对应同一个版本。
7. 将版本变更、文档、release notes 和全部本地核验结果报告给用户，然后停止等待检查。不得自行推送 GitHub、创建/更新 Release、推送 tag 或发布 PyPI。用户检查并明确授权后，才执行其授权的发布动作。

轮子矩阵和输出目录由脚本统一控制。项目使用 `outputs/01_dist/`，不得另建 `outputs/01/dist/` 平行目录。

## 3. 输出目录 `outputs/`（根目录只留一个出口）

**所有构建与运行输出统一放根目录 `outputs/` 下**：

```text
outputs/
├── 01_dist/           # 打包产物（替代根目录 dist/）
├── 02_build/          # 构建中间产物（替代根目录 build/），增量构建可能回读
└── 03_运行输出/        # 正式运行结果，包括需要留档但用户不主动取的结果
```

- `outputs/` 的判据是**产物 vs 消耗品**，不是是否交付。正式构建物和正式运行结果都进 `outputs/`；
  试验与排查用的一次性文件才进 `temp/NNNN_用途/`。
- 工具自管缓存（`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`、`.venv/`）留在原位，既不移入
  `outputs/` 也不移入 `temp/`。
- **禁止直接在 `outputs/` 根下放任何文件**，一律进子文件夹，子文件夹名说明里面是什么
  （是软件输出就建"软件输出"子文件夹，以此类推）。
- `dist/`、`build/` **不再作为正式输出写到项目根目录**；分发物放 `outputs/01_dist/`，
  构建中间物放 `outputs/02_build/`。本地 wheel 脚本已使用 `outputs/01_dist/`。
- `outputs/` 整体加入 `.gitignore`。
- 与 `temp/` 的区别：删除 `outputs/` 里的产物需要重新构建或运行；`temp/` 里的消耗品可随时删除。

## 4. 二进制依赖 `bin/`

- 项目依赖的 exe / dll / pyd 之外的原生二进制等，放根目录 **`bin/`**，
  并在说明文档或 knowledge 里记录**来源与版本**。
- **没有二进制依赖就不要创建 `bin/`** —— 根目录保持简洁。
- `bin/` 下大文件（>100MB）按 `rules/08` §6 处理；是否进 Git 由许可证与体积决定，默认问用户。

## 5. pypmxvmd 现状对照（版本 2.10.0；IK Cython 构建基线 `b6d9962`）

| 规则 | 现状 | 结论 |
| --- | --- | --- |
| 版本常量 | `__version__` 在 `pypmxvmd/__init__.py`；pyproject、uv.lock 与文档由 `scripts/change_version.py` 一次同步 | ✓ 单一入口，`--check` 可校验漂移 |
| 版本可见性 | 库形态：`__version__` 已导出（`__all__` 含它），`common/pmx/outfit.py` 内部使用 | ✓ 满足 |
| 打包脚本 | `scripts/build_wheels.py`（`uv build` 多版本）、`build_cython.py`、`verify_wheel.py` | ✓ 已脚本化，用户可自行运行 |
| 分发输出 | 本地 wheel 脚本使用 `outputs/01_dist/`；验证脚本接收输出目录参数 | ✓ 分发物统一进入 outputs |
| 构建缓存 | setuptools/Cython 可生成工具中间文件；工具自管缓存按工具生命周期处理 | 保持被忽略，不纳入源码提交 |
| `bin/` | 无独立二进制依赖（Cython 编译的 `.pyd` 在包内随 wheel 发布） | ✓ 不创建 |

## 6. 构建与 GitHub Release / PyPI 发布要求

GitHub Release 与 PyPI 共同构成对外发布面，面向公开用户，硬约束如下：

- **版本准备必须先完成并停在本地检查点**：严格按 §2.1 更新版本、英文 README、英中 API/文档首页、英文 release notes，并构建、核验全部受支持 wheel 和 sdist。核对内容和资产后汇报并等待用户检查。
- **发布操作必须等用户检查并明确授权**：在用户批准前，不推送 Git、tag，不创建或修改 GitHub Release，不上传或发布 PyPI。构建成功本身不代表发布授权。
- **发布同时同步主干**：用户授权发布后，先按 `rules/05_git_and_commits.md` §1.1 把 `master`
  快进到 `dev` 并推送，再打 tag、建 GitHub Release、上传 PyPI；主干、tag 与发布物必须指向同一提交。
- **Release notes 文件**：每个新版本必须有 `outputs/01_dist/release-notes-v<版本>.md`。标题、正文、变更列表与安装说明全部为英文，不包含 AI 来源字段。GitHub Release 使用该文件作为说明。

- **每次构建前先清空旧产物**：`scripts/build_wheels.py` 在开始构建前删除
  `outputs/01_dist/` 下的 `*.whl` 与 `*.tar.gz`，避免上一次版本的产物混进本次发布；
  其他子目录（历史实验输出）不受影响。手动构建也必须按同样顺序先清理再构建，
  不得让两个版本的 wheel 同时躺在输出目录里。
- **标题与说明一律英文**：标题、正文、变更列表、安装命令全部使用英文；
  **禁止**写中文，也**禁止**任何来源字段。中文说明只留在仓库内 `.agents/docs/`。
- **必须附全部支持的 wheel 与 sdist**：
  - wheel 矩阵由 `scripts/build_wheels.py` 的 `PYTHON_VERSIONS` 决定，必须覆盖
    `requires-python` 允许的全部版本，当前为 3.11 / 3.12 / 3.13 / 3.14 / 3.15，由 `uv build --python`
    逐个构建；
  - **低于最低支持版本的构建未经测试、不受支持，不得发布**（例如 cp38/39/310）；
    不能因为“可能装得上”就纳入发布面；
  - 必须逐一上传 `pypmxvmd-<版本>-<abi>-win_amd64.whl` 与 `pypmxvmd-<版本>.tar.gz`，
    **禁止只传单一版本**（例如只有 cp311）；
  - 历史 Release（如 v2.7.1）的资产清单只作参照，不得照抄已不被
    `requires-python` 支持的版本。
- **创建与补传方式**：`gh release create <tag> --title <tag> --notes-file <英文说明>`；
  补传资产用 `gh release upload <tag> <文件> --clobber`。`GITHUB_TOKEN` 失效时用
  `env -u GITHUB_TOKEN gh ...` 走 keyring 凭据，不要为此回退到手改网页。
- **发布后核对**：`gh release view <tag> --json assets` 的资产数量必须等于
  wheel 版本数 + 1（sdist），并与 PyPI 同版本的文件清单一致。PyPI 上传后逐项核对文件名、版本和 wheel 标签与本地构建清单一致。
