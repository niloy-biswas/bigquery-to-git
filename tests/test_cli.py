import pytest

from bigquery_to_git import bigquery
from bigquery_to_git.cli import main
from bigquery_to_git.errors import SyncError

pytestmark = pytest.mark.unit


@pytest.fixture
def project(monkeypatch, tmp_path):
    """A live project with one view and one query, and one stale file for each."""

    def fetch_views(name, region):
        return [bigquery.View(name, "d", region, "SELECT 1")]

    def fetch_scheduled_queries(_, region):
        return [
            bigquery.ScheduledQuery("1", region, "", "d", "", "", False, "SELECT 1")
        ]

    monkeypatch.setattr(bigquery, "fetch_regions", lambda _: ["us"])
    monkeypatch.setattr(bigquery, "fetch_views", fetch_views)
    monkeypatch.setattr(bigquery, "fetch_scheduled_queries", fetch_scheduled_queries)
    for directory in ("views", "scheduled_queries"):
        (tmp_path / directory / "d").mkdir(parents=True)
        (tmp_path / directory / "d/stale.sql").write_text("old")
    return tmp_path


def sync(root, *args):
    return main(["--project", "my-project", "--output-dir", str(root), *args])


def sql_files(root):
    return sorted(path.relative_to(root).as_posix() for path in root.rglob("*.sql"))


BEFORE = ["scheduled_queries/d/stale.sql", "views/d/stale.sql"]


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        ("all", ["scheduled_queries/d/us.sql", "views/d/us.sql"]),
        ("views", ["scheduled_queries/d/stale.sql", "views/d/us.sql"]),
        ("scheduled-queries", ["scheduled_queries/d/us.sql", "views/d/stale.sql"]),
    ],
)
def test_each_resource_only_touches_its_own_folder(project, resource, expected):
    assert sync(project, resource, "--max-delete-percent", "100") == 0
    assert sql_files(project) == expected


def test_every_region_is_synced(project, monkeypatch):
    monkeypatch.setattr(bigquery, "fetch_regions", lambda _: ["eu", "us"])
    assert sync(project, "views", "--max-delete-percent", "100") == 0
    assert "views/d/eu.sql" in sql_files(project)
    assert "views/d/us.sql" in sql_files(project)


def test_dry_run_writes_nothing(project, capsys):
    assert sync(project, "--dry-run") == 0
    assert sql_files(project) == BEFORE
    assert "- views/d/stale.sql" in capsys.readouterr().out


def test_delete_limit_stops_before_any_write(project, capsys):
    assert sync(project) == 1
    assert sql_files(project) == BEFORE
    assert "Refusing to delete" in capsys.readouterr().err


def test_limit_in_one_folder_protects_the_other(project):
    (project / "views/d/stale.sql").unlink()
    assert sync(project) == 1
    assert sql_files(project) == ["scheduled_queries/d/stale.sql"]


def test_write_error_is_reported(project, monkeypatch, capsys):
    def fail(*_):
        raise OSError("disk full")

    monkeypatch.setattr("bigquery_to_git.cli.apply_plan", fail)
    assert sync(project, "--max-delete-percent", "100") == 1
    assert "disk full" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("args", "code", "outcome"),
    [
        (["--dry-run"], 0, "Dry run: no files changed."),
        (["--max-delete-percent", "100"], 0, "Files updated to match BigQuery."),
        ([], 1, "**Stopped.** Refusing to delete 1 of 1 files"),
    ],
)
def test_summary_file_reports_the_outcome(project, args, code, outcome):
    summary = project / "summary.md"
    summary.write_text("earlier step\n")
    assert sync(project, "views", "--summary-file", str(summary), *args) == code
    text = summary.read_text()
    assert text.startswith("earlier step\n")
    assert outcome in text
    assert "| `views/` | 1 | 0 | 1 |" in text


def test_failed_fetch_stops_before_any_write(project, monkeypatch):
    def fail(*_):
        raise SyncError("denied")

    monkeypatch.setattr(bigquery, "fetch_scheduled_queries", fail)
    assert sync(project, "--max-delete-percent", "100") == 1
    assert sql_files(project) == BEFORE


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--project", "bad`id"],
        ["--project", "my-project", "--max-delete-percent", "101"],
        ["--project", "my-project", "tables"],
    ],
)
def test_bad_arguments_are_rejected(args):
    with pytest.raises(SystemExit):
        main(args)
