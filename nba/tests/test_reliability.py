
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from chain import pp_combo, sheets_helper
from chain.sheets_helper import SheetsStore
from gspread.exceptions import APIError


class _Resp:
    def __init__(self, status):
        self.status_code = status
        self.text = "err"

    def json(self):
        return {"error": {"code": self.status_code, "message": "err", "status": "ERR"}}


def _err(status):
    return APIError(_Resp(status))


def test_retry_backs_off_on_409_429_and_5xx():
    calls = {"n": 0}
    sleeps = []

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise _err(429 if calls["n"] == 1 else 409)
        return "ok"

    assert sheets_helper.with_retry(flaky, sleep=sleeps.append, rng=lambda: 0) == "ok"
    assert calls["n"] == 3
    assert sleeps and sleeps[0] >= 15

    def forbidden():
        raise _err(403)

    with pytest.raises(APIError):
        sheets_helper.with_retry(forbidden, sleep=lambda _s: None)


class _WS:
    def __init__(self, title, wid, values=None):
        self.title = title
        self.id = wid
        self.row_count = 20
        self.col_count = 8
        self.values = values or []
        self.ops = []

    def get_values(self, value_render_option):
        self.ops.append("read")
        return self.values

    def update(self, values, range_name, value_input_option):
        self.ops.append(("update", range_name, values))

    def batch_clear(self, ranges):
        self.ops.append(("clear", tuple(ranges)))

    def resize(self, rows=None, cols=None):
        self.row_count = rows or self.row_count
        self.col_count = cols or self.col_count


class _Book:
    def __init__(self, sheets):
        self.sheets = sheets
        self.opens = 0
        self.lists = 0
        self.batches = []

    def open_by_key(self, key):
        self.opens += 1
        return self

    def worksheets(self):
        self.lists += 1
        return list(self.sheets)

    def worksheet(self, title):
        for ws in self.sheets:
            if ws.title == title:
                return ws
        from gspread.exceptions import WorksheetNotFound
        raise WorksheetNotFound(title)

    def add_worksheet(self, title, rows, cols):
        ws = _WS(title, 99)
        self.sheets.append(ws)
        return ws

    def values_batch_get(self, ranges, params=None):
        return {"valueRanges": [{"values": ws.values} for ws in self.sheets]}

    def fetch_sheet_metadata(self, params):
        return {"sheets": []}

    def batch_update(self, body):
        self.batches.append(body)


def test_reads_are_cached_and_book_opened_once():
    live = _WS("COMBO DATA", 1, [["commence_time"], ["x"]])
    book = _Book([live])
    store = SheetsStore(book)
    assert store.read_tab("book", "COMBO DATA")[1][0] == "x"
    assert store.read_tab("book", "combo data")[1][0] == "x"
    assert book.opens == 1
    assert book.lists == 1
    assert live.ops.count("read") == 0  # served by one batch read


def test_test_write_overwrites_then_clears_leftovers_only():
    live = _WS("UD FILTER", 1)
    test = _WS("UD FILTER TEST", 2)
    test.row_count = 10
    book = _Book([live, test])
    store = SheetsStore(book)
    store.write_test_tab("book", "UD FILTER", [["Scheduled At"], ["2026-12-30T01:00:00Z"]])
    kinds = [op[0] if isinstance(op, tuple) else op for op in test.ops]
    assert kinds[0] == "update"
    assert "clear" in kinds
    assert kinds.index("update") < kinds.index("clear")
    assert live.ops == []
    assert test.ops[0][2][1][0] == "2026-12-30T01:00:00Z"


def test_cutover_writes_live_in_place_and_hands_output_downstream():
    live = _WS("COMBO DATA", 7, [["old"]])
    live.row_count = 5
    book = _Book([live])
    store = SheetsStore(book, write_live=True)
    grid = [["commence_time", "bookmaker", "last_update"], ["2026-12-30T00:10:00Z", "fanduel", "2026-12-29T20:02:12Z"]]
    target = store.write_test_tab("book", "COMBO DATA", grid)
    assert target == "COMBO DATA"
    assert live.id == 7
    assert live.ops[0][0] == "update"
    assert live.ops[0][1] == "A1"
    assert book.batches == []
    assert store.read_tab("book", "COMBO DATA")[1][1] == "fanduel"


def test_default_write_stays_on_test_tab():
    live = _WS("COMBO DATA", 7)
    test = _WS("COMBO DATA TEST", 8)
    book = _Book([live, test])
    store = SheetsStore(book)
    assert store.write_live is False
    assert store.write_test_tab("book", "COMBO DATA", [["commence_time"], ["2026-12-30T00:10:00Z"]]) == "COMBO DATA TEST"
    assert live.ops == []


def test_draftable_id_is_plain_integer_text():
    assert sheets_helper._plain_draftable_id(45532977.0) == "45532977"
    assert sheets_helper._plain_draftable_id("45,532,977") == "45532977"
    assert sheets_helper._plain_draftable_id("4.5532977e7") == "45532977"
    grid = sheets_helper.normalize_draftable_ids([["Draftable ID", "Player Name"], [45532977.0, "Cooper Flagg"]])
    assert grid[1] == ["45532977", "Cooper Flagg"]


def test_pp_start_time_and_game_start_are_corrected():
    headers = ["Source", "Sport", "Player ID", "Start Time (CST)", "Game Start Time", "Scheduled At", "Odds Type", "Data ID"]
    grid = [
        headers,
        ["PrizePicks", "NBA", "1", "12:36:36 PM", "12/29/2026 19:00:00", "2026-12-30T00:00:00Z", "standard", "18626935"],
        ["PrizePicks", "NBA", "2", "1:00 PM", "12/29/2026 20:00:00", "", "demon", "2"],
    ]
    out = pp_combo.correct_pp_times(grid)
    assert out[0][:3] == ["Source", "Sport", "Player ID"]
    assert out[1][3] == "6:00 PM"
    assert out[1][4] == "2026-12-30T00:00:00Z"
    assert out[2][3] == "7:00 PM"
    assert out[2][4] == "2026-12-30T01:00:00Z"
    assert out[1][6] == "standard"


def test_dashboard_headers_and_iso_columns():
    from chain import combo_data, ud_filter
    assert combo_data.HEADERS[:3] == ["commence_time", "bookmaker", "last_update"]
    assert "label" not in [h.lower() for h in combo_data.HEADERS]
    assert ud_filter  # imported
    combo = sheets_helper.preserve_iso_columns(
        [["commence_time", "Scheduled At", "Date"], [46385.5, "2026-12-30T01:00:00Z", "12/29/2026"]],
        "COMBO DATA",
    )
    assert str(combo[1][0]).endswith("Z")
    assert combo[1][1] == "2026-12-30T01:00:00Z"
    assert combo[1][2] == "12/29/2026"


def test_dependent_steps_skip_after_upstream_failure(monkeypatch):
    import nba_chain
    from chain.sheets_helper import StepSkipped

    def boom(_store):
        raise RuntimeError("409")

    def ok(_store):
        return {"tab": "X TEST", "rows": 1}

    monkeypatch.setattr(nba_chain, "STEPS", [
        ("combo_data", boom),
        ("final_projections", ok),
        ("drafttable", ok),
    ])
    summary = nba_chain.run_chain(object(), force=True)
    assert [n for n, _ in summary["failed"]] == ["combo_data"]
    assert [n for n, _ in summary["skipped"]] == ["final_projections"]
    assert [n for n, _ in summary["ok"]] == ["drafttable"]


def test_workflows_share_concurrency_and_cutover_is_off():
    root = Path(__file__).resolve().parents[2] / ".github" / "workflows"
    chain = (root / "nba-chain.yml").read_text()
    odds = (root / "nba-odds.yml").read_text()
    assert "group: nba-sheets" in chain and "group: nba-sheets" in odds
    assert "CHAIN_WRITE_LIVE" in chain
    assert "default: false" in chain
    assert 'cron: "*/15 * * * *"' in chain


def test_dfs_layout_keeps_duplicate_headers_and_no_ownership():
    import csv
    from chain import dfs_cheat_sheet
    live = "/workspace/nba-compare/main_NBA_DFS_CHEAT_SHEET.csv"
    cheat = "/workspace/nba-compare/main_CHEAT_SHEET.csv"
    final = "/workspace/nba-compare/main_FINAL_PROJECTIONS.csv"
    try:
        with open(live, newline="", encoding="utf-8-sig") as f:
            dfs_h = next(csv.reader(f))
        with open(cheat, newline="", encoding="utf-8-sig") as f:
            cheat_h = next(csv.reader(f))
        with open(final, newline="", encoding="utf-8-sig") as f:
            final_h = next(csv.reader(f))
    except FileNotFoundError:
        pytest.skip("local published CSVs not present")
    base = dfs_cheat_sheet.combine_sheets_safely([cheat_h, ["x"] * len(cheat_h)], [final_h, ["y"] * len(final_h)])
    out_h = base[0] + dfs_cheat_sheet.COLUMNS_TO_ADD
    assert out_h == dfs_h
    assert len(out_h) == 78
    assert [i for i, h in enumerate(out_h) if h == "Opp"] == [40, 67]
    assert [i for i, h in enumerate(out_h) if h == "PrizePicks"] == [55, 68]
    assert [i for i, h in enumerate(out_h) if h == "MIN Avg"] == [47, 69]
    assert not any("own" in str(h).lower() for h in out_h)


def test_cheat_sheet_date_stays_javascript_string():
    from chain import cheat_sheet
    from chain.tab_format import normalize_date_columns
    text = cheat_sheet._display_date(46385)
    assert text == "Tue Dec 29 2026 00:00:00 GMT-0600 (Central Standard Time)"
    out = normalize_date_columns([["Date"], [text]])
    assert out[1][0] == text
