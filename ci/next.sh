#!/usr/bin/env bash
# Keeps the 3-hour cadence alive when GitHub's schedule does not fire.
# Every run waits until 3h20m after it started. If by then a newer run of this workflow exists
# (scheduled or manual), that run takes over and this one stops. Otherwise it starts the next run.
# So there is always exactly one waiting "next" job. To stop everything: disable the workflow under Actions.
set -uo pipefail
WF="${WORKFLOW_FILE:-scan.yml}"
REPO="$GITHUB_REPOSITORY"
WAIT_S="${NEXT_WAIT_S:-12000}"   # 3h20m
ts() { date -u -d "$1" +%s 2>/dev/null || echo 0; }
q() { gh api "repos/$REPO/$1" --jq "$2" 2>/dev/null || true; }

me_created=$(ts "$(q "actions/runs/$GITHUB_RUN_ID" '.created_at // ""')")
started=$(ts "$(q "actions/runs/$GITHUB_RUN_ID" '.run_started_at // ""')")
now=$(date -u +%s)
[ "$started" -gt 0 ] || started=$now
[ "$me_created" -gt 0 ] || me_created=$started
wait=$(( started + WAIT_S - now ))
if [ "$wait" -gt 0 ]; then echo "checking again in $(( wait / 60 )) min"; sleep "$wait"; fi

newest=$(q "actions/workflows/$WF/runs?per_page=1" '.workflow_runs[0].created_at // ""')
newest_id=$(q "actions/workflows/$WF/runs?per_page=1" '.workflow_runs[0].id // ""')
echo "newest run: ${newest_id:-?} created ${newest:-?}, this run: $GITHUB_RUN_ID"
nt=$(ts "$newest")
if [ -n "$newest_id" ] && [ "$newest_id" != "$GITHUB_RUN_ID" ] && [ "$nt" -gt "$me_created" ]; then
  echo "a newer run exists, it takes over"; exit 0
fi
if [ -z "$newest_id" ]; then echo "could not read the run list, starting the next run anyway"; fi
if gh workflow run "$WF" --ref "${GITHUB_REF_NAME:-main}" -R "$REPO"; then echo "next run started"; else echo "could not start the next run"; exit 1; fi
