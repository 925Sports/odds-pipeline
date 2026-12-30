"""Save the normalized NBA DFS CHEAT SHEET TEST output as a repository CSV."""
import csv
import io
import math
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from chain.sheets_helper import MAIN_SPREADSHEET_ID
from chain.tab_format import EPOCH, _column_kind

RELATIVE_PATH = Path("data/nba/test/nba_dfs_cheat_sheet.csv")
DEFAULT_PATH = Path(__file__).resolve().parents[1] / RELATIVE_PATH


def _clock(seconds: int) -> str:
    hour, rem = divmod(seconds, 3600)
    minute, second = divmod(rem, 60)
    return f"{hour % 12 or 12}:{minute:02d}:{second:02d}"


def csv_value(header: Any, value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not math.isfinite(value):
            return ""
        kind = _column_kind(header)
        if kind and 0 <= value < 100000:
            seconds = round(float(value) * 86400)
            if kind == "time":
                t = seconds % 86400
                return _clock(t) + (" AM" if t < 43200 else " PM")
            dt = EPOCH + timedelta(seconds=seconds)
            date = f"{dt.month}/{dt.day}/{dt.year}"
            t = seconds % 86400
            if t:
                return f"{date} {_clock(t)}" + (" AM" if t < 43200 else " PM")
            return date
        text = format(Decimal(str(value)), "f")
        if "." in text:
            text = text.rstrip("0").rstrip(".")
        return "0" if text in ("", "-0") else text
    # Preserve strings exactly, including Draftable ID and the JS-style Date.
    return str(value)


def render_csv(grid: list[list[Any]]) -> bytes:
    buf = io.StringIO(newline="")
    writer = csv.writer(buf, lineterminator="\n")
    headers = list(grid[0])
    writer.writerow(["" if h is None else str(h) for h in headers])
    for row in grid[1:]:
        writer.writerow([
            csv_value(headers[i] if i < len(headers) else "", value)
            for i, value in enumerate(row)
        ])
    return buf.getvalue().encode("utf-8")


def export_dfs_csv(store: Any, summary: dict, path: Path = DEFAULT_PATH) -> bool:
    """Write the CSV only for a successful TEST-mode DFS step in this run."""
    if getattr(store, "write_live", False):
        print("DFS CSV export skipped: chain is not in TEST mode")
        return False
    if not any(name == "dfs_cheat_sheet" for name, _ in summary.get("ok", [])):
        print("DFS CSV export skipped: dfs_cheat_sheet did not complete; previous file kept")
        return False
    grid = getattr(store, "outputs", {}).get((MAIN_SPREADSHEET_ID, "nba dfs cheat sheet"))
    if not grid or len(grid) < 2:
        raise ValueError("DFS CSV export: no output from dfs_cheat_sheet")
    data = render_csv(grid)
    path = Path(path)
    if path.exists() and path.read_bytes() == data:
        print(f"DFS CSV unchanged: {path}")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    print(f"DFS CSV saved: {path} ({len(grid) - 1} rows, {len(grid[0])} columns)")
    return True
