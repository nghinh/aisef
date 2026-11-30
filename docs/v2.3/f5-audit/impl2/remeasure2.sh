#!/bin/bash
# Registry batch 2 (owner ruling 2026-11-30, workstream B): re-measure exactly ::_watch and ::RELEASES with the engine's
# own --run-affected on the clean committed integration tree. Hard cap 4.5 aggregate worker-hours including the
# diagnostics already spent ($1 = seconds spent before this run; $2, $3 = new kill-file seconds for RELEASES, _watch).
SC="$(cd "$(dirname "$0")/../.." && pwd)"; D="$SC/fsreck/impl2"
IW="${MW:?MW = the clean measurement clone}"; TGTS="${TGTS:?TGTS = comma-separated targets}"; TAG="${TAG:?TAG = run label}"
ORDER="${ORDER:-}"   # optional: a committed execution-order table (path relative to the clone)
LOG="$D/$TAG.log"; V23=closure-evidence/v2/v2.3/MUTATION.json
SPENT="${1:?seconds already spent}"; CAP=$(python3 -c "print(int(4.5*3600 - float('$SPENT')))")
cd "$IW" || exit 9
GUARDED_PATH=$(cat "$SC/guarded_path.txt")
if PATH="$GUARDED_PATH" command -v opencode >/dev/null 2>&1; then echo "ABORT: opencode reachable on the guarded PATH"; exit 8; fi
if [ -n "$(git status --porcelain)" ]; then echo "ABORT: working tree not clean"; git status --porcelain; exit 2; fi
echo "HEAD $(git rev-parse HEAD)"
START=$(date +%s); echo "START $START $(date '+%F %T') spent_before=$SPENT cap_for_run=$CAP"
PATH="$GUARDED_PATH" PYTHONPATH="$IW" python3 -P validation/v2/mutation.py --run-affected \
    ${ORDER:+--order "$ORDER"} $(echo "$TGTS" | tr ',' ' ') > "$LOG" 2>&1 &
PID=$!; echo "RUNNER_PID $PID"
nohup python3 -P "$D/budget_monitor2.py" "$PID" "$START" "$SPENT" "${2:-5}" "${3:-2}" "$TGTS" "$IW" > "$D/$TAG.monitor.out" 2>&1 &
( sleep "$CAP"; if kill -0 $PID 2>/dev/null; then echo "BUDGET_EXHAUSTED at $CAP s — stopping the runner"; kill -TERM $PID; sleep 20; kill -KILL $PID 2>/dev/null; fi ) &
WD=$!
wait $PID; RC=$?
kill $WD 2>/dev/null
END=$(date +%s); echo "END $END $(date '+%F %T') rc=$RC wall_s=$((END-START))"
echo "leftover aisef-mut processes: $(pgrep -fl 'aisef-mut-' | grep -c 'aisef-mut-')"
echo REMEASURE2_DONE
