#!/bin/zsh
# Run weekly by launchd: refresh token totals and push only when they changed.
set -euo pipefail
cd "$(dirname "$0")/.."

git pull --rebase --quiet
/opt/homebrew/bin/python3 scripts/update_tokens.py

if git diff --quiet -- README.md data/tokens.json; then
  echo "tokens unchanged"
  exit 0
fi
git add README.md data/tokens.json
git commit --quiet -m "chore(tokens): update agent token usage"
git push --quiet
