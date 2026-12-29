"""Read views and scheduled queries from BigQuery through the bq CLI.

Every function returns the complete list or raises. The sync deletes files that
are missing from these lists, so a partial list must never look like a full one.
"""

from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass

from bigquery_to_git.errors import SyncError

MAX_ROWS = 100_000
TRANSFER_PAGE_SIZE = 500
TIMEOUT_SECONDS = 300


@dataclass(frozen=True)
class View:
    project: str
    dataset: str
    name: str
    query: str


@dataclass(frozen=True)
class ScheduledQuery:
    config_id: str
    display_name: str
    schedule: str
    dataset: str
    table: str
    write_mode: str
    disabled: bool
    query: str


def fetch_regions(project: str) -> list[str]:
    """Return every location that holds at least one dataset."""
    # Without --print_unreachable, bq silently leaves out regions that are down.
    (listing,) = _run_bq(
        project,
        ["ls", "--datasets", "--print_unreachable", f"--max_results={MAX_ROWS}"],
    )
    if listing.get("unreachable"):
        regions = ", ".join(listing["unreachable"])
        raise SyncError(f"BigQuery cannot reach these regions now: {regions}")
    datasets = listing.get("results", [])
    _require_complete(datasets, "datasets")
    return sorted({dataset["location"].lower() for dataset in datasets})


def fetch_views(project: str, region: str) -> list[View]:
    query = (
        "SELECT table_schema, table_name, view_definition "
        f"FROM `{project}.region-{region}.INFORMATION_SCHEMA.VIEWS`"
    )
    rows = _run_bq_list(
        project,
        ["query", "--use_legacy_sql=false", f"--max_rows={MAX_ROWS}", query],
        location=region,
    )
    _require_complete(rows, f"views in {region}")
    return [_parse_view(project, row) for row in rows]


def fetch_scheduled_queries(project: str, region: str) -> list[ScheduledQuery]:
    configs = _list_transfer_configs(project, region)
    return [
        _parse_scheduled_query(config)
        for config in configs
        if config.get("params", {}).get("query")
    ]


def _parse_view(project: str, row: dict) -> View:
    dataset, name = row["table_schema"], row["table_name"]
    if row["view_definition"] is None:
        raise SyncError(f"No access to the SQL of view {dataset}.{name}")
    return View(project, dataset, name, row["view_definition"])


def _parse_scheduled_query(config: dict) -> ScheduledQuery:
    params = config["params"]
    return ScheduledQuery(
        config_id=config["name"].rsplit("/", 1)[-1],
        display_name=config.get("displayName", "unnamed"),
        schedule=config.get("schedule", "no schedule"),
        # DML and DDL queries have an empty destination dataset, not a missing one.
        dataset=config.get("destinationDatasetId") or "no_dataset",
        table=params.get("destination_table_name_template", ""),
        write_mode=params.get("write_disposition", ""),
        disabled=bool(config.get("disabled")),
        query=params["query"],
    )


def _list_transfer_configs(project: str, region: str) -> list[dict]:
    """Page manually, because bq corrupts results when it follows pages itself.

    bq prints the next page token as an extra {"nextPageToken": ...} entry.
    """
    configs: list[dict] = []
    token = ""
    while True:
        args = [
            "ls",
            "--transfer_config",
            f"--transfer_location={region}",
            f"--max_results={TRANSFER_PAGE_SIZE}",
        ]
        if token:
            args.append(f"--page_token={token}")

        page = _run_bq_list(project, args)
        if not all(isinstance(entry, dict) for entry in page):
            raise SyncError(f"bq returned a corrupted scheduled query list ({region})")

        configs += [entry for entry in page if "nextPageToken" not in entry]
        next_tokens = [e["nextPageToken"] for e in page if "nextPageToken" in e]
        if not next_tokens:
            return configs
        if next_tokens[0] == token:
            raise SyncError(f"bq repeated a scheduled query page ({region})")
        token = next_tokens[0]


def _require_complete(rows: list, label: str) -> None:
    if len(rows) >= MAX_ROWS:
        raise SyncError(f"Too many {label}: the list may be cut off at {MAX_ROWS}")


def _run_bq_list(project: str, args: list[str], location: str = "") -> list:
    """Run bq and join the lists it prints."""
    return [entry for rows in _run_bq(project, args, location) for entry in rows]


def _run_bq(project: str, args: list[str], location: str = "") -> list:
    """Run bq and return every JSON value it prints."""
    command = ["bq", "--headless", "--quiet", "--format=json"]
    command.append(f"--project_id={project}")
    if location:
        command.append(f"--location={location}")
    label = f"bq {args[0]}"

    try:
        result = subprocess.run(
            command + args,
            capture_output=True,
            encoding="utf-8",
            timeout=TIMEOUT_SECONDS,
            check=False,
        )
    except FileNotFoundError as error:
        raise SyncError("bq not found. Install the Google Cloud SDK.") from error
    except subprocess.TimeoutExpired as error:
        raise SyncError(f"{label} timed out after {TIMEOUT_SECONDS}s") from error

    if result.returncode != 0:
        # bq reports most errors on stdout.
        details = "\n".join(
            filter(None, [result.stderr.strip(), result.stdout.strip()])
        )
        raise SyncError(f"{label} failed:\n{details}")
    return _parse_json_values(result.stdout, label)


def _parse_json_values(text: str, label: str) -> list:
    """Parse bq output, which can hold several JSON values in a row."""
    decoder = json.JSONDecoder()
    values: list = []
    text = text.strip()
    while text:
        try:
            value, end = decoder.raw_decode(text)
        except json.JSONDecodeError as error:
            raise SyncError(f"{label} returned invalid JSON: {error}") from error
        values.append(value)
        text = text[end:].lstrip()
    return values
