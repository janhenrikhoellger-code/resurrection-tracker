#!/usr/bin/env bash
# Backup for GitHub's schedule, which does not always fire: start the next run 3 hours after this one started.
# Stops by itself as soon as the schedule works (a scheduled run in the last 4 hours).
# To stop everything: disable the workflow under Actions.
set -euo pipefail
WF="${WORKFLOW_FILE:-scan.yml}"
api() { gh api "repos/$GITHUB_REPOSITORY/$1"; }
now=$(date -u +%s)
last_sched=$(api "actions/workflows/$WF/runs?event=schedule&per_page=1" --jq '.workflow_runs[0].created_at // empty')
if [ -n "$last_sched" ] && [ $(( now - $(date -u -d "$last_sched" +%s) )) -lt 14400 ]; then
  echo "schedule works, no backup run needed"; exit 0
fi
started=$(api "actions/runs/$GITHUB_RUN_ID" --jq '.run_started_at')
wait=$(( $(date -u -d "$started" +%s) + 10800 - now ))
[ "$wait" -gt 0 ] && { echo "next run in $(( wait / 60 )) min"; sleep "$wait"; }
pending=$(api "actions/workflows/$WF/runs?status=queued&per_page=1" --jq '.total_count')
if [ "$pending" != "0" ]; then echo "a run is already queued"; exit 0; fi
gh workflow run "$WF" --ref "${GITHUB_REF_NAME:-main}" -R "$GITHUB_REPOSITORY" && echo "next run started"
