#!/usr/bin/env bash
# clear_state.sh — wipe all intermediate/output files from a Cashtrack pipeline run.
# Safe to re-run; never deletes scripts, skills, or persistent history.
#
# Usage:
#   ./clear_state.sh              # clear today's date-stamped files + legacy intermediates
#   ./clear_state.sh --all-dates  # also clear all other date-stamped files
#   ./clear_state.sh --history    # also reset search_performance_history.jsonl

set -euo pipefail

BASE="/data/.openclaw/workspace/cashtrack"
ALL_DATES=false
CLEAR_HISTORY=false

for arg in "$@"; do
  case "$arg" in
    --all-dates) ALL_DATES=true ;;
    --history)   CLEAR_HISTORY=true ;;
  esac
done

DATE=$(date +%Y%m%d)
removed=0

remove() {
  local f="$1"
  if [ -f "$f" ]; then
    rm -f "$f"
    echo "  removed: $(basename "$f")"
    ((removed++)) || true
  fi
}

echo "=== Cashtrack state clear ($(date '+%Y-%m-%d %H:%M:%S')) ==="

# --- Today's date-stamped pipeline outputs ---
echo "-- Today's outputs ($DATE) --"
remove "$BASE/pipeline_output_${DATE}.json"
remove "$BASE/discovery_candidates_${DATE}.jsonl"
remove "$BASE/context_news_${DATE}.json"
remove "$BASE/leads_cashtrack_${DATE}.csv"
remove "$BASE/summary_${DATE}.txt"

# --- All other date-stamped files (--all-dates) ---
if [ "$ALL_DATES" = true ]; then
  echo "-- All date-stamped files --"
  for f in "$BASE"/pipeline_output_*.json \
            "$BASE"/discovery_candidates_*.jsonl \
            "$BASE"/context_news_*.json \
            "$BASE"/leads_cashtrack_*.csv \
            "$BASE"/summary_*.txt; do
    [ -f "$f" ] && remove "$f"
  done
fi

# --- Legacy intermediate files (pre-script-first architecture) ---
echo "-- Legacy intermediates --"
remove "$BASE/maps_results.json"
remove "$BASE/dores_news.json"
remove "$BASE/enriched_results.json"
remove "$BASE/research.md"
remove "$BASE/history_keys.tmp"
# Keep search_rotation_state.json so daily search rotation keeps advancing.

# --- Search performance history (opt-in only) ---
if [ "$CLEAR_HISTORY" = true ]; then
  echo "-- Performance history --"
  remove "$BASE/search_performance_history.jsonl"
fi

echo ""
echo "Done — $removed file(s) removed."
