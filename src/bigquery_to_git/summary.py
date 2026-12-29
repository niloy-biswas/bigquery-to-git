"""Describe a sync as Markdown for the GitHub Actions run page."""

from __future__ import annotations

from collections.abc import Collection, Sequence
from pathlib import PurePosixPath

from bigquery_to_git.sync import Plan

# GitHub drops a step summary larger than 1 MiB.
MAX_LISTED_FILES = 500


def format_summary(plans: Sequence[Plan], outcome: str) -> str:
    lines = [
        "## BigQuery sync",
        "",
        outcome,
        "",
        "| Folder | Added | Updated | Deleted |",
        "| --- | ---: | ---: | ---: |",
    ]
    lines += [
        f"| `{plan.directory}/` | {len(plan.added)} | {len(plan.updated)} "
        f"| {len(plan.deleted)} |"
        for plan in plans
    ]
    for plan in plans:
        lines += _file_list(f"Added to {plan.directory}/", plan.added)
        lines += _file_list(f"Updated in {plan.directory}/", plan.updated)
        lines += _file_list(f"Deleted from {plan.directory}/", plan.deleted)
    return "\n".join(lines) + "\n"


def _file_list(title: str, paths: Collection[PurePosixPath]) -> list[str]:
    if not paths:
        return []
    listed = [f"- `{path}`" for path in list(paths)[:MAX_LISTED_FILES]]
    if len(paths) > MAX_LISTED_FILES:
        listed.append(f"- and {len(paths) - MAX_LISTED_FILES} more")
    return [
        "",
        f"<details><summary>{title}: {len(paths)}</summary>",
        "",
        *listed,
        "",
        "</details>",
    ]
