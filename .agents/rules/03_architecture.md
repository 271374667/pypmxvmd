# 03 · 架构与扩展规则

新增模块、跨模块调用、重构、动解析器/写入器前读本文件。

## 0. 适用范围：本项目是库，不套 MVP / MVVM

- 规范上游的默认架构是「分层 + MVP（有数据绑定框架时改用 MVVM）」，面向**带界面的应用程序**
  （Presenter 持有 View + Model、MainPresenter 组装子 Presenter）。`pypmxvmd` 是**零运行时依赖的文件读写库**，
  没有表现层，**不适用**；不得为了对齐模板给库硬套 presenter / view 目录。
- 本仓库以后若新增 GUI / CLI 应用（独立入口、独立目录），那部分按「分层 + MVP」组织：
  表现层 → 业务层（model：service → domain → entity）→ 数据层，依赖单向；并在 `.agents/ARCHITECTURE.md` 写明。
- 无论库还是应用都适用的通用条款：
  - **单向依赖、下层不回调上层**；需要外部能力时在上层定义抽象接口（`ABC` / `Protocol`），由下层实现并注入。
  - **一对多是推荐做法**：一个上层模块调用多个下层模块是解耦良好的标志；**禁止同级模块互相调用**，
    横向协作由更上一层装配；**禁止**为某个调用方定制专用下层模块。
  - **禁止跨多层跳级调用**；无业务状态的全局工具 / 常量对所有层可见，是唯一例外。
  - **包名统一用名词复数**（`models` / `parsers` / `io`），模块文件名与类名用单数语义（`pmx_parser.py` → `PmxParser`）。
  - **数据类 / 枚举 / 常量就地定义**：只被一个模块或包用到的直接定义在那里，不上提到全局。
  - **配置文件进根目录 `config/`，运行时数据进 `data/`**（见 `08_layout_and_temp.md` §3–4）；
    配置来源优先级：默认常量 < 配置文件 < 环境变量 < 命令行参数；魔法数字提取为具名常量并注明单位。

## 1. 模块边界（职责地图）

```text
pypmxvmd/__init__.py             公开 API 和便捷函数（导出面 = 兼容性契约）
pypmxvmd/common/io/              二进制、文本和文件 I/O（含 Cython _fast_binary）
pypmxvmd/common/models/          PMX、VMD、VPD 数据模型
pypmxvmd/common/parsers/         标准、快速和 Cython 三条解析路径
pypmxvmd/common/pmx/             PMX 文档级能力：document / transaction / legacy_patch
scripts/                         构建与维护脚本（build_cython、build_wheels、verify_wheel）
tests/                           自动测试
tests/data/                      测试语料（只读，不是测试输出目录）
docs/                            公开用户文档（API.md、API_CN.md、index.md）
.agents/                         规范、计划与知识（随仓库提交，不进发布包）
```

- **新增代码必须放在拥有该职责的模块内。**
- 只有在**确实消除重复或隔离复杂边界**时才新增抽象层。

## 2. 依赖方向

```
公开 API (pypmxvmd/__init__.py)
        ↓
文档层 (common/pmx: document / transaction / legacy_patch)
        ↓
模型层 (common/models)        解析层 (common/parsers)
        ↓                            ↓
              基础设施 (common/io)
```

- 模型层**不反向依赖**文档层；解析层只依赖 models 与 io。
- 公开 API 是收敛面：内部实现可改，`__init__.py` 的导出名、签名、返回类型、异常类型不可随意变。

## 3. 三条解析路径的一致性契约

| 路径 | 位置 | 角色 |
| --- | --- | --- |
| 标准 Python | `common/parsers/` 纯 Python 模块 | **语义基准** |
| fast Python | 同目录下的优化实现 | 性能路径 |
| Cython | `*.pyx`（编译为 `_fast_*`） | 可选加速 |

规则：三者必须**读取相同输入、产生相同模型、拒绝相同非法输入**。
任何一条路径单独定义格式行为 = 缺陷。修改任一路径都要跑 parity 测试（见 `10_testing_spec.md`）。

## 4. 扩展方式（加新能力时按顺序判断）

1. **能不能加一个类 / 函数？** 新行为 = 新实现 + 注册，避免改老代码。
2. **能不能加一个参数？** 而不是复制一份函数改两行。
3. **确实要改现有类时**：先确认公开契约（docstring 描述的语义），保持向后兼容；
   不兼容的改动必须先说明影响面并同步 `docs/API.md`、`docs/API_CN.md`。

具体手法：

- 可替换实现 → 定义 `Protocol` / `ABC` + 注册表。
- 可配置项 → 收敛进 dataclass 配置对象。
- 可选行为 → 策略对象 / 钩子，而不是在方法里堆 `if`。

## 5. 重构纪律

- **重构与功能修改分开提交**：先"纯重构，行为不变"，再"功能改动"。
- 重构前确认现有行为有测试覆盖；没有 → **先补测试**再重构。
- 禁止"顺便"重构无关模块（见 `02_code_style.md` §1）。
- 大型重构必须建 checkpoint，每完成一个可测试的子步骤就提交（见 `07_task_tracking.md`）。

## 6. 归档与兼容

- 历史快照、被取代的设计文档移入对应 `_archive/`，**不再被引用**。
- 被删除/改名的公开 API 必须留下迁移说明与 deprecation 路径。
- PMX 2.0 与 2.1 的差异处理集中在解析层，不要在业务代码里散落 `if version == 2.1`。

## 7. 架构决策记录（ADR）

凡是**非直觉的架构选择**（为什么保留三条解析路径、为什么某个字段这样兜底、
为什么 canonical 读写不等于字节无损），必须同时留痕在两处：

1. 代码 docstring 的 `Note:` 简短说明；
2. `.agents/docs/knowledge/software/` 下新建 `NNNN_*.md`（背景、备选方案、选择理由）。

否则下一次会话会把深思熟虑的取舍当成随手写法改掉。
