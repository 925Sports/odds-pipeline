"""Google Sheets read/write through a service account."""
import json
import os

import gspread
from google.oauth2.service_account import Credentials

SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]


def open_client():
    raw = os.environ.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise SystemExit("GOOGLE_SERVICE_ACCOUNT_JSON is not set")
    try:
        info = json.loads(raw)
    except json.JSONDecodeError:
        raise SystemExit("GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON. Paste the whole key file, including the { and }.")
    creds = Credentials.from_service_account_info(info, scopes=SCOPES)
    return gspread.authorize(creds)


def get_or_create_tab(spreadsheet, title, rows=1000, cols=11):
    try:
        return spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        print(f"  creating tab '{title}'")
        return spreadsheet.add_worksheet(title=title, rows=rows, cols=cols)


def read_tab(spreadsheet, title):
    try:
        ws = spreadsheet.worksheet(title)
    except gspread.WorksheetNotFound:
        return []
    # UNFORMATTED_VALUE keeps numbers as numbers and text as text.
    return ws.get_values(value_render_option="UNFORMATTED_VALUE")


def write_tab(spreadsheet, title, grid):
    ws = get_or_create_tab(spreadsheet, title, rows=max(1000, len(grid) + 10), cols=len(grid[0]))
    if ws.row_count < len(grid) or ws.col_count < len(grid[0]):
        ws.resize(rows=max(ws.row_count, len(grid) + 10), cols=max(ws.col_count, len(grid[0])))
    old_rows = ws.row_count
    # RAW = store values exactly as given, like Apps Script setValues: ISO times
    # stay text, odds stay numbers.
    ws.update(values=grid, range_name="A1", value_input_option="RAW")
    if old_rows > len(grid):
        ws.batch_clear([f"A{len(grid) + 1}:{_col(ws.col_count)}{old_rows}"])


def _col(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s
