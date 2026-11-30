#!/bin/zsh
# run one test module in the integ worktree under the hermetic env used by the pilots (no opencode/claude on PATH)
# usage: runmod.sh <basename.py> <outfile>
cd /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/wt/integ-pe8-batch1
R=$(mktemp -d /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/env.XXXXXX); mkdir -p $R/home $R/tmp
env -i PATH="/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/venv/bin:$(cat /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/guarded_path.txt)" LANG=en_US.UTF-8 USER=$USER LOGNAME=$LOGNAME HOME=$R/home TMPDIR=$R/tmp \
  XDG_CACHE_HOME=$R/tmp XDG_CONFIG_HOME=$R/tmp XDG_DATA_HOME=$R/tmp XDG_STATE_HOME=$R/tmp \
  python -P validation/v2/owned_run.py -- python -m unittest discover -s tests -p "$1" -v > "$2" 2>&1
rc=$?; rm -rf $R; echo "rc=$rc" >> "$2"; exit $rc
