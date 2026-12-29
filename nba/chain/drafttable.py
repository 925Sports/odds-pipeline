"""Step 1: Port of fetchDraftKingsPlayerData2 -> DRAFTTABLE TEST.

Reads public GitHub CSV 925Sports/nba-dfs-data/main/drafttable.csv and writes
all rows to 'DRAFTTABLE TEST' in NBA CHEAT SHEET AND PROPS.

Deliberate fix vs Apps Script: on HTTP error or empty CSV, keep existing tab
data intact and raise an error instead of clearing the sheet and writing an
error string into A1.
"""
import csv
import io
import time

import requests

from .sheets_helper import MAIN_SPREADSHEET_ID, SheetsStore

DRAFTTABLE_URL = "https://raw.githubusercontent.com/925Sports/nba-dfs-data/main/drafttable.csv"
LIVE_TAB = "DRAFTTABLE"


def parse_drafttable_csv(csv_text: str) -> list[list[str]]:
    """Parse drafttable CSV text into a 2D grid, matching Utilities.parseCsv."""
    if not csv_text or not csv_text.strip():
        raise ValueError("Empty CSV from GitHub")
    rows = list(csv.reader(io.StringIO(csv_text)))
    if not rows or not rows[0]:
        raise ValueError("Empty CSV from GitHub")
    return rows


def fetch_drafttable_csv(session=None, timeout: int = 30) -> str:
    sess = session or requests
    url = f"{DRAFTTABLE_URL}?cb={int(time.time() * 1000)}"
    resp = sess.get(url, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"Error fetching GitHub CSV: HTTP {resp.status_code}")
    return resp.text


def run(store: SheetsStore, session=None) -> dict:
    csv_text = fetch_drafttable_csv(session=session)
    grid = parse_drafttable_csv(csv_text)
    tab = store.write_test_tab(MAIN_SPREADSHEET_ID, LIVE_TAB, grid, label="NBA CHEAT SHEET AND PROPS")
    return {"tab": tab, "rows": len(grid) - 1}
