#!/usr/bin/env bash
set -euo pipefail

FILE="data/nba/test/nba_dfs_cheat_sheet.csv"
cd "$(git rev-parse --show-toplevel)"

export GIT_AUTHOR_NAME='github-actions[bot]'
export GIT_AUTHOR_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

FILES=()
for f in "$FILE" "data/nba/game_odds.csv"; do
  if [ -f "$f" ]; then
    FILES+=("$f")
  fi
done
if [ ${#FILES[@]} -eq 0 ]; then
  echo "No DFS CSV generated; nothing to commit."
  exit 0
fi

git add -- "${FILES[@]}"
if git diff --cached --quiet -- "${FILES[@]}"; then
  echo "DFS CSV unchanged; no commit."
  exit 0
fi

git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    -c commit.gpgsign=false \
    commit -m "Update NBA DFS cheat sheet TEST CSV [skip ci]" -- "${FILES[@]}"

# The workflow's nba-sheets concurrency group covers this commit and push.
# Rebase onto any code changes pushed to main; never force-push.
for attempt in 1 2 3; do
  if ! git pull --rebase origin main; then
    git rebase --abort || true
    echo "Unable to rebase DFS CSV commit onto origin/main." >&2
    exit 1
  fi
  if git push origin HEAD:main; then
    echo "DFS CSV committed and pushed."
    exit 0
  fi
  if [ "$attempt" -lt 3 ]; then
    echo "Push failed; rebasing and retrying ($attempt/3)." >&2
    sleep $((attempt * 2))
  fi
done
echo "Unable to push DFS CSV." >&2
exit 1
