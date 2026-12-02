#!/bin/zsh
for m in test_v23_execution_order_rule2.py test_no_dual_authority.py test_old_path_audit.py test_pe8_cr8_compat.py test_v21_migrate_semantics.py test_v21_bundle_tools.py test_v21_identity.py test_v21_review.py test_v21_continue_usage.py test_v21_continue_integrity.py test_v23_releases_closure_control.py; do
  <SCRATCH>/fsreck/impl/runmod.sh $m <SCRATCH>/fsreck/impl/reg_${m%.py}.txt
  echo "$m rc=$? $(grep -E '^Ran |^OK|^FAILED' <SCRATCH>/fsreck/impl/reg_${m%.py}.txt | tr '\n' ' ')"
done
echo REGRESS_DONE
