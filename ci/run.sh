#!/usr/bin/env bash
# One tracker run: tests, scan, feed update, site build, commit of data/.
# Run from the root of the repository that holds data/ and publishes public/.
# SRC points to the code (default: this repository). Detailed output goes to a log file, not to the public log.
set -uo pipefail
SRC="${SRC:-.}"
LOG="${RUNNER_TEMP:-/tmp}/tracker.log"
out() { echo "$1=$2" >> "${GITHUB_OUTPUT:-/dev/null}"; }

if ! (cd "$SRC" && python -m unittest -q test_classify test_pipeline test_mute) > "$LOG" 2>&1; then
  echo "tests failed"; out ok false; exit 1
fi
echo "tests passed"

# first run in a new repository: start from the feed collected so far
if [ ! -d data/feed ] && [ -d "$SRC/data/feed" ] && [ "$SRC" != "." ]; then
  mkdir -p data && cp -r "$SRC/data/feed" data/feed && cp "$SRC/data/log.jsonl" data/ 2>/dev/null || true
fi

timeout 80m python "$SRC/scan.py" --out out trending --pages 3 --durations 24h,6h \
  --min-pool-age 0 --skip-young 30 >> "$LOG" 2>&1
n=$(ls out/raw/*.json 2>/dev/null | wc -l)
echo "scanned $n coins"
if [ "$n" -eq 0 ]; then out ok false; exit 0; fi

python "$SRC/update_feed.py" data/feed out/raw --keep-days 14 >> "$LOG" 2>&1
sudo apt-get install -y --no-install-recommends librsvg2-bin fonts-inter >> "$LOG" 2>&1
python "$SRC/site.py" public/index.html out/raw --feed-dir data/feed --cards-dir public/cards >> "$LOG" 2>&1
cp "$SRC/assets/og.png" public/og.png 2>/dev/null || true
mkdir -p public/media && cp "$SRC"/assets/media/* public/media/ 2>/dev/null || true
mkdir -p public/policy && cp "$SRC/web/policy.html" public/policy/index.html
for f in public/cards/*.svg; do [ -e "$f" ] && rsvg-convert -w 1200 "$f" -o "${f%.svg}.png"; done
echo "feed: $(ls data/feed/*.json 2>/dev/null | wc -l) coins"
# new catches to the Telegram channel (does nothing without the TELEGRAM_BOT_TOKEN secret)
python "$SRC/announce.py" data/feed public/cards --state data/announced.json 2>&1 | grep "^telegram:" || true

git config user.name "github-actions[bot]"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add data
if ! git diff --cached --quiet; then
  git commit -qm "feed $(date -u '+%Y-%m-%d %H:%M') UTC" && git pull -q --rebase && git push -q && echo "data committed"
fi
out ok true
