# Notes for coding agents

`bigquery-to-git` copies BigQuery views and scheduled queries into `.sql` files and commits what changed. It is a Python CLI and a composite GitHub Action. It goes one way: BigQuery is the source, and nothing is ever deployed from Git. User docs are in [README.md](README.md).

## How a run works

`action.yml` runs the CLI, then `commit.sh`.

| File | Job |
| --- | --- |
| `src/bigquery_to_git/cli.py` | Arguments and the order of steps: fetch, plan, check, write, summarize |
| `src/bigquery_to_git/bigquery.py` | All reads, through the `bq` CLI |
| `src/bigquery_to_git/render.py` | File content and unique file paths |
| `src/bigquery_to_git/sync.py` | Compare with disk, delete limit, write and delete files |
| `src/bigquery_to_git/summary.py` | Markdown for the Actions run page |
| `commit.sh` | One commit and push for both SQL folders |
| `setup-gcp.sh` | Service account, roles and Workload Identity Federation |

## Rules that protect user data

The sync deletes files that are missing from BigQuery's answer, so an incomplete answer must never look complete.

- Every fetch returns the full list or raises `SyncError`. Never skip an item with a warning.
- Fetch and check everything before the first write. The delete limit is checked for all folders first.
- Each resource only touches its own folder.
- The service account gets `bigquery.metadataViewer` and `bigquery.user`. Never add a role that can read table data.
- Pass action inputs through `env`, never straight into a shell script.

## Traps

- `bq ls --datasets` leaves out regions that are down and still exits 0. Keep `--print_unreachable`.
- `bq ls --transfer_config` corrupts the list when it follows pages itself. Keep the manual paging.
- Environment variables set in `action.yml` also reach `bq`. `PYTHONSAFEPATH` broke it once.
- The Owner role can't read region-wide `INFORMATION_SCHEMA.VIEWS`. Local users need `bigquery.metadataViewer`.
- Google keeps a deleted identity pool for 30 days, and its name can't be reused in that time.
- `setup-gcp.sh` and `commit.sh` must work on bash 3.2, which macOS ships.

## Checks

The code has no runtime dependencies and supports Python 3.10 and newer. The tests need no Google Cloud access.

```bash
uv run --no-project --with pytest pytest -q
uv run --no-project --python 3.10 --with pytest pytest -q
uv run --no-project --with ruff ruff check src tests
uv run --no-project --with black --with isort sh -c 'isort src tests && black src tests'
uvx --from shellcheck-py shellcheck setup-gcp.sh commit.sh
```

Before a release, also run the action with `dry-run` in a real repository. The tests use a fake `bq` and have missed a real failure before.

## Release

1. Update `version` in `pyproject.toml` and push to `main`.
2. Publish a GitHub release with a new `vX.Y.Z` tag.
3. Move the `v1` tag to the same commit. The README tells users to use `@v1`, so breaking changes need `v2`.
