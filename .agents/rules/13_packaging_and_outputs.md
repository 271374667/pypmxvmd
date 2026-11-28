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
  构建中间物放 `outputs/02_build/`。本地 wheel 脚本和 CI 已使用 `outputs/01_dist/`。
- `outputs/` 整体加入 `.gitignore`。
- 与 `temp/` 的区别：删除 `outputs/` 里的产物需要重新构建或运行；`temp/` 里的消耗品可随时删除。

## 4. 二进制依赖 `bin/`

- 项目依赖的 exe / dll / pyd 之外的原生二进制等，放根目录 **`bin/`**，
  并在说明文档或 knowledge 里记录**来源与版本**。
- **没有二进制依赖就不要创建 `bin/`** —— 根目录保持简洁。
- `bin/` 下大文件（>100MB）按 `rules/08` §6 处理；是否进 Git 由许可证与体积决定，默认问用户。

## 5. pypmxvmd 现状对照（版本 2.8.0；规范升级前基线 `487225c`）

| 规则 | 现状 | 结论 |
| --- | --- | --- |
| 版本常量 | `__version__` 在 `pypmxvmd/__init__.py`；pyproject、uv.lock 与文档由 `scripts/change_version.py` 一次同步 | ✓ 单一入口，`--check` 可校验漂移 |
| 版本可见性 | 库形态：`__version__` 已导出（`__all__` 含它），`common/pmx/outfit.py` 内部使用 | ✓ 满足 |
| 打包脚本 | `scripts/build_wheels.py`（cibuildwheel）、`build_cython.py`、`verify_wheel.py` | ✓ 已脚本化，用户可自行运行 |
| 分发输出 | 本地 wheel 脚本和 CI 使用 `outputs/01_dist/`；验证脚本接收输出目录参数 | ✓ 分发物统一进入 outputs |
| 构建缓存 | setuptools/Cython 可生成工具中间文件；工具自管缓存按工具生命周期处理 | 保持被忽略，不纳入源码提交 |
| `bin/` | 无独立二进制依赖（Cython 编译的 `.pyd` 在包内随 wheel 发布） | ✓ 不创建 |
