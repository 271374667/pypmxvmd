# 测试规范

## 1. 测试目标

测试必须回答“哪个实现对哪个输入验证了哪些行为”。测试数量、覆盖率百分比和进程退出码都不能单独证明格式兼容性。

所有缺陷修复至少包含：

1. 修复前可以稳定失败的最小回归测试。
2. 修复后的行为断言。
3. 相关边界值或同类枚举值测试。
4. 与其他解析路径相关时的 parity 测试。

## 2. 测试分层

| 层次 | 数据来源 | 默认测试是否运行 | 目标 |
|---|---|---|---|
| 单元测试 | 内存构造 | 是 | 字段、模型、I/O 原语和错误行为 |
| 合成往返 | 项目生成的小文件 | 是 | 读写协议和边界组合 |
| 公开语料回归 | 可再分发真实文件 | 是 | 真实生态兼容性 |
| 私有语料回归 | 外部配置目录 | 否 | 扩展模型兼容性，不进入公开仓库 |
| Cython parity | 与标准路径相同数据 | 专门任务 | 优化路径语义一致性 |
| benchmark | 固定数据和环境 | 否 | 趋势分析，不替代正确性 |

如果新增 pytest marker，必须在 `pyproject.toml` 注册，同一提交内补充运行命令。严格 marker 配置下禁止先使用未注册 marker。

## 2.1 影响范围与并行执行

- 默认测试范围是本次修改直接影响的测试，加上相邻的公开契约/回归测试；小范围改动不要求每次运行耗时的全量套件。
- 只有跨模块大范围修改、底层 reader/writer/model 契约修改，或用户明确要求时，才运行全量正确性测试。
- 开发环境默认通过 `pytest-xdist` 使用 `-n auto` 并行 worker；需要可重复的单进程调试时显式传 `-n 0`。
- benchmark 必须显式串行运行（例如 `pytest -n 0 -m benchmark`），不能把并行耗时当作基准结果。
- 交付报告必须写明测试文件/筛选条件、`-n` 参数、passed/failed/skipped/deselected 数量，以及未运行测试和理由。

## 3. 语料发现

- 必需语料缺失必须失败，例如 `assert files, "required VMD corpus is missing"`。
- 只有明确可选的能力可以 `pytest.skip()`，跳过原因必须可操作。
- 文件列表必须排序，避免不同文件系统顺序导致只测到不同的“第一个文件”。
- 真实语料测试应使用 `pytest.mark.parametrize` 为每个文件生成独立 case；一个样本失败不能阻止其他样本报告结果。
- 禁止 `files[0]` 或 `files[:1]` 代表整个语料库。
- 测试 ID 应使用稳定、可读的语料 ID，不依赖个人绝对路径。

## 4. 断言质量

- 禁止 `try/except Exception` 后只打印堆栈；pytest 必须看到失败。
- 禁止用裸 `return` 表示测试未执行。
- 禁止只有 `result is not None`、Header 相等或 section 数量相等就宣称 parser parity。
- 读写往返至少比较所有被声明支持的字段；必要时提供集中式深度比较 helper。
- 二进制字节不要求天然完全相同，除非实现声明无损写回；一般应验证语义往返和二次写入稳定性。
- 非法、截断和越界输入必须断言具体异常类型，并检查错误包含足够上下文。
- 浮点值使用 `pytest.approx` 或项目统一容差，不能把明显误差藏在过宽容差中。

## 5. 文件系统隔离

- 所有测试输出必须写入 pytest 的 `tmp_path`/`tmp_path_factory`。
- 禁止在 `tests/` 或 `tests/data/` 下创建、修改、删除 `.pmx`、`.vmd`、`.vpd`、`.txt` 输出。
- 输入语料按只读处理。往返测试先读取原件，再把输出写到临时目录。
- 测试完成后 `git status --short` 不应出现新生成物或语料修改。
- 不使用开发者个人绝对路径，不依赖当前工作目录。

## 6. PMX、VMD、VPD 最低断言

PMX 回归至少检查：Header、顶点和权重、面、纹理、材质、骨骼和 IK、Morph、显示枠、刚体、关节；PMX 2.1 还必须检查 Soft Body。

VMD 回归至少检查：Header、Bone、Morph、Camera、Light、Shadow、IK display，并覆盖为空的 section。

VPD 回归至少检查：模型名、Bone pose、Morph pose、日文名称和支持的编码。

每个文件实际应检查哪些特性，记录在语料 manifest 的 `expected_features` 中。

## 7. 路径一致性测试

对于同一输入，至少建立以下关系：

```text
标准 Python 结果
  == fast Python 结果
  == Cython 结果（扩展可用时）
  == writer 后重新读取结果（实现声明支持写入时）
```

比较必须是字段级语义比较。性能测试只能在对应正确性比较已经通过后运行。

## 8. 当前恢复门槛

截至 2026-07-30，Python 3.11/Cython 基线是：

```text
156 passed, 2 deselected
```

恢复测试的近期门槛：

1. 将现有写入源码目录的测试迁移到 `tmp_path`。
2. 移除吞异常、裸 `return` 和只打印不断言的测试。
3. 给 TDA、YYB、Sour 和各 VMD 建立更完整的字段预期。
4. 把当前 smoke/parity 断言扩展为完整字段级比较。

常用验证命令：

```powershell
uv run pytest -ra
uv run pytest tests/test_complete_coverage.py -ra
uv run pytest tests/test_parser_optimization.py -ra
uv run pytest tests/test_cython_parsers.py -ra
git diff --check
git status --short
```

交付报告必须写明具体命令、通过/失败/跳过数量，以及没有运行的测试及原因。
