import csv
import os
import subprocess
import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chain.sheets_helper import MAIN_SPREADSHEET_ID, SheetsStore
from export_dfs_csv import RELATIVE_PATH, export_dfs_csv
from tests.test_reliability import _Book, _WS

ROOT = Path(__file__).resolve().parents[2]
DATE = "Wed Dec 30 2026 00:00:00 GMT-0600 (Central Standard Time)"


def test_export_matches_normalized_test_tab(tmp_path):
    headers = ["Player Name", "Date", "Draftable ID", "Opp", "Opp", "PrizePicks",
               "MIN Avg", "Value", "Comment", "EST. Return Date"]
    grid = [headers, ["Nikola Jokić", DATE, 45533047.0, "LAL", "LAL", 0, None,
                      0.000001, 'Comma, "quote"\nnewline', "2026-10-01"]]
    live = _WS("NBA DFS CHEAT SHEET", 1)
    test = _WS("NBA DFS CHEAT SHEET TEST", 2)
    test.col_count = 20
    store = SheetsStore(_Book([live, test]))
    store.write_test_tab(MAIN_SPREADSHEET_ID, "NBA DFS CHEAT SHEET", grid)
    path = tmp_path / RELATIVE_PATH
    summary = {"ok": [("dfs_cheat_sheet", {})]}

    assert export_dfs_csv(store, summary, path)
    with path.open(newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    assert rows[0] == headers
    assert rows[1] == ["Nikola Jokić", DATE, "45533047", "LAL", "LAL", "0", "",
                       "0.000001", 'Comma, "quote"\nnewline', "10/1/2026"]
    written = next(op[2] for op in test.ops if isinstance(op, tuple) and op[0] == "update")
    assert written[1][2] == rows[1][2]
    assert live.ops == []
    before = path.read_bytes()
    assert not export_dfs_csv(store, summary, path)

    store.outputs[(MAIN_SPREADSHEET_ID, "nba dfs cheat sheet")] = [["changed"], ["changed"]]
    assert not export_dfs_csv(store, {"ok": []}, path)
    store.write_live = True
    assert not export_dfs_csv(store, summary, path)
    assert path.read_bytes() == before


def run(cwd, *args, env=None):
    return subprocess.run(args, cwd=cwd, env=env, check=True, text=True,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT).stdout


def test_commit_script_rebases_and_skips_unchanged(tmp_path):
    env = dict(os.environ)
    env.update({
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Developer",
        "GIT_AUTHOR_EMAIL": "dev@example.com",
        "GIT_COMMITTER_NAME": "Developer",
        "GIT_COMMITTER_EMAIL": "dev@example.com",
    })
    remote = tmp_path / "remote.git"
    first = tmp_path / "first"
    other = tmp_path / "other"
    run(tmp_path, "git", "init", "--bare", "-b", "main", str(remote), env=env)
    run(tmp_path, "git", "clone", str(remote), str(first), env=env)
    run(first, "git", "checkout", "-B", "main", env=env)
    (first / "code.txt").write_text("initial\n")
    run(first, "git", "add", "code.txt", env=env)
    run(first, "git", "commit", "-m", "initial", env=env)
    run(first, "git", "push", "-u", "origin", "main", env=env)
    run(tmp_path, "git", "clone", str(remote), str(other), env=env)

    (other / "code.txt").write_text("updated\n")
    run(other, "git", "commit", "-am", "concurrent code change", env=env)
    run(other, "git", "push", "origin", "main", env=env)

    bot_env = {k: v for k, v in env.items() if k not in (
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL")}
    script = str(ROOT / "nba" / "commit_dfs_csv.sh")
    assert "nothing to commit" in run(first, "bash", script, env=bot_env)
    path = first / RELATIVE_PATH
    path.parent.mkdir(parents=True)
    path.write_text("Player Name\nA\n")
    (first / "unrelated.txt").write_text("do not commit\n")
    run(first, "bash", script, env=bot_env)

    log = run(remote, "git", "log", "--format=%s|%an", "main", env=env)
    assert "Update NBA DFS cheat sheet TEST CSV [skip ci]|github-actions[bot]" in log
    assert "concurrent code change" in log
    files = run(remote, "git", "ls-tree", "-r", "--name-only", "main", env=env)
    assert "unrelated.txt" not in files
    assert run(remote, "git", "show", f"main:{RELATIVE_PATH}", env=env) == "Player Name\nA\n"

    head = run(remote, "git", "rev-parse", "main", env=env)
    assert "no commit" in run(first, "bash", script, env=bot_env)
    assert run(remote, "git", "rev-parse", "main", env=env) == head


def test_workflow_commits_csv_inside_shared_concurrency_group():
    chain = yaml.safe_load((ROOT / ".github/workflows/nba-chain.yml").read_text())
    odds = yaml.safe_load((ROOT / ".github/workflows/nba-odds.yml").read_text())
    assert chain["concurrency"]["group"] == odds["concurrency"]["group"] == "nba-sheets"
    job = chain["jobs"]["chain"]
    assert job["permissions"]["contents"] == "write"
    steps = job["steps"]
    runner = next(s for s in steps if s.get("id") == "chain")
    assert runner["env"]["DFS_CSV_PATH"].endswith("/data/nba/test/nba_dfs_cheat_sheet.csv")
    commit = next(s for s in steps if s.get("run") == "bash nba/commit_dfs_csv.sh")
    assert steps.index(commit) > steps.index(runner)
    assert "refs/heads/main" in commit["if"]
    script = (ROOT / "nba/commit_dfs_csv.sh").read_text()
    assert "--force" not in script and "push -f" not in script
