"""Run the sync step exactly as action.yml defines it."""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

ROOT = Path(__file__).parents[1]

# Like the real bq, this script imports a module that sits next to it.
FAKE_BQ = f"""#!{sys.executable}
import json, sys
import bootstrapping
if "--datasets" in sys.argv:
    print(json.dumps({{"results": [{{"location": "US"}}]}}))
elif "query" in sys.argv:
    print(json.dumps([
        {{"table_schema": "d", "table_name": "v", "view_definition": "SELECT 1"}}
    ]))
"""


def sync_step():
    """Return the env block and the script of the first step."""
    text = (ROOT / "action.yml").read_text()
    step = re.search(r"- name: Sync SQL files\n(.*?)\n\n", text, re.DOTALL).group(1)
    env, script = re.search(
        r" env:\n(.*?)\n      run: \|\n(.*)", step, re.DOTALL
    ).groups()
    return dict(re.findall(r"^ +(\w+): (.+)$", env, re.MULTILINE)), script


def run_step(tmp_path, **inputs):
    values = {
        "github.action_path": str(ROOT),
        "inputs.project": "my-project",
        "inputs.resource": "all",
        "inputs.output-dir": ".",
        "inputs.max-delete-percent": "25",
        "inputs.dry-run": "false",
        **{f"inputs.{name.replace('_', '-')}": value for name, value in inputs.items()},
    }
    env, script = sync_step()
    env = {
        name: re.sub(r"\$\{\{ (.+?) \}\}", lambda m: values[m[1]], value).strip('"')
        for name, value in env.items()
    }

    tools = tmp_path / "bin"
    checkout = tmp_path / "checkout"
    tools.mkdir()
    checkout.mkdir()
    (tools / "bq").write_text(FAKE_BQ)
    (tools / "bq").chmod(0o755)
    (tools / "bootstrapping.py").write_text("")
    (tools / "python3").symlink_to(sys.executable)
    (checkout / "json.py").write_text("raise RuntimeError('imported from checkout')")

    result = subprocess.run(
        ["bash", "-eo", "pipefail", "-c", script],
        cwd=checkout,
        env={
            "PATH": f"{tools}:{os.environ['PATH']}",
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary.md"),
            **env,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return checkout, tmp_path / "summary.md"


def test_step_writes_files_and_summary(tmp_path):
    checkout, summary = run_step(tmp_path)
    assert (checkout / "views/d/v.sql").exists()
    assert "Files updated" in summary.read_text()


def test_dry_run_input_writes_no_files(tmp_path):
    checkout, summary = run_step(tmp_path, dry_run="true")
    assert not (checkout / "views").exists()
    assert "Dry run" in summary.read_text()
