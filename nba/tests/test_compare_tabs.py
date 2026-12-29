import json
import sys
from datetime import datetime, timezone
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import compare_tabs as ct
from chain.sheets_helper import MAIN_SPREADSHEET_ID, PP_SPREADSHEET_ID

DAYTIME = datetime(2026, 12, 29, 23, 0, tzinfo=timezone.utc)


def test_compare_ignores_row_order_and_equivalent_values():
    live = [
        ["Player Name", "Stat Type", "Line", "Date", "Date"],
        ["A Player", "Points", 20, 46385, "2026-12-29"],
        ["B Player", "Rebounds", 5, 46385, ""],
        ["C Player", "Assists", 3, 46385, ""],
        ["", "", "", "", ""],
    ]
    test = [
        ["Player Name", "Stat Type", "Line", "Date", "Date"],
        ["B Player", "Rebounds", "5.0", "12/29/2026", ""],
        ["A Player", "Points", 21, 46385, "12/30/2026"],
        ["D Player", "Assists", 4, 46385, ""],
    ]
    r = ct.compare_grids(live, test, ("Player Name", "Stat Type"))
    assert r["headers_match"]
    assert (r["live_rows"], r["test_rows"]) == (3, 3)
    assert (r["matched"], r["live_only"], r["test_only"]) == (2, 1, 1)
    assert r["different_rows"] == 1
    assert r["columns"] == {
        "Player Name": 0, "Stat Type": 0, "Line": 1, "Date": 0, "Date (2)": 1,
    }
    assert {e["column"] for e in r["examples"]} == {"Line", "Date (2)"}


def test_header_order_mismatch_still_compares_by_name():
    r = ct.compare_grids(
        [["Player", "MIN Avg", "PTS Avg"], ["A", 30, 20]],
        [["Player", "PTS Avg", "MIN Avg"], ["A", 20, 30]],
        ("Player",),
    )
    assert not r["headers_match"]
    assert r["different_rows"] == 0
    assert "MISMATCH" in "\n".join(ct.render_tab("projections", "PROJECTIONS", r))


def test_duplicate_keys_and_example_limit():
    live = [["Player", "Value"]] + [["Same", i] for i in range(2)] + [[f"P{i}", 1] for i in range(8)]
    test = [["Player", "Value"], ["Same", 0]] + [[f"P{i}", 2] for i in range(8)]
    r = ct.compare_grids(live, test, ("Player",))
    assert r["duplicate_live"] == 1
    assert r["columns"]["Value"] == 8
    assert r["live_only"] == 1
    assert len(r["examples"]) == 5


def test_cheat_sheet_zero_projected_fp():
    headers = ["Draftable ID", "Player Name", "Projected FP"]
    live = [headers, [1, "A", 0], [2, "B", "0.00"], [3, "C", 12], [4, "D", ""]]
    test = [headers, [1, "A", 28], [2, "B", 0], [3, "C", 0], [4, "D", 5]]
    z = ct.compare_grids(live, test, ("Draftable ID",), cheat_sheet=True)["zero_projected"]
    assert (z["live"], z["test"], z["live_blank"]) == (2, 2, 1)
    assert "A" in z["live_examples"][0] and "test=28" in z["live_examples"][0]
    assert len(z["test_examples"]) == 2


class ReadOnlyFake:
    def __init__(self):
        self.reads = []

    def read(self, sid, title):
        self.reads.append((sid, title))
        if title == "PROJECTIONS TEST":
            raise PermissionError("do-not-print-this-error-detail")
        if title == "DRAFTTABLE":
            return None
        if title.startswith("CHEAT SHEET"):
            return [["Draftable ID", "Player Name", "Projected FP"],
                    [1, "A", 0 if title == "CHEAT SHEET" else 10]]
        return [["Player", "Value"], ["A", 1]]


def test_report_to_log_and_summary_is_readonly(tmp_path, monkeypatch, capsys):
    reader = ReadOnlyFake()
    summary = tmp_path / "summary.md"
    secret = "private-test-secret-value"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GOOGLE_SERVICE_ACCOUNT_JSON", json.dumps({"private_key": secret}))
    monkeypatch.setenv("STEPS", "")
    monkeypatch.setenv("FORCE", "false")

    original = reader.read

    def read_with_secret(sid, title):
        data = original(sid, title)
        if title == "FINAL PROJECTIONS TEST":
            return [["Player", "Value"], ["A", secret]]
        return data

    reader.read = read_with_secret
    assert ct.main(reader=reader, now_utc=DAYTIME) == 0
    out = capsys.readouterr().out
    assert summary.read_text() == out
    assert "### pp_combo: PP+CD" in out
    assert "### cheat_sheet: CHEAT SHEET" in out
    assert "Projected FP = 0" in out
    assert "Tab not found: DRAFTTABLE" in out
    assert "PermissionError" in out
    assert "do-not-print-this-error-detail" not in out
    assert secret not in out
    assert "[REDACTED]" in out
    assert (PP_SPREADSHEET_ID, "PP+CD") in reader.reads
    assert (MAIN_SPREADSHEET_ID, "CHEAT SHEET TEST") in reader.reads
    assert len(reader.reads) == 22


def test_sheets_adapter_only_reads():
    class WS:
        def __init__(self, title):
            self.title = title

        def get_values(self, value_render_option):
            assert value_render_option == "UNFORMATTED_VALUE"
            return [["Player"], [self.title]]

    class Book:
        def worksheets(self):
            return [WS("PP+CD"), WS("PP+CD TEST")]

    class Client:
        def open_by_key(self, key):
            return Book()

    reader = ct.ReadOnlySheets(Client())
    assert reader.read("id", "PP+CD") == [["Player"], ["PP+CD"]]
    assert reader.read("id", "missing") is None
    assert ct.READONLY_SCOPE.endswith(".readonly")


def test_selected_steps_quiet_hours_and_setup_failure(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setenv("FORCE", "false")
    monkeypatch.setenv("STEPS", "cheat_sheet")
    reader = ReadOnlyFake()
    assert ct.main(reader=reader, now_utc=DAYTIME) == 0
    assert len(reader.reads) == 2

    quiet = datetime(2026, 12, 30, 9, 0, tzinfo=timezone.utc)
    reader.reads.clear()
    assert ct.main(reader=reader, now_utc=quiet) == 0
    assert reader.reads == []

    monkeypatch.delenv("GOOGLE_SERVICE_ACCOUNT_JSON", raising=False)
    assert ct.main(now_utc=DAYTIME) == 0
    assert "Comparison unavailable" in capsys.readouterr().out


def test_workflow_runs_comparison_after_chain():
    import nba_chain

    assert [t[0] for t in ct.TABS] == [name for name, _ in nba_chain.STEPS]
    path = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "nba-chain.yml"
    text = path.read_text()
    assert text.index("run: python nba_chain.py") < text.index("run: python compare_tabs.py")
    comparison = text[text.index("- name: Compare TEST tabs"):]
    assert "continue-on-error: true" in comparison
