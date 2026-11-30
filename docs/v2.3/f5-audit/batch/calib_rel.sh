#!/bin/zsh
cd <SCRATCH>/fsreck/prefwt
export PATH="<SCRATCH>/fsreck/venv/bin:$(cat <SCRATCH>/fsreck/../guarded_path.txt)" HOME=/tmp LANG=en_US.UTF-8 TMPDIR=/tmp
git checkout -q d17a901ff5891d3c594f272fbb00ded983d94683
python3 -P validation/v23/impact.py --classify --head d17a901ff5891d3c594f272fbb00ded983d94683 --json <SCRATCH>/fsreck/calib_REL.json > <SCRATCH>/fsreck/calib_REL.txt 2>&1; echo "REL rc=$?"
echo CALIB_REL_DONE
