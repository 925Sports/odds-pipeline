"""Extract and persist The Odds API bookmaker deep links to data/nba_links.json.

Additive sidecar for the +EV Dashboard: never alters Google Sheets output.
"""
import json
import os
import re
import unicodedata
from pathlib import Path

# Dashboard-relevant books (US sportsbooks, exchanges, DFS, Pinnacle).
# Only books that actually return at least one event/market/outcome link are written.
LINK_BOOKS = {
    "ballybet",
    "betmgm",
    "betonlineag",
    "betparx",
    "betrivers",
    "betus",
    "bovada",
    "draftkings",
    "espnbet",
    "fanatics",
    "fanduel",
    "fliff",
    "hardrockbet",
    "kalshi",
    "lowvig",
    "mybookieag",
    "novig",
    "pinnacle",
    "polymarket",
    "polymarket_us",
    "prizepicks",
    "prophetx",
    "williamhill_us",
}


def norm_name(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = re.sub(r"[^a-z0-9 ]+", " ", s.lower())
    return re.sub(r"\s+", " ", s).strip()


def fmt_point(pt):
    if pt is None or pt == "":
        return ""
    try:
        n = float(pt)
        return str(int(n)) if n.is_integer() else f"{n:g}"
    except (TypeError, ValueError):
        return str(pt).strip()


def outcome_key(market_key, outcome):
    name = str(outcome.get("name") or "").strip()
    desc = str(outcome.get("description") or "").strip()
    pt = fmt_point(outcome.get("point"))
    if market_key == "h2h":
        return f"h2h|{norm_name(name)}||"
    if market_key == "spreads":
        return f"spreads|{norm_name(name)}||{pt}"
    if market_key == "totals":
        return f"totals||{name.lower()}|{pt}"
    if desc:
        return f"{market_key}|{norm_name(desc)}|{name.lower()}|{pt}"
    return f"{market_key}|{norm_name(name)}||{pt}"


def extract_event_links(event_data, allowed_books=LINK_BOOKS):
    if not isinstance(event_data, dict):
        return None
    eid = event_data.get("id")
    if not eid:
        return None
    books_out = {}
    for bm in event_data.get("bookmakers") or []:
        bkey = bm.get("key")
        if not bkey or (allowed_books and bkey not in allowed_books):
            continue
        ev_link = bm.get("link") or None
        mkt_links = {}
        out_links = {}
        for m in bm.get("markets") or []:
            mkey = m.get("key")
            if not mkey:
                continue
            if m.get("link"):
                mkt_links[mkey] = m["link"]
            for o in m.get("outcomes") or []:
                olink = o.get("link")
                if olink:
                    out_links[outcome_key(mkey, o)] = olink
        if ev_link or mkt_links or out_links:
            entry = {}
            if ev_link:
                entry["e"] = ev_link
            if mkt_links:
                entry["m"] = mkt_links
            if out_links:
                entry["o"] = out_links
            books_out[bkey] = entry
    if not books_out:
        return None
    return {
        "id": eid,
        "away": event_data.get("away_team") or "",
        "home": event_data.get("home_team") or "",
        "commence": event_data.get("commence_time") or "",
        "books": books_out,
    }


def _merge_book(existing, incoming):
    merged = {}
    ev_link = incoming.get("e") or existing.get("e")
    if ev_link:
        merged["e"] = ev_link
    m = dict(existing.get("m") or {})
    m.update(incoming.get("m") or {})
    if m:
        merged["m"] = m
    o = dict(existing.get("o") or {})
    o.update(incoming.get("o") or {})
    if o:
        merged["o"] = o
    return merged


def merge_and_save_links(path, updated_iso, listed_ids, pulled_events):
    """Merge newly extracted event link payloads into existing JSON and write."""
    p = Path(path)
    existing = {}
    if p.exists():
        try:
            doc = json.loads(p.read_text(encoding="utf-8") or "{}")
            existing = doc.get("events") or {}
        except (OSError, json.JSONDecodeError):
            existing = {}

    listed_set = set(listed_ids or [])
    events_out = {
        eid: ev for eid, ev in existing.items()
        if not listed_set or eid in listed_set
    }

    for raw in pulled_events or []:
        extracted = extract_event_links(raw)
        if not extracted:
            continue
        eid = extracted["id"]
        prev = events_out.get(eid) or {
            "away": extracted["away"],
            "home": extracted["home"],
            "commence": extracted["commence"],
            "books": {},
        }
        prev["away"] = extracted["away"] or prev.get("away", "")
        prev["home"] = extracted["home"] or prev.get("home", "")
        prev["commence"] = extracted["commence"] or prev.get("commence", "")
        books = dict(prev.get("books") or {})
        for bkey, bval in extracted["books"].items():
            books[bkey] = _merge_book(books.get(bkey) or {}, bval)
        prev["books"] = books
        events_out[eid] = prev

    payload = {
        "updated": updated_iso,
        "sport": "basketball_nba",
        "events": events_out,
    }
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(payload, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    total_out = sum(
        len(b.get("o") or {})
        for ev in events_out.values()
        for b in (ev.get("books") or {}).values()
    )
    print(f"  wrote links JSON ({len(events_out)} events, {total_out} outcome links) to {p}")
    return payload


def default_links_path():
    env = os.environ.get("LINKS_JSON_PATH", "").strip()
    if env:
        return Path(env)
    return Path(__file__).resolve().parent.parent / "data" / "nba_links.json"
