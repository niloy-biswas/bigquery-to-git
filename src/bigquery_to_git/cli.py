"""Command line entry point."""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from bigquery_to_git import bigquery, render
from bigquery_to_git.errors import SyncError
from bigquery_to_git.summary import format_summary
from bigquery_to_git.sync import Plan, apply_plan, build_plan, check_delete_limit

DIRECTORIES = {
    "views": render.VIEWS_DIR,
    "scheduled-queries": render.SCHEDULED_QUERIES_DIR,
}
PROJECT_ID = re.compile(r"([a-z0-9.\-]+:)?[a-z][a-z0-9\-]+")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        run(args)
    except SyncError as error:
        sys.stdout.flush()  # keep the plan above the error in CI logs
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="bigquery-to-git",
        description="Mirror BigQuery views and scheduled queries into SQL files.",
    )
    parser.add_argument(
        "resource",
        nargs="?",
        choices=["all", *DIRECTORIES],
        default="all",
        help="what to sync (default: all)",
    )
    parser.add_argument(
        "--project", required=True, type=_project_id, help="GCP project ID"
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("."),
        help="folder that holds views/ and scheduled_queries/ (default: .)",
    )
    parser.add_argument(
        "--max-delete-percent",
        type=_percent,
        default=25,
        help="stop if more than this share of files would be deleted (default: 25)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="show the changes without writing them"
    )
    parser.add_argument(
        "--summary-file", type=Path, help="append a Markdown summary to this file"
    )
    return parser.parse_args(argv)


def run(args: argparse.Namespace) -> None:
    resources = list(DIRECTORIES) if args.resource == "all" else [args.resource]
    regions = bigquery.fetch_regions(args.project)
    print(f"Regions: {', '.join(regions) or 'none'}")

    # Fetch and check everything before the first write.
    plans = [
        build_plan(
            args.output_dir,
            DIRECTORIES[resource],
            render.assign_paths(_fetch_files(resource, args.project, regions)),
        )
        for resource in resources
    ]
    for plan in plans:
        _print_plan(plan)

    try:
        outcome = _apply(args, plans)
    except SyncError as error:
        _write_summary(args.summary_file, plans, f"**Stopped.** {error}")
        raise
    print(outcome)
    _write_summary(args.summary_file, plans, outcome)


def _apply(args: argparse.Namespace, plans: list[Plan]) -> str:
    """Write the plans to disk unless this is a dry run, and say what happened."""
    if args.dry_run:
        return "Dry run: no files changed."
    for plan in plans:
        check_delete_limit(plan, args.max_delete_percent)
    try:
        for plan in plans:
            apply_plan(args.output_dir, plan)
    except OSError as error:
        raise SyncError(f"Could not write every file, some changed: {error}") from error
    if any(plan.has_changes for plan in plans):
        return "Files updated to match BigQuery."
    return "Files already match BigQuery."


def _write_summary(path: Path | None, plans: list[Plan], outcome: str) -> None:
    if path:
        with path.open("a", encoding="utf-8") as file:
            file.write(format_summary(plans, outcome))


def _fetch_files(
    resource: str, project: str, regions: list[str]
) -> list[render.SqlFile]:
    if resource == "views":
        return [
            render.render_view(view)
            for region in regions
            for view in bigquery.fetch_views(project, region)
        ]
    return [
        render.render_scheduled_query(query)
        for region in regions
        for query in bigquery.fetch_scheduled_queries(project, region)
    ]


def _print_plan(plan: Plan) -> None:
    for sign, paths in (("+", plan.added), ("~", plan.updated), ("-", plan.deleted)):
        for path in paths:
            print(f"{sign} {path}")
    print(
        f"{plan.directory}: {len(plan.added)} added, {len(plan.updated)} updated, "
        f"{len(plan.deleted)} deleted ({plan.delete_percent:.0f}% of files)"
    )


def _project_id(value: str) -> str:
    if not PROJECT_ID.fullmatch(value):
        raise argparse.ArgumentTypeError(f"invalid project ID: {value!r}")
    return value


def _percent(value: str) -> float:
    number = float(value)
    if not 0 <= number <= 100:
        raise argparse.ArgumentTypeError("must be between 0 and 100")
    return number
