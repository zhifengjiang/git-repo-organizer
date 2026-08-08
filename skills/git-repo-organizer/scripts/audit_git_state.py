#!/usr/bin/env python3
"""Read-only Git repository inventory for branches, remotes, and worktrees."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable


class GitError(RuntimeError):
    pass


def run_git(repo: str, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    proc = subprocess.run(
        ["git", "-C", repo, *args],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        message = proc.stderr.strip() or proc.stdout.strip() or "unknown Git error"
        raise GitError(f"git {' '.join(args)} failed: {message}")
    return proc


def git_output(repo: str, *args: str, check: bool = True) -> str:
    return run_git(repo, *args, check=check).stdout.rstrip("\n")


def redact_url(value: str) -> str:
    """Remove common credential material while preserving a useful remote identity."""
    redacted = re.sub(
        r"(?P<scheme>[a-zA-Z][a-zA-Z0-9+.-]*://)[^/@\s]+@",
        r"\g<scheme><redacted>@",
        value,
    )
    redacted = re.sub(r"^[^/@:\s]+@(?=[^/:\s]+:)", "<redacted>@", redacted)
    redacted = re.sub(r"([?&][^=#&\s]+)=([^&#\s]*)", r"\1=<redacted>", redacted)
    redacted = re.sub(r"#.*$", "#<redacted>", redacted)
    redacted = re.sub(
        r"(?i)\b(?:github_pat_|gh[pousr]_|glpat-|xox[baprs]-)[a-z0-9_-]{12,}\b",
        "<redacted-token>",
        redacted,
    )
    return redacted


def ref_exists(repo: str, ref: str) -> bool:
    return run_git(repo, "show-ref", "--verify", "--quiet", ref, check=False).returncode == 0


def split_counts(value: str) -> tuple[int, int]:
    left, right = value.strip().split()
    return int(left), int(right)


def compare_refs(repo: str, left: str, right: str) -> dict[str, int] | None:
    proc = run_git(repo, "rev-list", "--left-right", "--count", f"{left}...{right}", check=False)
    if proc.returncode != 0:
        return None
    left_only, right_only = split_counts(proc.stdout)
    return {"left_only": left_only, "right_only": right_only}


def is_ancestor(repo: str, older: str, newer: str) -> bool | None:
    proc = run_git(repo, "merge-base", "--is-ancestor", older, newer, check=False)
    if proc.returncode == 0:
        return True
    if proc.returncode == 1:
        return False
    return None


def cherry_counts(repo: str, base: str, branch: str) -> dict[str, int] | None:
    proc = run_git(repo, "cherry", base, branch, check=False)
    if proc.returncode != 0:
        return None
    unique = 0
    equivalent = 0
    for line in proc.stdout.splitlines():
        if line.startswith("+"):
            unique += 1
        elif line.startswith("-"):
            equivalent += 1
    return {"unique": unique, "equivalent": equivalent}


@dataclass
class WorktreeStatus:
    staged: int = 0
    unstaged: int = 0
    untracked: int = 0
    conflicts: int = 0

    @property
    def dirty(self) -> bool:
        return bool(self.staged or self.unstaged or self.untracked or self.conflicts)

    def to_dict(self) -> dict[str, Any]:
        return {
            "staged": self.staged,
            "unstaged": self.unstaged,
            "untracked": self.untracked,
            "conflicts": self.conflicts,
            "dirty": self.dirty,
        }


def parse_status(repo: str) -> WorktreeStatus:
    proc = subprocess.run(
        ["git", "-C", repo, "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise GitError(proc.stderr.decode("utf-8", "replace").strip() or f"cannot read status for {repo}")

    records = proc.stdout.split(b"\0")
    result = WorktreeStatus()
    skip_next = False
    conflict_codes = {"DD", "AU", "UD", "UA", "DU", "AA", "UU"}
    for raw in records:
        if not raw:
            continue
        if skip_next:
            skip_next = False
            continue
        text = raw.decode("utf-8", "replace")
        if len(text) < 3:
            continue
        code = text[:2]
        if code == "??":
            result.untracked += 1
            continue
        if code in conflict_codes:
            result.conflicts += 1
        else:
            if code[0] not in {" ", "?"}:
                result.staged += 1
            if code[1] not in {" ", "?"}:
                result.unstaged += 1
        if code[0] in {"R", "C"} or code[1] in {"R", "C"}:
            skip_next = True
    return result


def parse_worktrees(repo: str) -> list[dict[str, Any]]:
    output = git_output(repo, "worktree", "list", "--porcelain")
    blocks = [block for block in output.split("\n\n") if block.strip()]
    worktrees: list[dict[str, Any]] = []
    for index, block in enumerate(blocks):
        entry: dict[str, Any] = {
            "path": None,
            "head": None,
            "branch": None,
            "detached": False,
            "bare": False,
            "locked": None,
            "prunable": None,
            "kind": "primary" if index == 0 else "linked",
            "exists": False,
            "status": None,
        }
        for line in block.splitlines():
            key, _, value = line.partition(" ")
            if key == "worktree":
                entry["path"] = value
            elif key == "HEAD":
                entry["head"] = value
            elif key == "branch":
                prefix = "refs/heads/"
                entry["branch"] = value[len(prefix) :] if value.startswith(prefix) else value
            elif key == "detached":
                entry["detached"] = True
            elif key == "bare":
                entry["bare"] = True
            elif key == "locked":
                entry["locked"] = value or True
            elif key == "prunable":
                entry["prunable"] = value or True

        path = entry["path"]
        if path:
            entry["exists"] = os.path.isdir(path)
            if entry["exists"] and not entry["bare"]:
                try:
                    entry["status"] = parse_status(path).to_dict()
                except GitError as exc:
                    entry["status_error"] = str(exc)
        worktrees.append(entry)
    return worktrees


def parse_ref_records(repo: str, namespace: str) -> list[dict[str, Any]]:
    fmt = "%(refname:short)%00%(objectname)%00%(upstream:short)%00%(upstream:track)%00%(committerdate:iso8601-strict)%00%(subject)%00%(symref)"
    output = git_output(repo, "for-each-ref", "--sort=refname", f"--format={fmt}", namespace)
    result: list[dict[str, Any]] = []
    for line in output.splitlines():
        fields = line.split("\0")
        if len(fields) != 7:
            continue
        result.append(
            {
                "name": fields[0],
                "tip": fields[1],
                "upstream": fields[2] or None,
                "upstream_track": fields[3] or None,
                "committer_date": fields[4] or None,
                "subject": fields[5],
                "symref": fields[6] or None,
            }
        )
    return result


def remote_branch_map(repo: str, remotes: list[str]) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {}
    for remote in remotes:
        prefix = f"{remote}/"
        for record in parse_ref_records(repo, f"refs/remotes/{remote}"):
            if record["symref"] or not record["name"].startswith(prefix):
                continue
            branch = record["name"][len(prefix) :]
            if branch == "HEAD":
                continue
            result.setdefault(branch, []).append(
                {
                    "remote": remote,
                    "ref": record["name"],
                    "tip": record["tip"],
                    "committer_date": record["committer_date"],
                    "subject": record["subject"],
                }
            )
    return result


def choose_base(repo: str, requested: str | None, remotes: list[str]) -> str | None:
    if requested:
        proc = run_git(repo, "rev-parse", "--verify", f"{requested}^{{commit}}", check=False)
        if proc.returncode != 0:
            raise GitError(f"base ref does not resolve to a commit: {requested}")
        return requested

    for local in ("main", "master"):
        if ref_exists(repo, f"refs/heads/{local}"):
            return local

    for remote in remotes:
        proc = run_git(repo, "symbolic-ref", "--quiet", "--short", f"refs/remotes/{remote}/HEAD", check=False)
        if proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout.strip()

    for remote in remotes:
        for branch in ("main", "master"):
            if ref_exists(repo, f"refs/remotes/{remote}/{branch}"):
                return f"{remote}/{branch}"
    return None


def collect_stashes(repo: str) -> list[dict[str, str]]:
    fmt = "%gd%x00%H%x00%ci%x00%gs"
    output = git_output(repo, "stash", "list", f"--format={fmt}")
    stashes: list[dict[str, str]] = []
    for line in output.splitlines():
        fields = line.split("\0")
        if len(fields) == 4:
            stashes.append({"name": fields[0], "tip": fields[1], "date": fields[2], "subject": fields[3]})
    return stashes


def collect(repo_arg: str, base_arg: str | None) -> dict[str, Any]:
    repo = str(Path(repo_arg).expanduser().resolve())
    root = git_output(repo, "rev-parse", "--show-toplevel")
    common_dir = git_output(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    snapshot = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()

    remotes = [line for line in git_output(root, "remote").splitlines() if line]
    remote_info = []
    for remote in remotes:
        fetch_url = git_output(root, "remote", "get-url", remote, check=False)
        push_url = git_output(root, "remote", "get-url", "--push", remote, check=False)
        remote_info.append(
            {
                "name": remote,
                "fetch_url": redact_url(fetch_url),
                "push_url": redact_url(push_url),
            }
        )

    worktrees = parse_worktrees(root)
    worktree_by_branch: dict[str, dict[str, Any]] = {}
    for worktree in worktrees:
        branch = worktree.get("branch")
        if branch:
            worktree_by_branch[branch] = worktree

    local_records = {item["name"]: item for item in parse_ref_records(root, "refs/heads")}
    remote_records = remote_branch_map(root, remotes)
    base = choose_base(root, base_arg, remotes)
    branches = []

    for name in sorted(set(local_records) | set(remote_records)):
        local = local_records.get(name)
        remote_matches = remote_records.get(name, [])
        worktree = worktree_by_branch.get(name)
        comparison_ref = name if local else (remote_matches[0]["ref"] if remote_matches else None)

        upstream_relation = None
        if local and local["upstream"]:
            counts = compare_refs(root, name, local["upstream"])
            if counts is not None:
                upstream_relation = {
                    "ahead": counts["left_only"],
                    "behind": counts["right_only"],
                    "diverged": bool(counts["left_only"] and counts["right_only"]),
                }

        remote_relations = []
        if local:
            for remote_match in remote_matches:
                counts = compare_refs(root, name, remote_match["ref"])
                remote_relations.append(
                    {
                        **remote_match,
                        "local_ahead": counts["left_only"] if counts else None,
                        "local_behind": counts["right_only"] if counts else None,
                    }
                )
        else:
            remote_relations = remote_matches

        base_relation = None
        if base and comparison_ref:
            counts = compare_refs(root, base, comparison_ref)
            if counts is not None:
                base_relation = {
                    "base_only": counts["left_only"],
                    "branch_only": counts["right_only"],
                    "branch_is_ancestor_of_base": is_ancestor(root, comparison_ref, base),
                    "base_is_ancestor_of_branch": is_ancestor(root, base, comparison_ref),
                    "patches": cherry_counts(root, base, comparison_ref) if comparison_ref != base else {"unique": 0, "equivalent": 0},
                }

        branches.append(
            {
                "name": name,
                "local": bool(local),
                "local_tip": local["tip"] if local else None,
                "local_subject": local["subject"] if local else None,
                "upstream": local["upstream"] if local else None,
                "upstream_track": local["upstream_track"] if local else None,
                "upstream_relation": upstream_relation,
                "remote_refs": remote_relations,
                "base_relation": base_relation,
                "checkout": {
                    "kind": worktree["kind"],
                    "path": worktree["path"],
                    "status": worktree.get("status"),
                }
                if worktree
                else None,
            }
        )

    return {
        "snapshot_utc": snapshot,
        "invoked_from": repo,
        "repository_root": root,
        "git_common_dir": common_dir,
        "primary_worktree": worktrees[0]["path"] if worktrees else root,
        "base_ref": base,
        "remotes": remote_info,
        "stashes": collect_stashes(root),
        "branches": branches,
        "worktrees": worktrees,
    }


def short_hash(value: str | None) -> str:
    return value[:8] if value else "-"


def yes_no(value: bool) -> str:
    return "yes" if value else "no"


def remote_cell(branch: dict[str, Any]) -> str:
    refs = branch["remote_refs"]
    if not refs:
        return "-"
    values = []
    for item in refs:
        relation = ""
        if "local_ahead" in item and item["local_ahead"] is not None:
            relation = f" (+{item['local_ahead']}/-{item['local_behind']})"
        values.append(f"{item['ref']}@{short_hash(item['tip'])}{relation}")
    return "<br>".join(values)


def upstream_cell(branch: dict[str, Any]) -> str:
    upstream = branch["upstream"]
    relation = branch["upstream_relation"]
    if not upstream:
        return "-"
    if not relation:
        return upstream
    return f"{upstream} (+{relation['ahead']}/-{relation['behind']})"


def base_cell(branch: dict[str, Any]) -> str:
    relation = branch["base_relation"]
    if not relation:
        return "-"
    patches = relation.get("patches") or {}
    return (
        f"base-only {relation['base_only']}; branch-only {relation['branch_only']}; "
        f"patch-unique {patches.get('unique', '?')}; patch-equivalent {patches.get('equivalent', '?')}"
    )


def checkout_cell(branch: dict[str, Any]) -> str:
    checkout = branch["checkout"]
    if not checkout:
        return "not checked out"
    return f"{checkout['kind']}: {checkout['path']}"


def dirty_cell(branch: dict[str, Any]) -> str:
    checkout = branch["checkout"]
    if not checkout or not checkout.get("status"):
        return "-"
    status = checkout["status"]
    return (
        f"S{status['staged']} U{status['unstaged']} "
        f"?{status['untracked']} C{status['conflicts']}"
    )


def markdown(data: dict[str, Any]) -> str:
    lines = [
        "# Git repository audit",
        "",
        f"- Snapshot UTC: {data['snapshot_utc']}",
        f"- Invoked from: {data['invoked_from']}",
        f"- Primary worktree: {data['primary_worktree']}",
        f"- Git common dir: {data['git_common_dir']}",
        f"- Comparison base: {data['base_ref'] or '-'}",
        f"- Remotes: {', '.join(item['name'] for item in data['remotes']) or '-'}",
        f"- Stashes: {len(data['stashes'])}",
        "",
        "## Branch matrix",
        "",
        "| Branch | Local | Local tip | Remote refs | Upstream | Vs base | Checkout | Dirty |",
        "|---|---:|---|---|---|---|---|---|",
    ]
    for branch in data["branches"]:
        name = branch["name"].replace("|", "\\|")
        lines.append(
            "| "
            + " | ".join(
                [
                    name,
                    yes_no(branch["local"]),
                    short_hash(branch["local_tip"]),
                    remote_cell(branch),
                    upstream_cell(branch),
                    base_cell(branch),
                    checkout_cell(branch),
                    dirty_cell(branch),
                ]
            )
            + " |"
        )

    detached = [item for item in data["worktrees"] if item["detached"] or item["prunable"]]
    lines.extend(["", "## Detached or prunable worktrees", ""])
    if not detached:
        lines.append("None.")
    else:
        lines.extend(
            [
                "| Kind | Path | HEAD | Exists | Prunable | Dirty |",
                "|---|---|---|---:|---|---|",
            ]
        )
        for item in detached:
            status = item.get("status") or {}
            dirty = (
                f"S{status.get('staged', '?')} U{status.get('unstaged', '?')} "
                f"?{status.get('untracked', '?')} C{status.get('conflicts', '?')}"
            )
            lines.append(
                f"| {item['kind']} | {item['path']} | {short_hash(item['head'])} | "
                f"{yes_no(item['exists'])} | {item['prunable'] or '-'} | {dirty} |"
            )
    lines.append("")
    lines.append("This audit did not fetch, stage, commit, merge, delete, or push anything.")
    return "\n".join(lines)


def parse_args(argv: Iterable[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="Path inside the target Git worktree")
    parser.add_argument("--base", help="Base ref for branch comparison; auto-detects main/master by default")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    return parser.parse_args(list(argv))


def main(argv: Iterable[str] = sys.argv[1:]) -> int:
    args = parse_args(argv)
    try:
        data = collect(args.repo, args.base)
    except (GitError, OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print(markdown(data))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
