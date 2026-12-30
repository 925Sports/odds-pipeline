import unicodedata

from chain import cheat_sheet, projections


def test_cheat_sheet_carries_inferred_stats_to_later_slates():
    combined = [
        ["Player Name", "Stat Type", "Combined Date"],
        ["Nikola Jokic", "Points", "12/29"],
    ]
    combo = [
        ["description", "market", "True Point Average Line", "Date"],
        ["Nikola Jokic", "player_points", 28.0, "12/29"],
        ["Nikola Jokic", "player_points_rebounds_assists", 40.0, "12/29"],
        ["Nikola Jokic", "player_rebounds", 5.0, "12/29"],
        ["Nikola Jokic", "player_points", 20.0, "12/30"],
        ["Nikola Jokic", "player_points_assists", 26.0, "12/30"],
    ]

    def player(did, slate, date):
        return ["Nikola Jokic", "C", "DEN", 10000, did, slate, "Util", date]

    dt = [
        ["Player Name", "Position", "Team", "Salary", "Draftable ID", "Slate Type", "Slate Header", "Date"],
        player(1, "Classic A", "12/29"),
        player(2, "Classic B", "12/30"),
        player(3, "Showdown", "12/29"),
        player(4, "Classic C", "12/30"),
    ]
    fp = [["Player", "Position", "Team", "DraftKings"], ["Nikola Jokic", "C", "DEN", 60]]
    grid = cheat_sheet.transform(combined, combo, dt, fp)
    h = grid[0]
    rows = {r[h.index("Draftable ID")]: dict(zip(h, r)) for r in grid[1:]}

    assert rows[1]["Assists"] == ""
    assert rows[3]["Assists"] == 7.0
    assert rows[2]["Assists"] == ""
    assert rows[4]["Assists"] == 6.0
    assert rows[1]["Projected FP"] == rows[3]["Projected FP"]
    assert rows[1]["Combined FP"] == rows[3]["Combined FP"]
    assert rows[1]["Rebounds"] == rows[3]["Rebounds"] == 5.0


def test_projections_merge_accented_and_unaccented_names():
    statapi = projections.parse_stat_api_json({"players": {
        "1": {"name": "Luka Dončić", "position": "PG", "team": "LAL", "minutes": 34, "ast": 6},
        "2": {"name": unicodedata.normalize("NFD", "Alperen Şengün"), "position": "C", "team": "HOU", "minutes": 32, "ast": 5},
        "3": {"name": "Other Player", "position": "C", "team": "BOS", "minutes": 20, "ast": 1},
    }})
    fanduel = {
        "a": {"info": {"player": "Luka Doncic"}, "stats": {"ast": 9.667, "fga": 21.3}},
        "b": {"info": {"player": "Alperen Sengun"}, "stats": {"ast": 7}},
    }
    sportsline = {"a": {"info": {"player": "Luka Doncic"}, "stats": {"ast": 7, "drb": 6}}}
    grid = projections.combine_sources(statapi, sportsline, fanduel)
    rows = {r[0]: dict(zip(grid[0], r)) for r in grid[1:]}
    assert len(rows) == 3
    assert rows["Luka Dončić"]["AST Avg"] == "7.00"
    assert rows["Luka Dončić"]["FGA Avg"] == "21.30"
    assert rows["Luka Dončić"]["DRB Avg"] == "6.00"
    assert rows[unicodedata.normalize("NFD", "Alperen Şengün")]["AST Avg"] == "5.55"
