# Git repository action matrix

Read this reference before any operation that changes commits, refs, worktrees, the index, or a remote.

## Contents

- [Authorization boundary](#authorization-boundary)
- [Refresh and pull decisions](#refresh-and-pull-decisions)
- [Commit decisions](#commit-decisions)
- [Integration decisions](#integration-decisions)
- [Local branch deletion gates](#local-branch-deletion-gates)
- [Remote branch deletion gates](#remote-branch-deletion-gates)
- [Worktree decisions](#worktree-decisions)
- [Backup and recovery](#backup-and-recovery)
- [Validation and handoff](#validation-and-handoff)

## Authorization boundary

| User intent | Allowed by default | Require a concrete request | Require explicit confirmation immediately before |
|---|---|---|---|
| Analyze, inspect, explain | Read Git state and diffs; use ls-remote for live remote tips without updating refs | Fetch, pull, merge, synchronize, or otherwise change local branches and worktrees | Rewrite history, force-push, or discard changes |
| Refresh, fetch all remotes | Fetch and prune remote-tracking branch refs | Fetch tags, create local tracking branches | Overwrite or delete a tag |
| Commit local code | Stage reviewed logical groups, validate, commit | Push the new commits | Amend, bypass hooks, include suspicious files |
| Merge or consolidate | Create a clean integration branch/worktree, integrate named branches, validate | Update the base branch, push | Rewrite shared history or discard conflict sides wholesale |
| Clean up | Remove a proven-clean linked worktree; delete a clearly deletable local branch (content fully merged into base) with normal deletion | Archive or delete unique but intentionally obsolete work | Force-delete a branch, dirty worktree, remote ref, stash, or recovery ref |
| Synchronize or publish | Fast-forward or push the named branch when safe | Set upstream for a new branch | Force-with-lease, protected/default branch update when intent is ambiguous |

## Refresh and pull decisions

| State | Action |
|---|---|
| Multiple remotes need refreshing | Use fetch --all --prune --no-tags; analyze each remote separately |
| Live remote truth is needed during analysis | Use ls-remote --symref --heads for each remote; compare without changing cached remote-tracking refs |
| Remote-only branch exists | Leave it remote-only unless the user asks to work on it locally |
| Clean local branch is behind upstream only | Use pull --ff-only or fetch plus merge --ff-only |
| Local branch has a same-name remote and analysis is starting | Read cached refs and use ls-remote if live state is needed; report ahead/behind or divergence without fetching or merging |
| Local branch is ahead only | Review outgoing range, then push if authorized |
| Local and upstream diverged | Inspect both unique ranges; merge or rebase according to ownership and policy |
| Upstream missing | Report it; set one only when the intended remote branch is unambiguous |
| Tag would be clobbered | Preserve both object IDs, continue branch fetch with no-tags, resolve tag identity separately |

## Commit decisions

| State | Action |
|---|---|
| One coherent change | Stage exact files or hunks, validate, commit |
| Mixed features in the same files | Use add -p and build several independently reviewable commits |
| Large untracked output or local tooling artifacts | Exclude unless repository policy explicitly requires them |
| Generated tracked file changed | Verify the authoritative generator and regenerate before a separate commit |
| Lockfile changed only in formatting or quote style | Verify no dependency version changed; ask the user before restoring or committing it |
| Secret-like or credential files appear | Stop staging and report the risk without printing secret contents |
| Hooks fail | Fix the cause and create a new commit attempt; do not bypass or amend by default |

## Integration decisions

| Evidence | Preferred strategy |
|---|---|
| Complete feature branch with meaningful history based near current base | Merge in a clean integration worktree |
| Small independent fix | Cherry-pick the reviewed commit |
| Old branch contains a few still-needed changes among obsolete history | Port or cherry-pick only the needed patches |
| Histories differ but git cherry shows patch equivalence | Treat content as already represented; retain evidence before cleanup |
| Candidate tree already equals the base tree | Do not create an empty merge commit; verify patch equivalence and retain evidence |
| Branch is an older or alternative implementation of behavior already in the base | Compare commit-by-commit and file-by-file; archive the tip with a tag and delete only after explicit confirmation; do not merge |
| Two branches changed the same behavior differently | Perform a semantic merge and validate current business behavior |
| Local base and remote base diverged | Integrate the remote base first in a clean worktree; never force-push over it |

For semantic conflicts, compare the base version, both sides, tests, and current call sites. Do not resolve a directory or file wholesale with ours or theirs.

## Local branch deletion gates

A branch is **clearly deletable** only when its content is fully merged into the intended base: by ancestry, or by verified patch equivalence with zero unique commits and unique patches.

All gates must pass:

1. The branch is not checked out in any primary or linked worktree.
2. No owning worktree contains staged, unstaged, untracked, or conflicted files.
3. The branch has no required unique commits or patches.
4. Any patch-equivalent conclusion was verified, not inferred from commit subjects.
5. Stashes and detached work related to the branch were accounted for.
6. A recovery ref (archive tag or branch) exists if the branch is obsolete but not merged by ancestry.
7. Normal git branch -d succeeds, or the branch is fully merged into the remote base while the local base is behind (so -d refuses). Prefer syncing the local base first; use git branch -D only with explicit user approval after proving the content already exists in the remote base.

## Remote branch deletion gates

For remote deletion, clearly deletable additionally means the merged-content evidence holds against the remote base itself (or the local base was pushed first). Content merged only into an unpushed local base does not qualify.

In addition to all local gates:

1. Confirm the exact remote and full ref name.
2. Refresh that remote immediately before deletion.
3. Verify the branch is not the remote default branch.
4. Verify no active collaboration or release process still depends on it when that information is available.
5. Show whether its tip is contained in the intended remote base or preserved elsewhere.
6. Require explicit user authorization for git push REMOTE --delete BRANCH.

## Worktree decisions

| Worktree state | Action |
|---|---|
| Clean linked worktree, branch retained | Remove the worktree; keep the branch |
| Clean linked worktree, branch clearly deletable (fully merged) and unwanted | Remove worktree first, then delete branch |
| Clean linked worktree, branch superseded by an evolved base implementation | Remove worktree (commits remain), archive the tip with a tag, then delete the branch after user confirmation |
| Dirty linked worktree | Commit logical work or create a recovery branch and backup before any removal |
| Detached worktree, HEAD is an ancestor of the remote base and clean | Already merged; remove safely without a recovery branch after user confirmation |
| Detached worktree, HEAD is an ancestor of the remote base but has untracked artifacts | Verify the artifacts are generated/regenerable and unrelated to handwritten work before `git worktree remove --force` |
| Detached worktree, HEAD is not an ancestor of the base | Create a named recovery branch at HEAD and keep it before any removal, even if the worktree looks clean |
| Dirty detached worktree | Create a named recovery branch at HEAD, commit or export all staged/unstaged/untracked work, verify recovery, then consider removal |
| Registered path is missing or marked prunable | Verify no recoverable directory or unique commit remains before prune |
| Primary worktree | Never call it external and never remove it with git worktree remove |

## Backup and recovery

Prefer a named branch over an ambiguous stash for long-lived recovery:

~~~bash
git branch codex/recovery-YYYYMMDD-description HEAD
~~~

If the worktree is dirty, a branch alone does not save uncommitted files. Commit them on a recovery branch or export reviewed patches plus untracked files to a user-approved location. Verify the recovery artifact before cleanup.

When archiving an obsolete branch before deletion, create `archive/YYYY-MM-DD/<branch>` at the exact tip, verify it resolves to the intended hash, and only then delete the branch.

## Validation and handoff

After each mutation:

1. Re-run the audit script.
2. Confirm expected tips, upstreams, worktree paths, and dirty counts.
3. Run focused tests for the integrated behavior.
4. Before pushing a base branch, fetch the target remote again and recompute ahead/behind.
5. Report successful actions, unchanged protected state, remaining risks, and exact next decisions.
