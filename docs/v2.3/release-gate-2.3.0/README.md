# v2.3.0 release-gate architecture — proposals only (owner ruling 2026-11-30, workstream C)

Nothing here is applied. Both patches apply cleanly to this branch and change no product code.

| File | What it is |
|---|---|
| `FACTS.md` | Why the gates are red: legacy F5 0/995 by construction, `mutation.py --check` 125 lines by mechanism, the four `transitions.py` targets, every gate a `v2.3.0` tag meets |
| `OPTION-A-DESIGN.md`, `OPTION-A.patch` | A target-level v2.3.0 mutation qualification policy (v5), fail-closed until an owner ledger entry exists |
| `OPTION-B-DESIGN.md`, `OPTION-B.patch` | A minimal engine cut-over that lets the gates read admissible round-v2.3 entries (repaired) |
| `OPTION-*-ATTACK-RECHECK.md` | The last independent authenticity re-attack of each option: both FAIL (A: blocker L2m; B: replay/delete after the pin, unbound pin) |
| `COMPARISON.md` | The judgement: neither patch is adoptable as delivered; recommended order = non-mutation fixes, measure the 100 stale/unmeasured targets, then Option A with L2m repaired and re-attacked, signed last at the frozen RC; Option B deferred |
| `RELEASE-PROCEDURE-CHECK.md` | The v2.3.0 release procedure, Q0, RC freeze, CI matrix and sealing requirements against this branch |

The gate numbers were measured at `04706084`. Since then this branch added the batch-2 entries and 36 audit rows;
`mutation.py --check` is 116 lines at `bb6b2651`.
