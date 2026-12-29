#!/usr/bin/env python3
"""Estimate Odds API credits per day: current Apps Script vs this pilot.

Offline only. Simulates one day in 5-minute ticks with the same pacing code the
pilot uses. No API calls.
"""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import config
import pacing
from odds_client import region_equivalents

CT = ZoneInfo(config.TIMEZONE)

# Snapshot of Dec 29, 2026: 9 games, 205 markets returned across them
# (23 per game, 2 games missing method_of_first_basket).
MARKETS_RETURNED = 205
N_GAMES = 9
REGIONS_NOW = 7


def simulate(day, tip_hours_ct, tick_min=5):
    tips = [datetime(day.year, day.month, day.day, h, m, tzinfo=CT).astimezone(timezone.utc)
            for h, m in tip_hours_ct]
    events = [{"id": f"g{i}", "commence_time": t.isoformat()} for i, t in enumerate(tips)]
    state = {"props": {}}
    start = datetime(day.year, day.month, day.day, 0, 0, tzinfo=CT).astimezone(timezone.utc)
    props_pulls = {e["id"]: 0 for e in events}
    game_pulls = 0
    props_markets = 0.0
    t = start
    while t < start + timedelta(days=1):
        for eid, (pull, _) in pacing.decide_props(events, state, t).items():
            if pull:
                props_pulls[eid] += 1
                state["props"][eid] = t.isoformat()
                props_markets += MARKETS_RETURNED / N_GAMES
        pull, _ = pacing.decide_game(events, state, t)
        if pull:
            game_pulls += 1
            state["game"] = t.isoformat()
        t += timedelta(minutes=tick_min)
    return props_pulls, props_markets, game_pulls


def report(label, tip_hours_ct):
    day = datetime(2026, 12, 29)
    props_pulls, props_markets, game_pulls = simulate(day, tip_hours_ct)
    mult = region_equivalents(config.PROPS_BOOKMAKERS)
    pilot_props = props_markets * mult
    pilot_game = game_pulls * len(config.GAME_MARKETS) * (
        region_equivalents(config.GAME_BOOKMAKERS) if config.GAME_BOOKMAKERS else REGIONS_NOW)

    print(f"\n=== {label} ===")
    print(f"Pilot props pulls per game: {sorted(props_pulls.values())} (total game-pulls {sum(props_pulls.values())})")
    print(f"Pilot game odds bulk calls: {game_pulls}")
    print(f"Pilot props credits: {props_markets:.0f} markets x {mult} regions = {pilot_props:,.0f}")
    print(f"Pilot game credits:  {game_pulls} calls x 3 markets x 7 regions = {pilot_game:,.0f}")
    print(f"Pilot total: {pilot_props + pilot_game:,.0f}")
    for cadence, runs in (("15 min", 96), ("30 min", 48), ("5 min", 288)):
        cur_props = runs * (REGIONS_NOW + REGIONS_NOW * MARKETS_RETURNED)
        cur_game = runs * (REGIONS_NOW + N_GAMES * len(config.GAME_MARKETS) * REGIONS_NOW)
        print(f"Current Apps Script every {cadence} ({runs} runs): props {cur_props:,} + game {cur_game:,} = {cur_props + cur_game:,}"
              f"  -> pilot saves {1 - (pilot_props + pilot_game) / (cur_props + cur_game):.0%}")


if __name__ == "__main__":
    report("9-game slate, all tips 7:00 PM CT", [(19, 0)] * 9)
    report("9-game slate, staggered tips like Dec 29 (3 at 6:10, 3 at 7:10, 2 at 9:10, 1 at 9:40 PM CT)",
           [(18, 10)] * 3 + [(19, 10)] * 3 + [(21, 10)] * 2 + [(21, 40)])
