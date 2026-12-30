# NBA odds pilot (GitHub Actions)

This is a test version of a GitHub job that replaces two of your Google Apps Scripts:

| Apps Script | Writes to | Replaced by |
|---|---|---|
| NBA player props `getOdds` | `PLAYER PROPS` in spreadsheet `1zjrYfKHJBPnH6oW73aZc_bt_NRSP6XNFg0UDt1J_7-o` | this job, writing to **`PLAYER PROPS TEST`** |
| NBA game odds `getOdds` | `ODDS` in "NBA GAME ODDS - SCHEDULE" `1IZuFF0Cx640LsuzmmcgSfKJ93MVG6IWWJN2zagZ9cFE` | this job, writing to **`ODDS TEST`** |

During the pilot it only writes to the TEST tabs, so your live tabs and everything that reads them (`copyPlayerProps`, `updateComboData`, COMBO DATA, the betting dashboard) are not touched. You compare the TEST tab with the real tab for a few days, and only then switch over.

What it changes compared with the Apps Scripts:

- Gets the list of games from The Odds API's free `/events` endpoint instead of a paid `h2h` call.
- Asks for the 45 sportsbooks that actually showed up in `PLAYER PROPS` (`bookmakers=`) instead of 7 whole regions. Every 10 books count as 1 region, so this costs 5 instead of 7.
- **Keeps all 23 prop markets**, including double-double, triple-double, first basket, first team basket and method of first basket.
- Gets game odds (moneyline, spread, total) for the whole slate in **one** call instead of one call per game. Game odds keep the 7 regions, because the `ODDS` tab has 81 books and listing 81 books would cost more than 7 regions.
- Pulls props for each game based on how close that game is to tip-off, and skips games that already started.
- Keeps the Odds API key in a GitHub secret instead of in the code.

## Files

| File | What it is |
|---|---|
| `nba_odds_pilot.py` | The main script. One run = one check ("tick"). |
| `config.py` | All settings you might change: markets, book lists, pacing, sheet IDs, tab names. |
| `pacing.py` | Decides which games are due for a pull. |
| `sheet_format.py` | Turns the API data into the same rows and layout as the Apps Script. |
| `odds_client.py` | Talks to The Odds API and logs the credit headers. |
| `sheets_io.py` | Reads and writes Google Sheets with the service account. |
| `estimate_credits.py` | Offline credit estimate (no API calls). |
| `tests/` | Offline tests with sample API responses. |
| `.github/workflows/nba-odds-pilot.yml` | The GitHub schedule (every 5 minutes) and manual run button. |
| `requirements.txt` | Python packages the job installs. |

## How the schedule works

The GitHub job wakes up every 5 minutes, but it only spends credits when something is due.

| Time until that game's tip-off | Props pulled at most every |
|---|---|
| more than 36 hours | not pulled |
| 8 to 36 hours | 2 hours |
| 3 to 8 hours | 60 minutes |
| 1 to 3 hours | 30 minutes |
| under 1 hour | 10 minutes |
| already started | not pulled (its last rows stay in the tab until the game leaves the API list) |

- **Quiet hours:** between 2 AM and 6 AM Central nothing is pulled, unless a game starts within 8 hours.
- **Game odds:** one bulk call every 60 minutes early in the day, every 15 minutes once the next game is within 3 hours of tip, and every 15 minutes until 4 hours after the last tip (so live games stay in `ODDS`, like today).
- All of these numbers are in the pacing section of `config.py`.

### Where "last pulled" times are kept

In a small tab called **`NBA ODDS PILOT STATE`** in the props spreadsheet (`1zjrYfKH…`). The job creates it on its first run. It holds one line of text with the last pull time for each game. This is simpler and more reliable than committing a file back to the repo (which causes extra commits and can clash with other changes) or the Actions cache (which GitHub can delete at any time). If the tab is ever cleared, the job just treats every game as due once.

Because games that are not due keep their previous rows, the TEST tab is rebuilt from the rows already in it plus the newly pulled games. Games that disappear from the API list (finished games) are removed, the same way the Apps Script drops them.

## Setup (one time, about 15 minutes)

### Step 1. Create a Google service account

A service account is a "robot" Google account that GitHub uses to write to your sheets.

1. Go to [Google Cloud Console](https://console.cloud.google.com/) and sign in with the Google account that owns the sheets.
2. At the top, click the project picker and choose **New project**. Name it something like `925-odds-pilot` and click **Create**.
3. Make sure that new project is selected. In the search bar at the top, search for **Google Sheets API**, open it, and click **Enable**.
4. In the search bar, search for **Service accounts** and open it. Click **Create service account**.
5. Name it `nba-odds-pilot` and click **Create and continue**. You can skip the optional role steps: click **Continue**, then **Done**.
6. Copy the service account's email address. It looks like `nba-odds-pilot@925-odds-pilot.iam.gserviceaccount.com`.
7. Click the service account, open the **Keys** tab, click **Add key → Create new key**, pick **JSON**, and click **Create**. A `.json` file downloads. Keep it private: it works like a password.

### Step 2. Share the two spreadsheets with the service account

1. Open the props spreadsheet: <https://docs.google.com/spreadsheets/d/1zjrYfKHJBPnH6oW73aZc_bt_NRSP6XNFg0UDt1J_7-o/edit>
2. Click **Share**, paste the service account email, set it to **Editor**, untick "Notify people", and click **Share**.
3. Do the same for "NBA GAME ODDS - SCHEDULE": <https://docs.google.com/spreadsheets/d/1IZuFF0Cx640LsuzmmcgSfKJ93MVG6IWWJN2zagZ9cFE/edit>

You do not need to create the TEST tabs yourself. The job creates `PLAYER PROPS TEST`, `ODDS TEST` and `NBA ODDS PILOT STATE` the first time it runs.

### Step 3. Put the code in a GitHub repository

Use a **private** repository, for example `925Sports/nba-odds-pilot`. Upload the contents of this folder, keeping `.github/workflows/nba-odds-pilot.yml` in that same folder path. (Nothing has been uploaded yet.)

### Step 4. Add the two secrets

1. In the repository, open **Settings → Secrets and variables → Actions**.
2. Click **New repository secret**. Name: `ODDS_API_KEY`. Secret: your Odds API key. Click **Add secret**.
3. Click **New repository secret** again. Name: `GOOGLE_SERVICE_ACCOUNT_JSON`. Secret: open the downloaded `.json` file in Notepad or TextEdit, select all, copy, and paste the whole thing, including the first `{` and last `}`. Click **Add secret**.

### Step 5. Run it once by hand

1. Open the **Actions** tab. If GitHub asks, enable workflows.
2. Click **NBA odds pilot** on the left, then **Run workflow**.
3. Leave both boxes unticked (unticked = follow the schedule, write to TEST tabs). Click **Run workflow**.
4. When it finishes, click the run and open the log. Each API call prints a line like
   `props 4e44986e: HTTP 200 | x-requests-last=115 x-requests-used=... x-requests-remaining=...`
   and the end shows `Credits used this run: ...`. The key is never printed.
5. Check the spreadsheets: `PLAYER PROPS TEST` and `ODDS TEST` should have the same layout as the real tabs.

After that, the schedule runs it every 5 minutes by itself. GitHub sometimes starts scheduled runs a few minutes late; the pacing allows for that.

To force a full pull for testing, run it by hand with **Pull everything now** ticked.

## Comparing the TEST tabs with the real tabs

For 2 or 3 days, compare `PLAYER PROPS` with `PLAYER PROPS TEST`, and `ODDS` with `ODDS TEST`:

- Same header row on row 4: `id, commence_time, bookmaker, last_update, home_team, away_team, market, label, description, price, point`.
- Same games, same sportsbooks, same markets (including the yes/no markets), same player names.
- Prices and lines match when both were pulled around the same time.
- Row counts are close. Small differences are normal because the two pulls happen at different minutes, and because started games are no longer refreshed by the pilot.

Tip: the "Requests Used" number at the top of each TEST tab shows your account total, so you can watch daily usage while the pilot runs.

## Switching to the live tabs (only after you approve)

1. Turn off the Apps Script triggers for the two `getOdds` scripts, so the old and new jobs don't overwrite each other.
2. In the repository, go to **Settings → Secrets and variables → Actions → Variables → New repository variable**. Name: `WRITE_TO_LIVE_TABS`. Value: `true`.
3. From then on every run writes to `PLAYER PROPS` and `ODDS`. To go back, set the variable to `false` and turn the Apps Script triggers back on.

`copyPlayerProps` keeps copying `PLAYER PROPS` into the main workbook as it does now.

## Changing settings

Open `config.py` on GitHub and click the pencil icon.

- **Books:** `PROPS_BOOKMAKERS` lists the 45 books. Delete any you don't want. Cost stays at 5 regions until you get down to 40 books, then drops to 4.
- **Markets:** `PROPS_MARKETS` has all 23. Leave them unless you decide to drop some.
- **Pacing:** `PROPS_TIERS`, the quiet hours, and the game odds intervals.

## Running the tests (optional, for a developer)

```
python -m pip install -r requirements.txt
python -m pytest -q tests
python estimate_credits.py
```

The tests use sample API responses and never call The Odds API.

---

## NBA processing chain (`nba_chain.py`, TEST tabs only)

Workflow: `.github/workflows/nba-chain.yml` (runs every 15 minutes, skips 2–6 AM CT quiet hours, zero Odds API credits).

Every step writes **only** to `<TAB> TEST` so live tabs and downstream consumers are untouched until cutover:

| Order | Step name | Ported Apps Script | TEST tab written | Workbook |
|---|---|---|---|---|
| 1 | `drafttable` | `fetchDraftKingsPlayerData2` | `DRAFTTABLE TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 2 | `combine_props` | `combinePropData` | `Combined TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 3 | `ud_filter` | `exportDataToUDFilter` | `UD FILTER TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 4 | `prizepicks` | `fetchPrizePicksnfl` (league 7) | `Prizepicks TEST` (+ `FailedLeagues TEST`) | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 5 | `projections` | `combineNBAProjections` | `PROJECTIONS TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 6 | `combo_data` | `updateComboData` | `COMBO DATA TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 7 | `final_projections` | `updateFinalProjections` | `FINAL PROJECTIONS TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 8 | `cheat_sheet` | `createCheatSheet` | `CHEAT SHEET TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 9 | `lineups` | `processData` | `STARTING LINEUPS PROJECTION TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 10 | `dfs_cheat_sheet` | `combineSheetsSafely` + `updateDFSCheatWithPPFantasy` | `NBA DFS CHEAT SHEET TEST` | NBA CHEAT SHEET AND PROPS (`1zYQqcsZ…`) |
| 11 | `pp_combo` | `mergePPandCombo` | `PP+CD TEST` | PRIZEPICKS NBA CHEAT SHEET WITH PROPS (`1wJQkHC1…`) |

### PrizePicks (no API key needed)

The `prizepicks` step uses the same public endpoint as the original `fetchPrizePicksnfl`:
`https://partner-api.prizepicks.com/projections?league_id=7&single_stat=true`,
with browser-like headers. It retries up to 3 attempts with backoff. If PrizePicks
blocks the request, rate-limits it, or returns empty data, the step logs the
reason, records NBA in `FailedLeagues TEST`, keeps the previous `Prizepicks TEST`
data, and lets the rest of the chain continue.

### Deliberate fixes vs original Apps Scripts
- **Keep previous data on fetch/empty failure:** `drafttable`, `prizepicks`, `projections`, and downstream steps never clear their TEST tab before fetching or on empty/error responses.
- **`FailedLeagues TEST` workbook bug fixed:** original `checkForFailedLeagues` pointed to an unrelated workbook (`1-Vc6fkKc…`); failures now log to `FailedLeagues TEST` in the main workbook.
- **`combinePropData` stale date removed:** removed hardcoded `"Thu 08:00pm" -> "7/31/2025"`; weekday+time strings compute the next occurrence dynamically.
- **`updateFinalProjections` clock & column guards:** uses actual UTC time instead of hardcoded `2026-01-26T19:11:00Z` for `Game Odds Snap`, and guards missing optional column indices so Python never overwrites the last column.
- **`combineNBAProjections` without NBA RW:** uses only STATAPI, SportsLine, and FanDuel. The NBA RW workbook is no longer read; if SportsLine and FanDuel return nothing, STATAPI is still used, and if all three are empty the previous TEST tab is kept.
- **`updateComboData` dates:** `Date` uses Central Time for timestamps with a timezone, matching the original Apps Script, instead of the UTC date.
- **`fetchPrizePicksnfl` times:** `Start Time (CST)` is the actual Central Standard Time. The original subtracted six hours and then formatted in GMT-6, showing times six hours early.
- **Formatting:** each TEST tab copies cell and number formatting from its corresponding live tab (read-only), and date/time columns are stored as Google Sheets dates and times. Default formats are used if the live tab has none. The live `PP+CD` `True Price` column displays some odds as 1899 dates; the TEST tab keeps that column numeric.
- **Inputs during parallel testing:** downstream steps read the existing live input tabs, not the other TEST tabs. At cutover, switch these steps over together so each one reads the newly written output.
- **Read-only comparison report:** after the chain, `nba/compare_tabs.py` reads each TEST tab and its corresponding live tab and reports layout, row counts, key matches, and value differences in the job log and the GitHub Actions run summary. Differences do not fail the job. If the `steps` input limits the run, only those steps are compared.


## Reliability and later cutover

Sheets reads and writes retry HTTP 409, 429, and 5xx with exponential backoff and jitter. Each spreadsheet is opened once, its tab list is cached, and tab values are loaded with one batch read and reused. Formatting is still copied onto TEST tabs, but the live-tab format lookup is retried.

If a step fails or is skipped, later steps that depend on its output are skipped and listed in the summary. `nba-chain` and `nba-odds` share the concurrency group `nba-sheets`, so they do not edit the same workbook at the same time.

Cutover is off by default. Set the repository variable `CHAIN_WRITE_LIVE=true`, or check the manual **cutover** input, to write each step into its existing live tab in place. The tab is not deleted or recreated, so its gid and publish settings stay the same. The full range is overwritten in one call, and only leftover rows below it are cleared afterward. While cutover is on, a downstream step reads an upstream output from the same run in memory instead of the previous live tab. Do not enable this until the TEST comparison is accepted.

The workflow log prints the gid of every tab written, including `NBA DFS CHEAT SHEET TEST`.

## Dashboard and NBA Tools column rules

- `COMBO DATA`: `commence_time`, `last_update`, and `Scheduled At` stay ISO 8601 with `Z` or an offset. Only `Date` is the Central Time calendar date. The header stays row 1 and starts with `commence_time,bookmaker,last_update`. No `label` column is added.
- `PP+CD`: `Start Time (CST)` is corrected to the real Central tip time. The live value is six hours early, and live PP+CD also shows an extra 36 minutes 36 seconds. `Game Start Time` is written as ISO UTC with `Z`, the same form as `Scheduled At`, instead of the old Eastern wall-clock text such as `12/29/2026 19:00:00`. PrizePicks Optimizer also reads this column.
- `UD FILTER`: header stays row 1, and `Scheduled At` stays ISO with `Z`.
- `NBA DFS CHEAT SHEET`: 78 columns, including the duplicate `Opp`, `PrizePicks`, and `MIN Avg` headers. `Draftable ID` is plain integer text. The `Date` column stays the JavaScript date string.

## Alignment, rounding, and temporarily empty inputs

The Sheets API omits trailing empty cells from each row. The lineup, NBA DFS cheat sheet, and PP+CD merges pad input rows to the width of their headers before appending columns, matching Apps Script's rectangular ranges. Decimal formatting rounds exact halfway values away from zero, like JavaScript `toFixed`.

The legacy Apps Scripts clear live data rows before refilling them. If a main-workbook input produced by this chain has no data, the chain uses the output it already produced in the same run, if available, or re-reads the live tab up to two times. This does not change which tabs are written.

For `PP+CD`, `Scheduled At` remains the first source for the tip time. If it is missing, a numeric Sheets value in `Game Start Time` is treated as Eastern time. If that is also missing, the chain uses the corrected PrizePicks time from the same run or the Odds API commence time for that team.

The final log also prints the gids of existing TEST tabs that were not written during the run.

## NBA DFS cheat sheet TEST CSV

After a successful `dfs_cheat_sheet` step in TEST mode, the workflow writes the normalized output to `data/nba/test/nba_dfs_cheat_sheet.csv`. It commits and pushes that file with `GITHUB_TOKEN` only when the content changed, after pulling with rebase. The commit happens inside the shared `nba-sheets` concurrency group. If the DFS step is skipped or fails, the previous CSV is kept.

## Matching inferred stats and accented player names

- **CHEAT SHEET:** each row writes the stats known before that row infers missing values from combo markets, as Apps Script does. The first processed row for a player and date therefore leaves inferred stats blank, while later slates or roles for that player and date display them. The inferred values are used for fantasy-point calculations on every row.
- **PROJECTIONS:** player names are matched across STATAPI, SportsLine, and FanDuel after removing accents, while displayed names are preserved. HTML-encoded apostrophes are also matched to the same player rather than creating a separate row.

## Current game lines

The combo_data, final_projections, and dfs_cheat_sheet steps read the live ODDS tab in the NBA game odds workbook and calculate Fav, Spread, and O/U from the average spread and total, rounded to one decimal. final_projections falls back to Game Odds Snap for teams without current lines or if ODDS cannot be read. Sheet layouts are unchanged, and the chain still writes only TEST tabs unless cutover is enabled.

With GAME_ODDS_CSV_PATH set, the workflow saves two rows per upcoming game to data/nba/game_odds.csv. The commit step includes this file and the DFS CSV, and commits only when either changed.
