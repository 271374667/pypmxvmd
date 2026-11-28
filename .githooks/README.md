# .githooks —— 把代码检查钉在提交入口

本目录是**版本控制内的 git 钩子**，配合 `git config core.hooksPath .githooks` 生效。
规则细节见 `.agents/rules/05_git_and_commits.md` §11。

> **提交信息不受钩子强制**：commit message 的格式与内容约束只作为文档建议与模板
> （见 `rules/05` §4），本目录**不安装 `commit-msg` 钩子**。提交者自行遵守规范。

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
Windows 上钩子由 Git for Windows 自带的 `sh` 执行，不依赖 Python 环境。

> ⚠ **钩子文件必须是 LF 行尾**：CRLF 会让 `sh` 报 `bad interpreter` / `command not found`，
> 钩子就静默失效了。`.gitattributes` 里的 `eol=lf` 规则**不要删**。

## 唯一的钩子：pre-commit

| 钩子 | 检查内容 | 不放行的后果 |
| --- | --- | --- |
| `pre-commit` | 对**本次暂存**的 `.py` 文件跑 `uv run ruff check`、`uv run ruff format --check`、`uv run ty check` | 拒绝本次提交 |

只查**本次暂存**的文件，是为了保护工作树里其它未提交改动；钩子是**检查型**，不自动改文件
（修复顺序见 `rules/06` §4）。

## 逃生舱与调优

| 用途 | 做法 |
| --- | --- |
| 临时跳过全部检查 | `PAI_SKIP_HOOKS=1`（PowerShell：`$env:PAI_SKIP_HOOKS = "1"`） |
| 单个提交绕过钩子 | `git commit --no-verify`——**仅在用户明确要求时使用，并在交付说明里写明** |
| 彻底不装钩子 | 不开 `core.hooksPath`，或 `git config --unset core.hooksPath` |

**AI 纪律**：不得为了让自己的提交通过而使用 `--no-verify`，也不得擅自修改钩子放宽校验；
钩子拦下来的问题（lint / 类型检查失败）要如实报告，并给用户选择。

## 失败安全

钩子的前提是"不要误伤"：非 Python 项目、缺 `pyproject.toml`、缺 `uv`、缺 `ruff` / `ty` 时
一律**打印警告并放行**，只有**检测到确定的问题**（lint / 类型不过）才拒绝。
如果钩子因为环境异常把正常提交堵死了，先修环境或用上面的逃生舱，不要删掉钩子。

## 与 `pre-commit` 框架的区别

本目录用的是 **git 原生钩子**，不是 <https://pre-commit.com> 那个框架。
不引入 `.pre-commit-config.yaml`：本项目的工具配置统一放在 `pyproject.toml`（见 `rules/06` §3）。
