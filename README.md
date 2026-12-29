# bigquery-to-git

Keep a Git history of every BigQuery view and scheduled query, even when people edit them in the BigQuery console.

![A sync commit that shows a changed view and a changed schedule](docs/diff.png)

It runs as a GitHub Action, reads metadata only, and needs no service account key.

## Set it up

Use a private repository. Your SQL will be committed to it.

**1. Connect GitHub to BigQuery.** You need the [Google Cloud SDK](https://cloud.google.com/sdk/docs/install), signed in as someone who can manage IAM in the project, and the [GitHub CLI](https://cli.github.com), signed in as someone who can change the repository's settings. The script also sets the two repository variables that the workflow reads.

```bash
curl -fsSLO https://raw.githubusercontent.com/niloy-biswas/bigquery-to-git/v1/setup-gcp.sh
bash setup-gcp.sh --project YOUR_PROJECT --repo OWNER/REPO --dry-run
```

The dry run prints every change. Run it again without `--dry-run` to apply them.

**2. Add `.github/workflows/bigquery-sync.yml`** and replace both `YOUR_PROJECT` values:

```yaml
name: BigQuery sync

on:
  schedule:
    - cron: "0 2 * * *" # every day at 02:00 UTC
  workflow_dispatch:
    inputs:
      dry-run:
        description: Show the changes without committing
        type: boolean
        default: false
      max-delete-percent:
        description: Stop if more than this share of files would be deleted
        default: "25"

permissions:
  contents: write # push the sync commit
  id-token: write # sign in to Google Cloud

concurrency: bigquery-sync

jobs:
  sync:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
      - uses: actions/setup-python@v6
        with:
          python-version: "3.13"
      - uses: google-github-actions/auth@v3
        with:
          workload_identity_provider: ${{ vars.GCP_WIF_PROVIDER }}
          service_account: ${{ vars.GCP_SERVICE_ACCOUNT }}
      - uses: google-github-actions/setup-gcloud@v3
        with:
          project_id: YOUR_PROJECT
      - uses: niloy-biswas/bigquery-to-git@v1
        with:
          project: YOUR_PROJECT
          dry-run: ${{ inputs.dry-run || 'false' }}
          max-delete-percent: ${{ inputs.max-delete-percent || '25' }}
```

**3. Start it from the Actions tab.** The first run imports everything. New Google Cloud permissions can take a few minutes, so if sign-in fails, wait and run it again.

The workflow pushes straight to the branch it runs on. If branch protection blocks that push, allow GitHub Actions to bypass the rule. To control updates of the action yourself, replace `@v1` with a full commit SHA.

## What you get

```text
views/<dataset>/<view>.sql
scheduled_queries/<dataset>/<display_name>.sql
```

Scheduled query files start with a comment that records the schedule, destination table, write mode, and whether the schedule is enabled.

Each run reads all live SQL and commits only the files that differ, in one commit. If nothing changed, there is no commit. The run page in GitHub Actions lists the added, updated and deleted files.

When a view or scheduled query is deleted in BigQuery, its file is deleted too. The old version stays in Git history.

## Before you rely on it

- BigQuery is the source. The sync overwrites or deletes any `.sql` file you edit or add by hand under `views/` or `scheduled_queries/`.
- It does not deploy SQL from Git to BigQuery.
- It writes nothing if a read from BigQuery fails, or if more than 25% of the files in a folder would be deleted. If those deletions are right, start the workflow by hand with a higher `max-delete-percent`.
- It covers views and scheduled queries. Table schemas, routines and materialized views are not included.
- It checks every region that has a dataset. A scheduled query in a region without datasets is not found.
- Commit dates are sync dates, and commits don't say who edited the SQL in BigQuery.

## Options

| Action input | Default | Description |
| --- | --- | --- |
| `project` | required | GCP project ID |
| `resource` | `all` | `all`, `views` or `scheduled-queries` |
| `output-dir` | `.` | Folder that holds `views/` and `scheduled_queries/` |
| `max-delete-percent` | `25` | Stop if more than this share of files would be deleted |
| `dry-run` | `false` | Show the changes without writing or committing |

## Google Cloud access

`setup-gcp.sh` creates a service account that only your repository can use, through Workload Identity Federation. It gets `roles/bigquery.metadataViewer` and `roles/bigquery.user`, which can't read table data. The second role also lets it run queries and create datasets. Anyone who can push a workflow to the repository can sign in as this account, so keep write access limited.

## Run it locally

You need Python 3.10 or newer and `bq` from the Google Cloud SDK, signed in with `gcloud auth login`.

Your account needs `roles/bigquery.metadataViewer` and `roles/bigquery.user` on the project. Project owners need the first one too, because the Owner role does not include it.

```bash
git clone https://github.com/niloy-biswas/bigquery-to-git
pip install ./bigquery-to-git
bigquery-to-git --project YOUR_PROJECT --output-dir ./my-sql --dry-run
```

Local runs write files but never commit.

## Development

```bash
uv run --no-project --with pytest pytest
uv run --no-project --with ruff ruff check src tests
```

The tests need no Google Cloud access.

## License

[MIT](LICENSE). This project is not affiliated with Google.
