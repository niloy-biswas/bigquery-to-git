import os
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

SCRIPT = Path(__file__).parents[1] / "setup-gcp.sh"
CONDITION = "assertion.repository_id=='77'"
MAPPING = "attribute.repository_id=assertion.repository_id,google.subject=assertion.sub"
PROVIDER = f"ACTIVE||{CONDITION}|https://token.actions.githubusercontent.com|{MAPPING}"

# Logs every call. Reads succeed only if the matching variable is set.
FAKE_GCLOUD = """#!/bin/bash
echo "gcloud $*" >> "$CALLS"
answer() { [[ -n "$1" ]] && echo "$1"; }
case "$*" in
  "projects describe"*) echo "proj|42" ;;
  *add-iam-policy-binding*) [[ -z "$BINDING_FAILS" ]] ;;
  "iam service-accounts describe"*) answer "$ACCOUNT_STATE" ;;
  "iam workload-identity-pools describe"*) answer "$POOL_STATE" ;;
  "iam workload-identity-pools providers describe"*) answer "$PROVIDER_STATE" ;;
esac
"""
FAKE_GH = """#!/bin/bash
echo "gh $*" >> "$CALLS"
case "$1" in
  api) [[ -z "$REPO_HIDDEN" ]] && echo 77 ;;
  variable) [[ -z "$VARIABLES_FAIL" ]] ;;
esac
"""


@pytest.fixture
def setup(tmp_path):
    no_wait = "#!/bin/bash\n"
    fakes = {"gcloud": FAKE_GCLOUD, "gh": FAKE_GH, "sleep": no_wait}
    for name, body in fakes.items():
        (tmp_path / name).write_text(body)
        (tmp_path / name).chmod(0o755)
    calls = tmp_path / "calls.txt"

    def run(*args, **state):
        calls.write_text("")
        path = f"{tmp_path}:{os.environ['PATH']}"
        result = subprocess.run(
            [SCRIPT, "--project", "42", "--repo", "acme/warehouse", *args],
            env={"PATH": path, "CALLS": str(calls), **state},
            capture_output=True,
            text=True,
            check=False,
        )
        changes = [
            line
            for line in calls.read_text().splitlines()
            if " describe " not in line and not line.startswith("gh api")
        ]
        return result, changes

    return run


def test_new_project_gets_everything(setup):
    result, changes = setup()
    assert result.returncode == 0, result.stderr
    text = "\n".join(changes)
    assert "service-accounts create bigquery-to-git" in text
    assert "workload-identity-pools create github" in text
    assert f"--attribute-condition={CONDITION}" in text
    assert "attribute.repository_id/77" in text
    assert "gh variable set GCP_WIF_PROVIDER" in text
    roles = {word for word in text.split() if word.startswith("--role=")}
    assert roles == {
        "--role=roles/bigquery.metadataViewer",
        "--role=roles/bigquery.user",
        "--role=roles/iam.workloadIdentityUser",
    }


def test_dry_run_changes_nothing(setup):
    result, changes = setup("--dry-run")
    assert result.returncode == 0, result.stderr
    assert changes == []
    assert "+ gcloud iam service-accounts create" in result.stdout


def test_existing_resources_are_not_created_again(setup):
    result, changes = setup(
        ACCOUNT_STATE="yes", POOL_STATE="ACTIVE", PROVIDER_STATE=PROVIDER
    )
    assert result.returncode == 0, result.stderr
    assert not [line for line in changes if " create" in line]


@pytest.mark.parametrize(
    "state",
    [
        {"POOL_STATE": "DELETED"},
        {
            "POOL_STATE": "ACTIVE",
            "PROVIDER_STATE": PROVIDER.replace("77", "78"),
        },
        {
            "POOL_STATE": "ACTIVE",
            "PROVIDER_STATE": PROVIDER.replace("ACTIVE||", "ACTIVE|True|"),
        },
    ],
)
def test_unusable_pool_or_provider_stops_before_granting_access(setup, state):
    result, changes = setup(**state)
    assert result.returncode == 1
    assert "Choose another" in result.stderr or "choose another" in result.stderr
    assert "workloadIdentityUser" not in "\n".join(changes)


def test_values_are_printed_if_the_variables_cannot_be_set(setup):
    result, _ = setup(VARIABLES_FAIL="yes")
    assert result.returncode == 1
    assert "GCP_SERVICE_ACCOUNT=bigquery-to-git@proj.iam" in result.stdout
    assert "Add the two values above yourself" in result.stderr


def test_unreadable_repository_stops_before_any_change(setup):
    result, changes = setup(REPO_HIDDEN="yes")
    assert result.returncode == 1
    assert changes == []


def test_binding_that_keeps_failing_stops_the_setup(setup):
    result, changes = setup(BINDING_FAILS="yes")
    assert result.returncode == 1
    assert "kept failing" in result.stderr
    assert sum("metadataViewer" in line for line in changes) == 5
    assert "workload-identity-pools create" not in "\n".join(changes)


@pytest.mark.parametrize(
    "args", [["--repo", "no-slash"], ["--project"], ["--project", ""], ["--what"]]
)
def test_bad_arguments_are_rejected(setup, args):
    result, changes = setup(*args)
    assert result.returncode == 1
    assert changes == []
