from pathlib import PurePosixPath

import pytest

from bigquery_to_git.errors import SyncError
from bigquery_to_git.sync import apply_plan, build_plan, check_delete_limit

pytestmark = pytest.mark.unit


def write(root, path, content=b"old"):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_bytes(content)


def live(**files):
    return {
        PurePosixPath(f"views/d/{name}.sql"): body.encode()
        for name, body in files.items()
    }


def test_only_differences_are_planned_and_applied(tmp_path):
    for name in ("same", "changed"):
        write(tmp_path, f"views/d/{name}.sql")
    write(tmp_path, "views/gone/stale.sql")
    write(tmp_path, "views/d/notes.md")
    write(tmp_path, "scheduled_queries/d/other.sql")

    plan = build_plan(tmp_path, "views", live(same="old", changed="new", fresh="x"))
    assert list(plan.added) == [PurePosixPath("views/d/fresh.sql")]
    assert list(plan.updated) == [PurePosixPath("views/d/changed.sql")]
    assert plan.deleted == [PurePosixPath("views/gone/stale.sql")]

    apply_plan(tmp_path, plan)
    assert (tmp_path / "views/d/changed.sql").read_bytes() == b"new"
    assert (tmp_path / "views/d/fresh.sql").read_bytes() == b"x"
    assert not (tmp_path / "views/gone").exists()
    assert (tmp_path / "views/d/notes.md").exists()
    assert (tmp_path / "scheduled_queries/d/other.sql").exists()


def test_second_run_changes_nothing(tmp_path):
    files = live(a="line\r\nline\n", b="বাংলা")
    apply_plan(tmp_path, build_plan(tmp_path, "views", files))
    assert not build_plan(tmp_path, "views", files).has_changes


def test_case_only_rename_keeps_the_new_file(tmp_path):
    write(tmp_path, "views/d/Report.sql")
    apply_plan(tmp_path, build_plan(tmp_path, "views", live(report="new")))
    assert [path.name for path in (tmp_path / "views/d").iterdir()] == ["report.sql"]
    assert (tmp_path / "views/d/report.sql").read_bytes() == b"new"


def test_delete_limit(tmp_path):
    for name in "abcd":
        write(tmp_path, f"views/d/{name}.sql")
    plan = build_plan(tmp_path, "views", live(a="old", b="old", c="old"))
    check_delete_limit(plan, 25)
    with pytest.raises(SyncError, match="1 of 4"):
        check_delete_limit(plan, 24)
