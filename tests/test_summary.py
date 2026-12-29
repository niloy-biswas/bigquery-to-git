from pathlib import PurePosixPath

import pytest

from bigquery_to_git import summary
from bigquery_to_git.sync import Plan

pytestmark = pytest.mark.unit


def plan(added=(), deleted=()):
    paths = {PurePosixPath(f"views/d/{name}.sql"): b"" for name in added}
    return Plan("views", paths, {}, [PurePosixPath(name) for name in deleted], 1)


def test_only_changed_groups_are_listed():
    text = summary.format_summary([plan(added=["a"])], "Done.")
    assert "<summary>Added to views/: 1</summary>\n\n- `views/d/a.sql`\n" in text
    assert "Deleted from" not in text


def test_long_lists_are_cut(monkeypatch):
    monkeypatch.setattr(summary, "MAX_LISTED_FILES", 2)
    text = summary.format_summary([plan(deleted=["a", "b", "c"])], "Done.")
    assert "- `b`\n- and 1 more\n" in text
    assert "`c`" not in text
