"""Offline tests. No network: the Odds API and Google Sheets are mocked."""
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import config  # noqa: E402
import pacing  # noqa: E402
import sheet_format as sf  # noqa: E402
import nba_odds_pilot as pilot  # noqa: E402

CT = ZoneInfo("America/Chicago")
FIX = Path(__file__).parent / "fixtures"
SNAP = Path("/workspace/apps-script/pub")


def ct(y, mo, d, h, mi=0):
    return datetime(y, mo, d, h, mi, tzinfo=CT).astimezone(timezone.utc)


# ------------------------------------------------------------ pacing
@pytest.mark.parametrize("hours,expected", [
    (20, 120), (8.01, 120), (8.0, 60), (5, 60), (3.0, 30), (2, 30),
    (1.0, 10), (0.5, 10), (0.01, 10), (0, None), (-1, None), (40, None),
])
def test_props_tiers(hours, expected):
    assert pacing.props_interval_minutes(hours) == expected


def test_quiet_hours():
    assert pacing.in_quiet_hours(ct(2026, 12, 29, 2, 0))
    assert pacing.in_quiet_hours(ct(2026, 12, 29, 5, 55))
    assert not pacing.in_quiet_hours(ct(2026, 12, 29, 6, 0))
    assert not pacing.in_quiet_hours(ct(2026, 12, 29, 1, 55))
    evening = ct(2026, 12, 30, 0, 10).isoformat()  # 6:10 PM CT Dec 29
    assert pacing.quiet_blocks(ct(2026, 12, 29, 3), [evening])
    # a game within 8h overrides quiet hours (e.g. 9 AM CT tip)
    morning = ct(2026, 12, 29, 9, 0).isoformat()
    assert not pacing.quiet_blocks(ct(2026, 12, 29, 3), [morning])


def test_started_games_skipped_and_due_logic():
    now = ct(2026, 12, 29, 18, 30)  # 30 min before a 7 PM tip
    events = [
        {"id": "soon", "commence_time": ct(2026, 12, 29, 19).isoformat()},
        {"id": "live", "commence_time": ct(2026, 12, 29, 18).isoformat()},
    ]
    d = pacing.decide_props(events, {}, now)
    assert d["soon"][0] is True
    assert d["live"] == (False, "started")
    # pulled 5 min ago -> not due (10 min tier); pulled 10 min ago -> due
    st = {"props": {"soon": ct(2026, 12, 29, 18, 25).isoformat()}}
    assert pacing.decide_props(events, st, now)["soon"][0] is False
    st = {"props": {"soon": ct(2026, 12, 29, 18, 20).isoformat()}}
    assert pacing.decide_props(events, st, now)["soon"][0] is True
    # grace: 9 minutes after a pull in the 10-minute tier counts as due
    st = {"props": {"soon": ct(2026, 12, 29, 18, 21).isoformat()}}
    assert pacing.decide_props(events, st, now)["soon"][0] is True


def test_game_odds_pacing():
    events = [{"id": "a", "commence_time": ct(2026, 12, 29, 19).isoformat()}]
    assert pacing.game_interval_minutes(events, ct(2026, 12, 29, 12)) == 60
    assert pacing.game_interval_minutes(events, ct(2026, 12, 29, 16, 30)) == 15
    assert pacing.game_interval_minutes(events, ct(2026, 12, 29, 21)) == 15  # live window
    assert pacing.game_interval_minutes(events, ct(2026, 12, 29, 23, 30)) is None
    st = {"game": ct(2026, 12, 29, 12).isoformat()}
    assert pacing.decide_game(events, st, ct(2026, 12, 29, 12, 30))[0] is False
    assert pacing.decide_game(events, st, ct(2026, 12, 29, 13, 0))[0] is True
    assert pacing.decide_game(events, {}, ct(2026, 12, 29, 4))[0] is False  # quiet


def test_full_day_pull_times_all_7pm():
    from estimate_credits import simulate
    pulls, _, game = simulate(datetime(2026, 12, 29), [(19, 0)] * 9)
    assert set(pulls.values()) == {19}
    assert game == 41


# ------------------------------------------------------------ formatting
def load(name):
    return json.loads((FIX / name).read_text())


def test_props_rows_match_apps_script_shape():
    ev = load("event_odds_props.json")
    rows = sf.event_rows(ev)
    assert rows[0] == ["4e44986e2a5932d1265491ca01915564", "2026-12-30T00:10:00Z", "fanduel",
                       "2026-12-29T16:32:48Z", "Atlanta Hawks", "Chicago Bulls",
                       "player_assists", "Over", "Josh Giddey", 106, 8.5]
    dd = [r for r in rows if r[6] == "player_double_double"]
    assert dd and dd[0][7] == "Yes" and dd[0][10] == ""
    mfb = [r for r in rows if r[6] == "player_method_of_first_basket"]
    assert {r[7] for r in mfb} >= {"Dunk"}
    assert all(len(r) == 11 for r in rows)


def test_game_rows_blank_description_and_point():
    evs = load("odds_bulk_game.json")
    rows = sf.event_rows(evs[0])
    h2h = [r for r in rows if r[6] == "h2h"][0]
    assert h2h[8] == "" and h2h[10] == ""
    assert any(r[6] == "h2h_lay" for r in rows)


def test_grid_layout():
    grid = sf.build_grid(sf.meta_rows(10992217, 4007783), {"a": [["a"] + [""] * 10]}, ["a"])
    assert grid[0][:2] == ["Requests Used", 10992217]
    assert grid[1][:2] == ["Requests Remaining", 4007783]
    assert grid[2] == [""] * 11
    assert grid[3] == sf.HEADERS
    assert grid[4][0] == "a"
    meta, by = sf.split_existing(grid)
    assert meta == [["Requests Used", 10992217], ["Requests Remaining", 4007783]]
    assert list(by) == ["a"]


@pytest.mark.skipif(not (SNAP / "t_0.csv").exists(), reason="snapshot not on this box")
def test_layout_matches_published_snapshot():
    for f in ("t_0.csv", "NBA_GAME.csv"):
        rows = list(csv.reader(open(SNAP / f)))
        assert rows[0][0] == "Requests Used" and rows[1][0] == "Requests Remaining"
        assert rows[2][:11] == [""] * 11
        assert rows[3] == sf.HEADERS


def test_all_23_markets_kept():
    assert len(config.PROPS_MARKETS) == 23
    for m in ("player_double_double", "player_triple_double", "player_first_basket",
              "player_first_team_basket", "player_method_of_first_basket"):
        assert m in config.PROPS_MARKETS
    assert len(config.PROPS_BOOKMAKERS) == 45


# ------------------------------------------------------------ end to end (mocked)
class FakeApi:
    def __init__(self):
        self.credits_spent = 0
        self.last_used = None
        self.last_remaining = None
        self.props_calls = []
        self.game_calls = 0
        self.events_list = load("events.json")
        self.props = load("event_odds_props.json")
        self.bulk = load("odds_bulk_game.json")

    def events(self):
        return self.events_list

    def event_props(self, eid):
        self.props_calls.append(eid)
        self.credits_spent += 5
        self.last_used, self.last_remaining = 11000000, 4000000
        d = dict(self.props)
        src = [e for e in self.events_list if e["id"] == eid][0]
        d.update({k: src[k] for k in ("id", "commence_time", "home_team", "away_team")})
        return d

    def game_odds(self):
        self.game_calls += 1
        self.credits_spent += 21
        self.last_used, self.last_remaining = 11000021, 3999979
        return self.bulk


@pytest.fixture
def dry(tmp_path, monkeypatch):
    monkeypatch.setattr(pilot, "OUT_DIR", tmp_path)
    monkeypatch.setattr(pilot, "STATE_FILE", tmp_path / "state.json")
    monkeypatch.setattr(config, "FORCE", False)
    return tmp_path


def tick(api, monkeypatch, when):
    monkeypatch.setenv("NOW_UTC", when.isoformat())
    assert pilot.run(api=api, gc=None) == 0


def read_csv(p):
    with open(p, newline="") as f:
        return list(csv.reader(f))


def test_end_to_end_dry_run(dry, monkeypatch):
    api = FakeApi()
    tick(api, monkeypatch, ct(2026, 12, 29, 12))
    assert len(api.props_calls) == len(api.events_list)
    assert api.game_calls == 1
    rows = read_csv(dry / "player_props.csv")
    assert rows[0][:2] == ["Requests Used", "11000021"] or rows[0][0] == "Requests Used"
    assert rows[3] == sf.HEADERS
    g = read_csv(dry / "odds.csv")
    assert g[3] == sf.HEADERS

    # 10 minutes later: nothing due (60-min tier at 7h out, hourly game odds)
    api.props_calls.clear(); api.game_calls = 0
    tick(api, monkeypatch, ct(2026, 12, 29, 12, 10))
    assert api.props_calls == [] and api.game_calls == 0

    # 6:30 PM CT: games at 6:10 have started -> skipped; later games pulled (10-min tier)
    api.props_calls.clear()
    tick(api, monkeypatch, ct(2026, 12, 29, 18, 30))
    started = {e["id"] for e in api.events_list if pacing.parse_iso(e["commence_time"]) <= ct(2026, 12, 29, 18, 30)}
    assert started and not (started & set(api.props_calls))
    assert api.props_calls
    # started games keep their last rows in the tab
    ids = {r[0] for r in read_csv(dry / "player_props.csv")[4:]}
    assert started <= ids


def test_failed_game_keeps_previous_rows(dry, monkeypatch):
    from odds_client import OddsApiError
    api = FakeApi()
    tick(api, monkeypatch, ct(2026, 12, 29, 12))
    before = read_csv(dry / "player_props.csv")

    def boom(eid):
        raise OddsApiError("props: HTTP 500")
    api.event_props = boom
    monkeypatch.setenv("NOW_UTC", ct(2026, 12, 29, 18, 30).isoformat())
    assert pilot.run(api=api, gc=None) == 1
    assert read_csv(dry / "player_props.csv")[4:] == before[4:]

# ------------------------------------------------------------ API client (mocked HTTP)
class FakeResp:
    def __init__(self, payload, status=200, headers=None):
        self._p = payload
        self.status_code = status
        self.headers = headers or {}
        self.text = json.dumps(payload)

    def json(self):
        return self._p


class FakeSession:
    def __init__(self):
        self.calls = []

    def get(self, url, params=None, timeout=None, headers=None):
        self.calls.append((url, dict(params)))
        body = {"id": "abc", "bookmakers": []} if "/events/" in url else []
        return FakeResp(body, headers={"X-Requests-Used": "10", "X-Requests-Remaining": "90", "X-Requests-Last": "0"})


def test_client_uses_free_events_and_bookmaker_list(capsys):
    from odds_client import OddsApi, region_equivalents
    s = FakeSession()
    api = OddsApi("SECRET-KEY-123", session=s)
    api.events()
    api.event_props("abc")
    api.game_odds()
    (u1, p1), (u2, p2), (u2b, p2b), (u3, p3) = s.calls
    assert u1.endswith("/v4/sports/basketball_nba/events") and "markets" not in p1
    assert u2.endswith("/events/abc/odds") and u2b.endswith("/events/abc/odds")
    assert p2["bookmakers"].split(",") + p2b["bookmakers"].split(",") == config.PROPS_BOOKMAKERS
    assert len(p2["bookmakers"].split(",")) == 40 and "regions" not in p2
    assert len(p2["markets"].split(",")) == 23
    assert p2["oddsFormat"] == "american" and p2["dateFormat"] == "iso"
    assert u3.endswith("/v4/sports/basketball_nba/odds")
    assert p3["regions"] == "us,us2,au,uk,eu,us_dfs,us_ex" and "bookmakers" not in p3
    assert p3["markets"] == "h2h,spreads,totals"
    assert region_equivalents(config.PROPS_BOOKMAKERS) == 5
    assert "SECRET-KEY-123" not in capsys.readouterr().out


def test_props_split_into_40_book_chunks_and_merged():
    import odds_client

    class Resp:
        def __init__(self, books):
            self.status_code = 200
            self.headers = {"x-requests-last": "10"}
            self._b = books
            self.text = ""

        def json(self):
            return {"id": "e1", "bookmakers": [{"key": b, "markets": []} for b in reversed(self._b)]}

    class Sess:
        def __init__(self):
            self.calls = []

        def get(self, url, params=None, timeout=None, headers=None):
            books = params["bookmakers"].split(",")
            self.calls.append(books)
            return Resp(books)

    sess = Sess()
    api = odds_client.OddsApi("x", session=sess)
    out = api.event_props("e1abcdefgh")
    assert len(config.PROPS_BOOKMAKERS) > 40
    assert all(len(c) <= 40 for c in sess.calls) and len(sess.calls) == 2
    assert [b["key"] for b in out["bookmakers"]] == config.PROPS_BOOKMAKERS
