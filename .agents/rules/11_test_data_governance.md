# 测试数据治理规范

## 1. 当前语料基线

截至 2026-07-30，本地存在：

```text
tests/data/test_models/   7 个 PMX
  [TDA]...                1 个
  [YYB]...                4 个
  [Sour]...               2 个

tests/data/test_vmds/     3 个 VMD
  爱我吧 - nameless.vmd
  扭.vmd
  Butt.vmd
```

这些本地文件由 `.gitignore` 中两个明确目录规则管理，并已形成 7 个 PMX、3 个 VMD 的独立 smoke case。它们不进入公开 wheel 或 CI 制品。

## 2. 数据分类

每个测试文件必须属于且只能属于以下一类：

- `synthetic`：项目自己构造，可以公开提交的小型样本。
- `public`：来源和许可证清晰、允许随仓库再分发的真实语料。
- `private`：只允许本地或私有 CI 使用的真实语料。
- `invalid`：专门用于错误处理的截断、越界或非法样本，必须说明生成方式。
- `artifact`：测试输出或转换结果，不属于输入语料，不得放进语料目录。

来源或再分发权限不明确的 TDA、YYB、Sour 和 VMD 文件，在确认前按 `private` 管理。禁止因为文件已经出现在本机就直接提交到公开仓库。

## 3. 原件保护

- 原始 PMX/VMD/VPD 和纹理按只读文件处理。
- 禁止测试、脚本和 AI 调用 writer 覆盖原件。
- 进行任何批量解析或迁移前，先在仓库外建立独立备份并记录 SHA-256。
- 需要生成输出时写入 `tmp_path` 或独立输出目录，输出文件名不得与输入相同。
- 发现原件发生变化时立即停止测试，记录差异，不用 writer 再次“修复”原件。

## 4. Manifest

恢复阶段应建立 `tests/data/manifest.json` 或同等结构化清单。每项至少包含：

```json
{
  "id": "tda-miku-v4x-1.00",
  "path": "test_models/[TDA].../model.pmx",
  "format": "pmx",
  "format_version": "2.0",
  "size": 1885845,
  "sha256": "...",
  "source": "...",
  "license": "...",
  "redistribution_allowed": false,
  "classification": "private",
  "expected_features": ["utf16le", "ik", "morph", "rigid_body", "joint"]
}
```

要求：

- `id` 稳定且唯一，重命名路径时不改变测试身份。
- `path` 使用仓库相对路径或私有语料根目录相对路径。
- `size` 和 `sha256` 用于发现意外修改，不替代格式断言。
- `expected_features` 必须由实际解析或可信工具确认，禁止根据模型作者名猜测。
- 清单更新和语料更新必须在同一变更中完成。

## 5. 公开与私有存储

推荐最终结构：

```text
tests/data/
  README.md
  manifest.json
  synthetic/
    pmx/
    vmd/
    vpd/
    invalid/
  public/
    pmx/
    vmd/
    vpd/
```

私有语料放在仓库外，通过环境变量提供：

```powershell
$env:PYPMXVMD_TEST_CORPUS = 'D:\MMD-Test-Corpus'
uv run pytest -m private_corpus -ra
```

不得把个人绝对路径写入测试、配置或 manifest。CI 下载公开语料时必须固定版本、URL 和 SHA-256；不得下载“最新版”。

## 6. `.gitignore` 规则

- 禁止使用 `data`、`test*`、`*.txt` 这类会吞掉合法项目资产的宽泛规则。
- 忽略规则必须指向明确目录，例如 `/tests/data/private/`、`/tests/artifacts/`。
- 合成和已批准公开语料必须可被 Git 发现；私有语料必须同时有独立备份。
- 修改 `.gitignore` 后使用 `git check-ignore -v <path>` 验证代表性公开、私有和输出文件。

## 7. 测试使用要求

- 测试由 manifest 驱动或使用确定性排序，不依赖文件系统枚举顺序。
- 每个正式语料至少被一个自动测试引用。
- 每个语料独立报告结果，不能因前一个文件失败而隐藏后续文件。
- 大模型的 smoke parse、字段断言和 round-trip 分开，避免一个笼统慢测试承担全部职责。
- 不因测试太慢而默认只测第一个文件；应通过 marker 或 CI 分层管理运行时间。

## 8. 新语料接收检查

1. 在仓库外隔离原文件并查明来源。
2. 计算大小和 SHA-256。
3. 确认许可证、作者要求和再分发权限。
4. 用至少两个可信实现或检查工具确认格式和预期特性。
5. 判断应为 public、private、synthetic 或 invalid。
6. 登记 manifest。
7. 增加明确断言并验证原件没有被修改。
8. 才能决定是否加入 Git、Git LFS 或私有语料存储。
