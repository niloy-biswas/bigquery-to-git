from pathlib import PurePosixPath

import pytest

from bigquery_to_git.bigquery import ScheduledQuery, View
from bigquery_to_git.errors import SyncError
from bigquery_to_git.render import (
    SqlFile,
    assign_paths,
    render_scheduled_query,
    render_view,
)

pytestmark = pytest.mark.unit


def scheduled_query(**overrides):
    values = {
        "config_id": "id-1",
        "display_name": "Daily report (v2)",
        "schedule": "every day 03:00",
        "dataset": "reports",
        "table": "daily",
        "write_mode": "WRITE_TRUNCATE",
        "disabled": False,
        "query": "SELECT 1",
    }
    return ScheduledQuery(**{**values, **overrides})


def test_view_file():
    file = render_view(View("proj", "sales", "orders", "SELECT 1"))
    assert (file.folder, file.name) == ("views/sales", "orders")
    assert file.content == ("CREATE OR REPLACE VIEW `proj.sales.orders` AS\nSELECT 1\n")


def test_scheduled_query_file():
    file = render_scheduled_query(scheduled_query())
    assert (file.folder, file.name) == (
        "scheduled_queries/reports",
        "Daily_report__v2_",
    )
    assert file.content == (
        "-- display name:    Daily report (v2)\n"
        "-- schedule:        every day 03:00\n"
        "-- timezone:        UTC\n"
        "-- destination:     reports.daily\n"
        "-- write mode:      WRITE_TRUNCATE\n"
        "-- schedule status: enabled\n"
        "\n"
        "SELECT 1\n"
    )


def test_line_break_in_name_stays_inside_the_comment():
    content = render_scheduled_query(
        scheduled_query(display_name="a\nDROP TABLE x")
    ).content
    assert content.startswith("-- display name:    a DROP TABLE x\n")


def test_unique_names_get_no_id():
    files = [SqlFile("views/d", "a", "1", "A"), SqlFile("views/d", "b", "2", "B")]
    assert assign_paths(files) == {
        PurePosixPath("views/d/a.sql"): b"A",
        PurePosixPath("views/d/b.sql"): b"B",
    }


@pytest.mark.parametrize("second", ["Report", "report"])
def test_colliding_names_keep_both_files(second):
    files = [SqlFile("q/d", "Report", "1", "A"), SqlFile("q/d", second, "2", "B")]
    assert assign_paths(files) == {
        PurePosixPath("q/d/Report__1.sql"): b"A",
        PurePosixPath(f"q/d/{second}__2.sql"): b"B",
    }


def test_long_name_is_cut_and_gets_an_id():
    (path,) = assign_paths([SqlFile("views/d", "প" * 300, "abc", "A")])
    assert path.name.endswith("প__abc.sql")
    assert len(path.name.encode()) < 255


def test_paths_that_still_collide_are_an_error():
    files = [
        SqlFile("q/d", "a", "1", ""),
        SqlFile("q/d", "a", "2", ""),
        SqlFile("q/d", "a__1", "3", ""),
    ]
    with pytest.raises(SyncError, match="same file path"):
        assign_paths(files)
