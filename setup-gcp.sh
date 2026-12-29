#!/usr/bin/env bash
# Let one GitHub repository read BigQuery metadata, without a service account key.
# Safe to run again: it skips whatever already exists.
# Needs gcloud and gh, both signed in.
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: setup-gcp.sh --project PROJECT_ID --repo OWNER/NAME [options]

Creates a service account and a Workload Identity Federation provider that
only this GitHub repository can use.

Options:
  --service-account NAME  service account name (default: bigquery-to-git)
  --pool NAME             workload identity pool (default: github)
  --provider NAME         provider in that pool (default: bigquery-to-git)
  --dry-run               print the changes without making them
  --help                  show this help
USAGE
}

die() {
  echo "error: $*" >&2
  exit 1
}

# Print a command that changes something, and run it unless this is a dry run.
run() {
  printf '+'
  printf ' %q' "$@"
  printf '\n'
  [[ "$DRY_RUN" == true ]] || "$@" </dev/null
}

# A new service account can take a few seconds to become visible.
run_with_retry() {
  local attempt
  for attempt in 1 2 3 4 5; do
    if run "$@"; then return; fi
    echo "Attempt $attempt failed. Trying again in 5 seconds."
    sleep 5
  done
  die "command kept failing: $*"
}

PROJECT="" REPO="" DRY_RUN=false
ACCOUNT=bigquery-to-git POOL=github PROVIDER=bigquery-to-git

while [[ $# -gt 0 ]]; do
  case "$1" in
    --dry-run) DRY_RUN=true; shift; continue ;;
    --help) usage; exit 0 ;;
    --project | --repo | --service-account | --pool | --provider) ;;
    *) usage >&2; die "unknown option: $1" ;;
  esac
  [[ $# -ge 2 && -n "$2" ]] || die "$1 needs a value"
  case "$1" in
    --project) PROJECT=$2 ;;
    --repo) REPO=$2 ;;
    --service-account) ACCOUNT=$2 ;;
    --pool) POOL=$2 ;;
    --provider) PROVIDER=$2 ;;
  esac
  shift 2
done

[[ -n "$PROJECT" ]] || { usage >&2; die "--project is required"; }
[[ "$REPO" =~ ^[A-Za-z0-9-]+/[A-Za-z0-9._-]+$ ]] || die "--repo must look like OWNER/NAME"
command -v gcloud >/dev/null || die "gcloud not found. Install the Google Cloud SDK."

command -v gh >/dev/null || die "gh not found. Install the GitHub CLI."

# Trust the numeric ID. A repository name can be taken over after a rename.
REPO_ID=$(gh api "repos/$REPO" --jq .id) \
  || die "cannot read repository $REPO. Check the name and run: gh auth login"
[[ "$REPO_ID" =~ ^[0-9]+$ ]] || die "GitHub returned an unexpected repository ID: $REPO_ID"

project=$(gcloud projects describe "$PROJECT" --format='value[separator="|"](projectId,projectNumber)') \
  || die "cannot read project $PROJECT. Check the ID and run: gcloud auth login"
PROJECT=${project%%|*}
PROJECT_NUMBER=${project##*|}
EMAIL="$ACCOUNT@$PROJECT.iam.gserviceaccount.com"
POOL_PATH="projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/$POOL"
ISSUER=https://token.actions.githubusercontent.com
CONDITION="assertion.repository_id=='$REPO_ID'"
MAPPING=attribute.repository_id=assertion.repository_id,google.subject=assertion.sub
IN_PROJECT=(--project="$PROJECT" --quiet)
IN_POOL=("${IN_PROJECT[@]}" --location=global --workload-identity-pool="$POOL")

run gcloud services enable "${IN_PROJECT[@]}" \
  bigquery.googleapis.com bigquerydatatransfer.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com

if gcloud iam service-accounts describe "$EMAIL" "${IN_PROJECT[@]}" >/dev/null 2>&1; then
  echo "Service account $EMAIL already exists."
else
  run gcloud iam service-accounts create "$ACCOUNT" "${IN_PROJECT[@]}" \
    --display-name="BigQuery to Git"
fi

# Metadata only: these roles cannot read table data.
for role in roles/bigquery.metadataViewer roles/bigquery.user; do
  run_with_retry gcloud projects add-iam-policy-binding "$PROJECT" --quiet \
    --member="serviceAccount:$EMAIL" --role="$role" --condition=None --format=none
done

state=$(gcloud iam workload-identity-pools describe "$POOL" "${IN_PROJECT[@]}" \
  --location=global --format='value(state)' 2>/dev/null) || state=""
case "$state" in
  "") run gcloud iam workload-identity-pools create "$POOL" "${IN_PROJECT[@]}" --location=global ;;
  ACTIVE) echo "Pool $POOL already exists." ;;
  *) die "pool $POOL is $state. Restore it or choose another --pool name." ;;
esac

provider=$(gcloud iam workload-identity-pools providers describe "$PROVIDER" "${IN_POOL[@]}" \
  --format='value[separator="|"](state,disabled,attributeCondition,oidc.issuerUri,attributeMapping.list())' \
  2>/dev/null) || provider=""
case "$provider" in
  "")
    run gcloud iam workload-identity-pools providers create-oidc "$PROVIDER" "${IN_POOL[@]}" \
      --issuer-uri="$ISSUER" --attribute-mapping="$MAPPING" \
      --attribute-condition="$CONDITION"
    ;;
  "ACTIVE||$CONDITION|$ISSUER|$MAPPING") echo "Provider $PROVIDER already exists." ;;
  *) die "provider $PROVIDER exists with other settings ($provider). Choose another --provider name." ;;
esac

run_with_retry gcloud iam service-accounts add-iam-policy-binding "$EMAIL" "${IN_PROJECT[@]}" \
  --role=roles/iam.workloadIdentityUser --condition=None --format=none \
  --member="principalSet://iam.googleapis.com/$POOL_PATH/attribute.repository_id/$REPO_ID"

echo
echo "GCP_WIF_PROVIDER=$POOL_PATH/providers/$PROVIDER"
echo "GCP_SERVICE_ACCOUNT=$EMAIL"
echo
if ! { run gh variable set GCP_WIF_PROVIDER --repo "$REPO" --body "$POOL_PATH/providers/$PROVIDER" \
  && run gh variable set GCP_SERVICE_ACCOUNT --repo "$REPO" --body "$EMAIL"; }; then
  die "could not set the repository variables. Add the two values above yourself under
Settings > Secrets and variables > Actions > Variables. Everything else is ready."
fi

if [[ "$DRY_RUN" == true ]]; then
  echo "Dry run: nothing was changed."
else
  echo "Done. New permissions can take a few minutes to work."
fi
