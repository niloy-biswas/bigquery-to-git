"""Turn BigQuery objects into SQL files with stable, unique paths."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import PurePosixPath

from bigquery_to_git.bigquery import ScheduledQuery, View
from bigquery_to_git.errors import SyncError

VIEWS_DIR = "views"
SCHEDULED_QUERIES_DIR = "scheduled_queries"

# Most file systems allow 255 bytes. This leaves room for an ID and ".sql".
MAX_NAME_BYTES = 200


@dataclass(frozen=True)
class SqlFile:
    folder: str
    name: str
    unique_id: str
    content: str


def render_view(view: View) -> SqlFile:
    full_name = f"{view.project}.{view.dataset}.{view.name}"
    return SqlFile(
        folder=f"{VIEWS_DIR}/{_safe_name(view.dataset)}",
        name=_safe_name(view.name),
        unique_id=hashlib.sha256(full_name.encode()).hexdigest()[:8],
        content=f"CREATE OR REPLACE VIEW `{full_name}` AS\n{view.query}\n",
    )


def render_scheduled_query(query: ScheduledQuery) -> SqlFile:
    # A line break in the name would end the SQL comment early.
    display_name = " ".join(query.display_name.split())
    header = (
        f"-- display name:    {display_name}\n"
        f"-- schedule:        {query.schedule}\n"
        "-- timezone:        UTC\n"
        f"-- destination:     {query.dataset}.{query.table}\n"
        f"-- write mode:      {query.write_mode}\n"
        f"-- schedule status: {'disabled' if query.disabled else 'enabled'}\n"
    )
    return SqlFile(
        folder=f"{SCHEDULED_QUERIES_DIR}/{_safe_name(query.dataset)}",
        name=_safe_name(query.display_name),
        unique_id=query.config_id,
        content=f"{header}\n{query.query}\n",
    )


def assign_paths(files: Iterable[SqlFile]) -> dict[PurePosixPath, bytes]:
    """Map each path to its content.

    Names get an ID only if they collide or are too long for a file name.

    Paths are compared without case, because macOS and Windows treat
    `Report.sql` and `report.sql` as the same file.
    """
    files = list(files)
    counts = Counter(_path_key(file) for file in files)
    paths = {
        _path(file, needs_id=counts[_path_key(file)] > 1): file.content.encode()
        for file in files
    }
    if len(paths) != len(files):
        raise SyncError("Two BigQuery objects still have the same file path")
    return paths


def _path(file: SqlFile, needs_id: bool) -> PurePosixPath:
    name = file.name.encode()[:MAX_NAME_BYTES].decode(errors="ignore")
    if needs_id or name != file.name:
        name = f"{name}__{file.unique_id}"
    return PurePosixPath(file.folder, f"{name}.sql")


def _path_key(file: SqlFile) -> str:
    return f"{file.folder}/{file.name}".casefold()


def _safe_name(value: str) -> str:
    return re.sub(r"[^\w\-.]", "_", value.strip())
