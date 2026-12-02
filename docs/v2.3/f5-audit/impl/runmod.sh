#!/bin/zsh
# run one test module in the integ worktree under the hermetic env used by the pilots (no opencode/claude on PATH)
# usage: runmod.sh <basename.py> <outfile>
cd <SCRATCH>/wt/integ-pe8-batch1
R=$(mktemp -d <SCRATCH>/fsreck/env.XXXXXX); mkdir -p $R/home $R/tmp
env -i PATH="<SCRATCH>/fsreck/venv/bin:$(cat <SCRATCH>/guarded_path.txt)" LANG=en_US.UTF-8 USER=$USER LOGNAME=$LOGNAME HOME=$R/home TMPDIR=$R/tmp \
  XDG_CACHE_HOME=$R/tmp XDG_CONFIG_HOME=$R/tmp XDG_DATA_HOME=$R/tmp XDG_STATE_HOME=$R/tmp \
  python -P validation/v2/owned_run.py -- python -m unittest discover -s tests -p "$1" -v > "$2" 2>&1
rc=$?; rm -rf $R; echo "rc=$rc" >> "$2"; exit $rc
