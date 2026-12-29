# 925 Sports odds pipeline

Pulls sportsbook odds from The Odds API on GitHub Actions and writes them to Google Sheets, paced by tip time to save credits.

One folder per sport, sharing the repo secrets `ODDS_API_KEY` and `GOOGLE_SERVICE_ACCOUNT_JSON`:

- `nba/`: NBA player props and game odds (see `nba/README.md`)
