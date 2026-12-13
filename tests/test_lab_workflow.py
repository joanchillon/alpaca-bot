"""lab.yml runs several labs at once without them stepping on each other (Coordinator task 4A, Dec 10 2026)."""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAB = open(os.path.join(ROOT, ".github", "workflows", "lab.yml"), encoding="utf-8").read()


def test_runs_queue_per_branch_script_and_tag():
    assert "group: lab-${{ github.ref }}-${{ inputs.script }}-${{ inputs.tag }}" in LAB
    assert "cancel-in-progress: false" in LAB


def test_inputs_reach_the_shell_only_through_env():
    """Input text pasted into a run: line could run commands; every use is the concurrency group or an env value."""
    for line in LAB.splitlines():
        if "${{ inputs." in line:
            assert re.match(r"\s*(group|SCRIPT|TAG|LAB_TAG):", line), line


def test_a_tagged_run_writes_to_its_own_folder_and_checks_the_tag():
    assert "^[a-z0-9-]{1,32}$" in LAB
    assert 'grep -q BT_OUT "backtest/$SCRIPT"' in LAB
    assert 'BT_OUT=$GITHUB_WORKSPACE/results/${SCRIPT%.py}/$TAG' in LAB


def test_results_are_never_committed():
    """Results come from Alpaca market data, which may not be redistributed, and the repo is public (DECISIONS #36)."""
    bt = open(os.path.join(ROOT, ".github", "workflows", "backtest.yml"), encoding="utf-8").read()
    for wf in (LAB, bt):
        assert "git push" not in wf and "git add" not in wf and "contents: write" not in wf
        assert "retention-days: 3" in wf
    ignore = open(os.path.join(ROOT, ".gitignore"), encoding="utf-8").read().splitlines()
    assert "results/" in ignore


def test_the_cache_is_saved_only_when_the_run_added_data():
    assert "if: always() && env.CACHE_AFTER != env.CACHE_BEFORE" in LAB
    assert LAB.index("CACHE_BEFORE=") < LAB.index("Run backtests") < LAB.index("CACHE_AFTER=")
