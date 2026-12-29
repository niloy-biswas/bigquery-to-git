"""Compare live SQL with the files on disk and apply the difference."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from bigquery_to_git.errors import SyncError


@dataclass(frozen=True)
class Plan:
    directory: str
    added: dict[PurePosixPath, bytes]
    updated: dict[PurePosixPath, bytes]
    deleted: list[PurePosixPath]
    existing_count: int

    @property
    def has_changes(self) -> bool:
        return bool(self.added or self.updated or self.deleted)

    @property
    def delete_percent(self) -> float:
        if not self.existing_count:
            return 0.0
        return 100 * len(self.deleted) / self.existing_count


def build_plan(root: Path, directory: str, live: Mapping[PurePosixPath, bytes]) -> Plan:
    """Compare `live` with every .sql file under `root/directory`."""
    existing = {
        PurePosixPath(path.relative_to(root).as_posix())
        for path in (root / directory).rglob("*.sql")
    }
    return Plan(
        directory=directory,
        added={path: live[path] for path in sorted(live.keys() - existing)},
        updated={
            path: live[path]
            for path in sorted(live.keys() & existing)
            if (root / path).read_bytes() != live[path]
        },
        deleted=sorted(existing - live.keys()),
        existing_count=len(existing),
    )


def check_delete_limit(plan: Plan, max_delete_percent: float) -> None:
    if plan.delete_percent > max_delete_percent:
        raise SyncError(
            f"Refusing to delete {len(plan.deleted)} of {plan.existing_count} files "
            f"in {plan.directory}/ ({plan.delete_percent:.0f}%, limit "
            f"{max_delete_percent:g}%). Check access to BigQuery. If the deletions "
            "are right, run again with a higher max-delete-percent (an input of the "
            "GitHub Action, or --max-delete-percent on the command line)."
        )


def apply_plan(root: Path, plan: Plan) -> None:
    # Delete first: on a case-insensitive disk, a view renamed from `A` to `a`
    # would otherwise lose its new file.
    for path in plan.deleted:
        (root / path).unlink()
        _remove_empty_parents(root / path, stop=root / plan.directory)
    for path, content in {**plan.added, **plan.updated}.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(content)


def _remove_empty_parents(path: Path, stop: Path) -> None:
    for parent in path.parents:
        if parent == stop or any(parent.iterdir()):
            return
        parent.rmdir()
