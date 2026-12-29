import json
import subprocess

import pytest

from bigquery_to_git import bigquery
from bigquery_to_git.errors import SyncError

pytestmark = pytest.mark.unit


@pytest.fixture
def fake_bq(monkeypatch):
    """Replay the given stdout values and record each bq command."""
    commands = []

    def install(*outputs, returncode=0):
        remaining = iter(outputs)

        def run(command, **_):
            commands.append(command)
            return subprocess.CompletedProcess(command, returncode, next(remaining), "")

        monkeypatch.setattr(subprocess, "run", run)
        return commands

    return install


def datasets(*locations):
    return json.dumps({"results": [{"location": location} for location in locations]})


def config(name, **overrides):
    return {
        "name": f"projects/1/locations/us/transferConfigs/{name}",
        "displayName": name,
        "destinationDatasetId": "reports",
        "params": {"query": "SELECT 1"},
        **overrides,
    }


def test_regions_are_unique_and_lowercase(fake_bq):
    locations = ["US", "asia-southeast1", "US"]
    commands = fake_bq(datasets(*locations))
    assert bigquery.fetch_regions("proj") == ["asia-southeast1", "us"]
    assert "--print_unreachable" in commands[0]


def test_region_that_is_down_is_an_error(fake_bq):
    listing = {"results": [{"location": "US"}], "unreachable": ["asia-southeast1"]}
    fake_bq(json.dumps(listing))
    with pytest.raises(SyncError, match="asia-southeast1"):
        bigquery.fetch_regions("proj")


def test_project_without_datasets_has_no_regions(fake_bq):
    fake_bq("{}")
    assert bigquery.fetch_regions("proj") == []


def test_views_are_queried_in_their_own_region(fake_bq):
    row = {"table_schema": "d", "table_name": "v", "view_definition": "SELECT 1"}
    commands = fake_bq(json.dumps([row]))
    views = bigquery.fetch_views("proj", "asia-southeast1")
    assert views == [bigquery.View("proj", "d", "v", "SELECT 1")]
    assert "--location=asia-southeast1" in commands[0]
    assert "region-asia-southeast1" in commands[0][-1]


def test_hidden_view_sql_is_an_error(fake_bq):
    row = {"table_schema": "d", "table_name": "v", "view_definition": None}
    fake_bq(json.dumps([row]))
    with pytest.raises(SyncError, match="d.v"):
        bigquery.fetch_views("proj", "us")


def test_scheduled_queries_follow_every_page(fake_bq):
    token = json.dumps([{"nextPageToken": "abc"}])
    commands = fake_bq(
        f"{token}\n{json.dumps([config('one')])}\n", json.dumps([config("two")])
    )
    queries = bigquery.fetch_scheduled_queries("proj", "eu")
    assert all("--transfer_location=eu" in command for command in commands)
    assert [query.config_id for query in queries] == ["one", "two"]
    assert "--page_token=abc" in commands[1]


def test_corrupted_page_is_an_error(fake_bq):
    fake_bq(json.dumps([config("one"), "a", "b"]))
    with pytest.raises(SyncError, match="corrupted"):
        bigquery.fetch_scheduled_queries("proj", "us")


def test_repeated_page_token_is_an_error(fake_bq):
    page = json.dumps([{"nextPageToken": "abc"}, config("one")])
    fake_bq(page, page)
    with pytest.raises(SyncError, match="repeated"):
        bigquery.fetch_scheduled_queries("proj", "us")


def test_other_transfers_are_skipped_and_empty_dataset_is_named(fake_bq):
    transfer = config("ads", params={"customer_id": "1"})
    fake_bq(json.dumps([transfer, config("dml", destinationDatasetId="")]))
    (query,) = bigquery.fetch_scheduled_queries("proj", "us")
    assert (query.config_id, query.dataset) == ("dml", "no_dataset")


def test_lists_that_may_be_cut_off_are_errors(fake_bq, monkeypatch):
    monkeypatch.setattr(bigquery, "MAX_ROWS", 1)
    row = {"table_schema": "d", "table_name": "v", "view_definition": "SELECT 1"}
    commands = fake_bq(datasets("US"), json.dumps([row]))
    with pytest.raises(SyncError, match="cut off"):
        bigquery.fetch_regions("proj")
    with pytest.raises(SyncError, match="cut off"):
        bigquery.fetch_views("proj", "us")
    assert "--max_results=1" in commands[0]
    assert "--max_rows=1" in commands[1]


def test_bq_failure_shows_the_reason(fake_bq):
    fake_bq("Access Denied", returncode=1)
    with pytest.raises(SyncError, match="Access Denied"):
        bigquery.fetch_regions("proj")


def test_unexpected_output_is_an_error(fake_bq):
    fake_bq("Welcome to BigQuery!")
    with pytest.raises(SyncError):
        bigquery.fetch_regions("proj")


def test_missing_bq_is_explained(monkeypatch):
    def run(*_, **__):
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(SyncError, match="Google Cloud SDK"):
        bigquery.fetch_regions("proj")
