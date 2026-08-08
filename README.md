# Git Repository Organizer Skill

A safety-first Codex skill for auditing and organizing Git branches, worktrees,
commits, integrations, cleanup, and remote synchronization.

It keeps local branches, remote-tracking refs, worktrees, and hosted remotes as
separate state layers. Analyze mode is strictly non-mutating: when live remote
state matters it uses `git ls-remote`, without fetching, merging, pulling,
committing, switching branches, or changing worktree contents.

## Install

Requirements: Git, Python 3.9 or newer, and a Codex installation that supports
skills.

```text
Use $skill-installer to install https://github.com/zhifengjiang/git-repo-organizer/tree/main/skills/git-repo-organizer
```

Alternatively, copy the repository's `skills/git-repo-organizer` directory to
`~/.codex/skills/git-repo-organizer`. Restart Codex or begin a new task after
installation.

## Use

```text
Use $git-repo-organizer to audit this Git repository and propose a safe cleanup plan.
```

For a read-only script-level inventory:

```bash
python3 ~/.codex/skills/git-repo-organizer/scripts/audit_git_state.py \
  --repo /path/to/repository \
  --format markdown
```

The bundled script never fetches, stages, commits, merges, deletes, or pushes.
Analyze mode uses `git ls-remote` when live remote state is needed. Refresh mode
may fetch remote-tracking refs. Destructive or history-rewriting operations
require an explicit user decision.

## 中文快速开始

安装：

```text
使用 $skill-installer 安装 https://github.com/zhifengjiang/git-repo-organizer/tree/main/skills/git-repo-organizer
```

也可以把仓库中的 `skills/git-repo-organizer` 目录复制到
`~/.codex/skills/git-repo-organizer`。重启 Codex 或新建任务，然后输入：

```text
使用 $git-repo-organizer 盘点当前 Git 仓库，并给出安全的整理方案。
```

默认分析严格不修改本地状态；需要实时远端信息时使用 `git ls-remote`，不会
自动 fetch、pull、merge、提交、切换分支或修改工作区。删除远端分支、强制
推送、改写共享历史或丢弃改动前，必须获得明确确认。

## Privacy

The source repository contains no credentials, account data, machine-specific
paths, or private project names. Audit output is different: it can include the
target repository's local paths, branch names, commit and stash subjects,
worktree paths, and sanitized remote URLs. Review generated Markdown or JSON
before sharing it publicly.

源码本身不包含账号、密钥、本机路径或私有项目名称。但审计结果可能包含被检查
仓库的路径、分支名、提交或 stash 主题以及经过脱敏的远端地址。公开审计结果前，
请先人工检查。

## Package layout

```text
git-repo-organizer/
├── README.md
├── LICENSE
└── skills/git-repo-organizer/
    ├── SKILL.md
    ├── agents/openai.yaml
    ├── references/decision-matrix.md
    └── scripts/audit_git_state.py
```

## Validate

```bash
python3 -m py_compile skills/git-repo-organizer/scripts/audit_git_state.py
python3 skills/git-repo-organizer/scripts/audit_git_state.py --help
python3 skills/git-repo-organizer/scripts/audit_git_state.py \
  --repo /path/to/repository \
  --format json
```

## License

MIT. See [LICENSE](LICENSE).

This is a community project and is not an official OpenAI product.
