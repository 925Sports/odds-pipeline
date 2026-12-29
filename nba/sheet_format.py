"""Turn Odds API v4 JSON into the exact rows the Apps Script writes."""

HEADERS = [
    "id", "commence_time", "bookmaker", "last_update", "home_team", "away_team",
    "market", "label", "description", "price", "point",
]
N_COLS = len(HEADERS)


def _cell(v):
    """Missing fields become blank cells, like an undefined value in Apps Script."""
    return "" if v is None else v


def event_rows(event):
    """Same loop order as formatEventOutput(): bookmaker -> market -> outcome."""
    rows = []
    for bookmaker in event.get("bookmakers") or []:
        for market in bookmaker.get("markets") or []:
            for outcome in market.get("outcomes") or []:
                rows.append([
                    _cell(event.get("id")),
                    _cell(event.get("commence_time")),
                    _cell(bookmaker.get("key")),
                    _cell(market.get("last_update")),
                    _cell(event.get("home_team")),
                    _cell(event.get("away_team")),
                    _cell(market.get("key")),
                    _cell(outcome.get("name")),
                    _cell(outcome.get("description")),
                    _cell(outcome.get("price")),
                    _cell(outcome.get("point")),
                ])
    return rows


def meta_rows(used, remaining):
    return [
        ["Requests Used", "" if used is None else used],
        ["Requests Remaining", "" if remaining is None else remaining],
    ]


def build_grid(meta, rows_by_event, event_order):
    """Full tab contents: 2 metadata rows, 1 blank row, header, data.

    rows_by_event: {event_id: [row, ...]}
    event_order: event ids in the order they should appear (the /events order,
    which is the order the Apps Script looped games in).
    """
    grid = [pad(meta[0]), pad(meta[1]), [""] * N_COLS, list(HEADERS)]
    for eid in event_order:
        for r in rows_by_event.get(eid, []):
            grid.append(pad(r))
    return grid


def pad(row):
    row = list(row)[:N_COLS]
    return row + [""] * (N_COLS - len(row))


def split_existing(values):
    """Read a tab written in this layout back into (meta, rows_by_event).

    values: list of rows as returned by the Sheets API (may be short rows).
    """
    meta = None
    if len(values) >= 2 and values[0] and str(values[0][0]).startswith("Requests Used"):
        meta = [
            ["Requests Used", values[0][1] if len(values[0]) > 1 else ""],
            ["Requests Remaining", values[1][1] if len(values[1]) > 1 else ""],
        ]
    rows_by_event = {}
    header_seen = False
    for r in values:
        r = pad(r)
        if not header_seen:
            if r[0] == "id" and r[1] == "commence_time":
                header_seen = True
            continue
        if not r[0]:
            continue
        rows_by_event.setdefault(r[0], []).append(r)
    return meta, rows_by_event
