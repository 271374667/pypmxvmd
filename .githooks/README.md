# .githooks —— 把 git 约束钉在提交入口

本目录是**版本控制内的 git 钩子**，配合 `git config core.hooksPath .githooks` 生效。
规则细节见 `.agents/rules/05_git_and_commits.md` §11。

## 为什么不用 `.git/hooks/`

`.git/hooks/` 不进版本控制：换机器、换目录、新克隆、新建 worktree 一律丢失，
每个人装的钩子还不一样。`.githooks/` 随仓库走，**所有 worktree 自动共享同一份**，
规则和代码一起 review、一起回滚。

## 安装

```powershell
git config core.hooksPath .githooks
```

脚手架（`project-ai-normalize` 的 `scaffold.py`）在生成项目时会自动完成这一步，
并在 `.gitattributes` 里写入 `.githooks/* text eol=lf`；跳过钩子安装时手工执行上面这条命令即可。
Windows 上钩子由 Git for Windows 自带的 `sh` 执行，只依赖 sed/grep，不依赖 Python 环境。

> ⚠ **钩子文件必须是 LF 行尾**：CRLF 会让 `sh` 报 `bad interpreter` / `command not found`，
> 钩子就静默失效了。`.gitattributes` 里的 `eol=lf` 规则**不要删**。

## 唯一的钩子：commit-msg

钩子**只负责提交信息第一行的格式**，其他一概不管：

| 钩子 | 检查内容 | 不放行的后果 |
| --- | --- | --- |
| `commit-msg` | 第一行符合 `aaa(bbb): ccc`；第一行全角字符自动替换为半角 | 格式不符时拒绝本次提交 |

**检查范围（2026-09-21 收紧）**

- **只看第一行**（第一个非注释、非空行）：必须符合 `aaa(bbb): ccc`，
  正则 **`^.*?\(.*?\)\s*:.+?$`**——scope 括号必填，括号内外字符集不限（可用中文），
  冒号后的描述至少一个字符。
  **正文其余行完全不做检查**——AI 签名、trailer、空值等一律不问。
- **全角字符自动替换**：第一行里的 U+FF01–U+FF5E（全角标点与全角字母数字）逐字符映射为
  对应半角（如 `（）：ＡＢ１２` → `():AB12`），全角空格（U+3000）替换为普通空格；
  替换后若冒号紧贴非空白字符（全角冒号替换后常没带空格），自动补一个空格。
  改写直接落在提交信息文件上，无需重打。汉字与《》、。等 CJK 标点不在替换范围。
  实现是字节级字面替换（sed 逐字符映射），不依赖 locale 的多字节支持，结果确定。
- **不做其他检查**：不扫密钥、不拦大文件、不查 AI 签名——密钥与大文件的把关
  由 AI 在提交前自检（见 `rules/05` §7），签名约束见 `rules/05` §4.2。
- 合并提交、`Revert` / `fixup!` / `squash!` 自动放行。

**设计边界（2026-09-18 确认）**

- **没有 `pre-commit` 钩子，以后也不加**：钩子不跑 ruff / ty / 测试，
  提交前后都不自动运行测试——测试和提交是两个独立动作，
  checkpoint 提交（小功能、中间态的连续提交）不应被测试拖慢。
- lint / format / 类型检查是**写代码阶段的职责**，不挂在每次提交/推送上：
  任务全部完成后的收尾阶段，由 AI 统一跑一次
  `uv run ruff format` → `uv run ty check` 把干净代码交出去，而不是靠钩子拦截（见 `rules/06` §4）。

## 逃生舱与调优

| 用途 | 做法 |
| --- | --- |
| 临时跳过检查 | `PAI_SKIP_HOOKS=1`（PowerShell：`$env:PAI_SKIP_HOOKS = "1"`） |
| 单个提交绕过钩子 | `git commit --no-verify`——**仅在用户明确要求时使用，并在交付说明里写明** |
| 彻底不装钩子 | 不开 `core.hooksPath`，或 `git config --unset core.hooksPath` |

**AI 纪律**：不得为了让自己的提交通过而使用 `--no-verify`，也不得擅自修改钩子放宽校验；
钩子拦下来的问题要如实报告，并给用户选择。

## 失败安全

钩子的前提是"不要误伤"：非 git 仓库、环境异常时
一律**打印警告并放行**，只有**检测到确定的问题**（第一行格式不合规）才拒绝。
如果钩子因为环境异常把正常提交堵死了，先修环境或用上面的逃生舱，不要删掉钩子。

## 与 `pre-commit` 框架的区别

本目录用的是 **git 原生钩子**，不是 <https://pre-commit.com> 那个框架。
不引入 `.pre-commit-config.yaml`：本项目的工具配置统一放在 `pyproject.toml`（见 `rules/06` §3），
且 lint / 类型检查不进钩子，由 AI 在收尾提交前主动执行。
