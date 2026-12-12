#!/usr/bin/env bash
# Backup for GitHub's schedule, which does not always fire: start the next run 3 hours after this one started.
# Stops by itself as soon as the schedule works (a scheduled run in the last 4 hours).
# To stop everything: disable the workflow under Actions.
set -uo pipefail
WF="${WORKFLOW_FILE:-scan.yml}"
REPO="$GITHUB_REPOSITORY"
ts() { date -u -d "$1" +%s 2>/dev/null || echo 0; }
q() { gh api "repos/$REPO/$1" --jq "$2" 2>/dev/null || true; }
now=$(date -u +%s)

last_sched=$(q "actions/workflows/$WF/runs?event=schedule&per_page=1" '.workflow_runs[0].created_at // ""')
echo "last scheduled run: ${last_sched:-none}"
ls=$(ts "$last_sched")
if [ "$ls" -gt 0 ] && [ $(( now - ls )) -lt 14400 ]; then
  echo "schedule works, no backup run needed"; exit 0
fi

started=$(ts "$(q "actions/runs/$GITHUB_RUN_ID" '.run_started_at // ""')")
[ "$started" -gt 0 ] || started=$now
wait=$(( started + 10800 - now ))
if [ "$wait" -gt 0 ]; then echo "next run in $(( wait / 60 )) min"; sleep "$wait"; fi

pending=$(q "actions/workflows/$WF/runs?status=queued&per_page=1" '.total_count')
if [ "${pending:-0}" != "0" ]; then echo "a run is already queued"; exit 0; fi
if gh workflow run "$WF" --ref "${GITHUB_REF_NAME:-main}" -R "$REPO"; then echo "next run started"; else echo "could not start the next run"; exit 1; fi
