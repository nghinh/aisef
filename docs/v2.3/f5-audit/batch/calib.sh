#!/bin/zsh
# §5 minimum controlled experiment: engine's own calibration-basis classify (read-only), throwaway clone
cd /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/prefwt
export PATH="/private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/venv/bin:$(cat /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/../guarded_path.txt)" HOME=/tmp LANG=en_US.UTF-8 TMPDIR=/tmp
git checkout -q d17a901ff5891d3c594f272fbb00ded983d94683
echo "C0 start $(date +%s)"
python3 -P validation/v23/impact.py --classify --base d17a901ff5891d3c594f272fbb00ded983d94683 --head d17a901ff5891d3c594f272fbb00ded983d94683 --json /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/calib_C0.json > /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/calib_C0.txt 2>&1; echo "C0 rc=$? end $(date +%s)"
git checkout -q 9dcb5862bc3693c46134e464518290f19d7c0b4d
echo "C3 start $(date +%s)"
python3 -P validation/v23/impact.py --classify --base d17a901ff5891d3c594f272fbb00ded983d94683 --head 9dcb5862bc3693c46134e464518290f19d7c0b4d --json /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/calib_C3.json > /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/calib_C3.txt 2>&1; echo "C3 rc=$? end $(date +%s)"
echo CALIB_DONE
