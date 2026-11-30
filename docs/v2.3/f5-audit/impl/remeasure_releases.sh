#!/bin/bash
# Authorized RELEASES remeasurement (owner authorization 2026-11-30 §4): ONE target, the engine's own
# --run-affected on the clean committed integ tree — the procedure of f5_remeasure_transitions.sh —
# with a hard 4 worker-hour cap. PATH has no opencode. Nothing is committed here.
IW=/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/wt/integ-pe8-batch1
LOG=/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/impl/remeasure.log
V23=closure-evidence/v2/v2.3/MUTATION.json
TGT="aisef2/app/bundle_cli.py::RELEASES"
CAP=14400
cd "$IW" || exit 9
GUARDED_PATH=$(cat /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/guarded_path.txt)
if PATH="$GUARDED_PATH" command -v opencode >/dev/null 2>&1; then echo "ABORT: opencode reachable on the guarded PATH"; exit 8; fi
if [ -n "$(git status --porcelain)" ]; then echo "ABORT: working tree not clean"; git status --porcelain; exit 2; fi
git checkout HEAD -- "$V23"
echo "HEAD $(git rev-parse HEAD)"
START=$(date +%s); echo "START $START $(date '+%F %T')"
PATH="$GUARDED_PATH" PYTHONPATH="$IW" python3 -P validation/v2/mutation.py --run-affected "$TGT" > "$LOG" 2>&1 &
PID=$!; echo "RUNNER_PID $PID"
( sleep $CAP; if kill -0 $PID 2>/dev/null; then echo "BUDGET_EXHAUSTED at $CAP s — stopping the runner"; kill -TERM $PID; sleep 20; kill -KILL $PID 2>/dev/null; fi ) &
WD=$!
wait $PID; RC=$?
kill $WD 2>/dev/null
END=$(date +%s); echo "END $END $(date '+%F %T') rc=$RC wall_s=$((END-START))"
echo "leftover aisef-mut processes: $(pgrep -fl 'aisef-mut-' | wc -l | tr -d ' ')"
echo REMEASURE_DONE
