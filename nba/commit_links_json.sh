#!/usr/bin/env bash
set -euo pipefail

FILE="data/nba_links.json"
cd "$(git rev-parse --show-toplevel)"

if [ ! -f "$FILE" ]; then
  echo "No NBA links JSON generated; nothing to commit."
  exit 0
fi

export GIT_AUTHOR_NAME='github-actions[bot]'
export GIT_AUTHOR_EMAIL='41898282+github-actions[bot]@users.noreply.github.com'
export GIT_COMMITTER_NAME="$GIT_AUTHOR_NAME"
export GIT_COMMITTER_EMAIL="$GIT_AUTHOR_EMAIL"

git add -- "$FILE"
if git diff --cached --quiet -- "$FILE"; then
  echo "NBA links JSON unchanged; no commit."
  exit 0
fi

git -c user.name='github-actions[bot]' \
    -c user.email='41898282+github-actions[bot]@users.noreply.github.com' \
    -c commit.gpgsign=false \
    commit -m "Update NBA sportsbook deep links [skip ci]" -- "$FILE"

# Runs inside the workflow's nba-sheets concurrency group.
# Rebase onto any changes pushed to main; never force-push.
for attempt in 1 2 3; do
  if ! git pull --rebase origin main; then
    git rebase --abort || true
    echo "Unable to rebase NBA links commit onto origin/main." >&2
    exit 1
  fi
  if git push origin HEAD:main; then
    echo "NBA links JSON committed and pushed."
    exit 0
  fi
  if [ "$attempt" -lt 3 ]; then
    echo "Push failed; rebasing and retrying ($attempt/3)." >&2
    sleep $((attempt * 2))
  fi
done
echo "Unable to push NBA links JSON." >&2
exit 1
