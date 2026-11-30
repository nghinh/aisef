#!/bin/zsh
for m in test_v23_execution_order_rule2.py test_no_dual_authority.py test_old_path_audit.py test_pe8_cr8_compat.py test_v21_migrate_semantics.py test_v21_bundle_tools.py test_v21_identity.py test_v21_review.py test_v21_continue_usage.py test_v21_continue_integrity.py test_v23_releases_closure_control.py; do
  /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/impl/runmod.sh $m /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/impl/reg_${m%.py}.txt
  echo "$m rc=$? $(grep -E '^Ran |^OK|^FAILED' /private/tmp/claude-501/-Users-nghinh-Downloads-projects-ai-sdlc/845c9f11-719f-4f92-a0ed-4f4a07d6e27b/scratchpad/fsreck/impl/reg_${m%.py}.txt | tr '\n' ' ')"
done
echo REGRESS_DONE
