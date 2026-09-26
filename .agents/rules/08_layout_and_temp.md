# 08 · 目录布局与临时文件

新建目录、放置临时产物、处理大文件前读本文件。

## 1. 根目录白名单（根目录空间宝贵）

允许出现在根目录的：**`AGENTS.md`**、**`README.md`**、**`LICENSE`**、**`pyproject.toml`**、
**`uv.lock`**、**`setup.py`**、**`MANIFEST.in`**、**`mkdocs.yml`**、**`.readthedocs.yaml`**、
**`.python-version`**、**`.gitignore`**、**`.gitattributes`**、**`.github/`**，以及约定的代码与资源目录。

其余一律进子目录。**新目录要先确认它属于哪一类职责**（见 `03_architecture.md` §1）。

## 2. 代码与资源目录

| 目录 | 用途 | 纪律 |
| --- | --- | --- |
| `pypmxvmd/` | 库源码（包名即目录名，PyPA 惯例） | 不搬到 `src/`，改名会破坏打包与发布 |
| `tests/` | 自动测试 | 测试输出写 `tmp_path`，**不写进 `tests/data/`** |
| `tests/data/` | **测试语料（只读原件）** | 不是测试输出目录，见 `11_test_data_governance.md` |
| `scripts/` | 构建与维护脚本 | 一次性研究脚本不进这里，进 `temp/` |
| `docs/` | 公开文档 | 仅 `API.md`/`API_CN.md`/`index.md` 可自由提交 |
| `config/` | 人可编辑的配置和配置模板 | 新增配置进此目录；工具链强制定位的文件留根目录 |
| `data/` | 私有语料与程序运行数据 | 整体忽略；真实 PMX/VMD/VPD 原件只读 |
| `outputs/` | **构建与运行输出统一根**（打包产物、构建中间物、正式输出） | 结构见 `13_packaging_and_outputs.md`；整体忽略；**根下不直接放文件** |
| `bin/` | 项目依赖的 exe/dll 等二进制（**没有就不建此目录**） | 记录来源与版本，见 `13_packaging_and_outputs.md` §4 |
| `.agents/` | 规范、计划、知识 | **随仓库提交**；不进发布包、不进文档站点 |
| `.agents/tools/` | 项目文档编号与任务调度工具 | `newdoc.py`、`taskmgr.py` 纳入版本控制 |
| `.githooks/` | 版本控制内的 Git 钩子 | 当前只放 `commit-msg`；行尾由 `.gitattributes` 固定为 LF |
| `build/`、`dist/`、`site/`、`.venv/`、`.cache/`、`.pytest_cache/` | 产物与缓存 | 全部忽略，不提交；`build/`、`dist/` 的目标位置是 `outputs/` 子目录（见 `13` §5 现状对照） |

## 3. 配置文件集中地 `config/`

所有给人编辑的 TOML / JSON / YAML / INI / CFG、环境变量模板和配置样例统一放在根目录
`config/`。`pyproject.toml`、`uv.lock`、CI 文件、`.gitignore`、`.gitattributes` 等工具链或平台
强制定位的文件仍留原位。模板（`*.example.*`）入库；机器路径和密钥只放在 `*.local.*`，并保持忽略。

当前项目没有需要迁移的用户配置文件；后续新增配置遵守本节，不为此搬动包元数据。

## 4. 运行时数据 `data/`

程序会反复读取的状态、缓存、日志、历史、数据库，以及项目使用的本地真实 PMX/VMD/VPD
语料放在根目录 `data/`，默认整体不进 Git。`config/` 存人维护的默认值；`data/` 存机器或用户状态。
已有 `data/` 内容属于本地用户资产，规范化只添加 `/data/` 忽略规则，不移动、改名或覆盖其中内容。

只生成一次、程序不会回读的排查 dump 或中间文件放在 `temp/NNNN_用途/`；工具自管缓存
（如 `.venv/`、`__pycache__/`、`.pytest_cache/`、`.ruff_cache/`）保留在工具默认位置。

## 5. 临时工作区 `temp/`

**命名**：`temp/NNNN_<项目名>/`，四位数字递增。

```text
temp/
├── 0001_换装研究/           # 已存在：旧目录迁移而来
│   ├── scripts/            # 研究脚本与依赖
│   ├── data/               # 输入副本、输出、日志、报告（记录来源与 SHA-256）
│   └── docs/               # 该研究自己的说明
└── 0002_规范化迁移/         # 本次规范体系迁移的脚本与备份
    ├── migrate.py
    ├── backup/             # 被取代的旧规范文件
    └── snapshot_agents_before/   # 迁移前 .agents 全量快照
```

**纪律**：

- **禁止直接在 `temp/` 根下建文件**，一切进编号子目录。
- 一个实验的**全部产物放同一目录**（脚本 + 依赖 + 数据 + 输出），方便一起测试、一起删除。
- 临时脚本、研究数据、转换输出、截图、日志统一放这里，**不得散落在根目录、源码目录或测试目录**。
- 真实 PMX/VMD/VPD 原件**只读**；本地 `data/` 语料不提交、不覆盖，分析输出进入独立临时目录。
- `temp` 已被 `.gitignore` 忽略，**禁止用强制加入绕过该边界**。
- 用完即删（或归档到别处），不要让 temp 无限膨胀。

## 6. 大文件（>100MB）

- **不进 Git**。用硬链接或软链接放进 `temp/NNNN_xxx/data/`：
  ```powershell
  New-Item -ItemType HardLink -Path "temp\0001_xxx\data\big.pmx" -Target "G:\...\原件.pmx"
  New-Item -ItemType SymbolicLink -Path "..." -Target "..."
  cmd /c mklink /J "链接" "目标"     # 目录用 junction
  ```
- 同卷优先硬链接；跨卷或目录用符号链接 / junction。
- 链接失败时降级为"记录路径 + 哈希"的清单，不要直接复制大文件。

## 7. 清理原则

- 测试产生的临时文件由 pytest 的 `tmp_path` 管理，不手工清理。
- 研究结束后 `temp/NNNN_xxx/` 整体删除；有价值的结论转写成
  `.agents/docs/knowledge/` 下的编号文档后再删。
- 删除前确认：不在 `tests/data/`（语料原件）、不在用户工作树未提交改动里。
