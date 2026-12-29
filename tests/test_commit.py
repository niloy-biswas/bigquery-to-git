import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

COMMIT_SCRIPT = Path(__file__).parents[1] / "commit.sh"


def git(repo, *args):
    result = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def commit(repo):
    subprocess.run([COMMIT_SCRIPT], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    git(tmp_path, "init", "--quiet", "--bare", "remote.git")
    git(tmp_path, "clone", "--quiet", "remote.git", "work")
    work = tmp_path / "work"
    git(work, "config", "user.name", "Test")
    git(work, "config", "user.email", "test@example.com")
    git(work, "config", "commit.gpgsign", "false")
    (work / "views").mkdir()
    for name in ("changed", "stale"):
        (work / f"views/{name}.sql").write_text(name)
    git(work, "add", ".")
    git(work, "commit", "--quiet", "-m", "start")
    git(work, "push", "--quiet", "origin", "HEAD")
    return work


def test_changes_become_one_pushed_commit(repo):
    (repo / "views/changed.sql").write_text("new")
    (repo / "views/stale.sql").unlink()
    (repo / "views/fresh.sql").write_text("fresh")
    (repo / "credentials.json").write_text("secret")
    commit(repo)

    assert git(repo, "rev-list", "--count", "HEAD") == "2"
    assert git(repo, "log", "-1", "--format=%s") == (
        "sync: 1 added, 1 updated, 1 deleted"
    )
    assert git(repo, "rev-parse", "HEAD") == git(repo, "rev-parse", "@{upstream}")
    assert git(repo, "status", "--short") == "?? credentials.json"


def test_dataset_named_like_an_ignored_folder_is_committed(repo):
    (repo / ".git/info/exclude").write_text("dist/\n")
    (repo / "views/dist").mkdir()
    (repo / "views/dist/a.sql").write_text("a")
    commit(repo)
    assert "views/dist/a.sql" in git(repo, "ls-files")


def test_no_changes_means_no_commit(repo):
    commit(repo)
    assert git(repo, "rev-list", "--count", "HEAD") == "1"


def test_deleting_every_file_is_committed(repo):
    for path in (repo / "views").iterdir():
        path.unlink()
    (repo / "views").rmdir()
    commit(repo)
    assert git(repo, "ls-files") == ""
