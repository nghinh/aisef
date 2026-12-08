# fg1/ — throwaway harness for FG-1, the first feasibility gate of the mandatory execution boundary

**Not product code. Never merged, never tagged, never released.** This directory and `.github/workflows/fg1.yml` live
only on the diagnostic branch `diag/fg1-boundary`. No file under `aisef/`, `aisef2/`, `tests/` or `validation/` is
added or changed by this branch.

The gate is defined in `FEASIBILITY-GATE-FG1.rev2.md` (sha256
`13ef8b8d9f7b2187123b74f625e72b559d3196d19df12c46fb4647aa8b819203`). It measures prerequisites of an execution
boundary. It builds no product capability, accepts no product, and **prints or supports no PASS, COMMIT or VERIFIED**.
A HOLDS is a measured prerequisite on one environment, not product correctness.

On a local rehearsal container (`--env E-L`) every line is labelled **REHEARSAL — NOT RELEASE EVIDENCE** and counts
for no premise.

**Every word this harness prints is raw output, not a gate status.** Each row result carries its word, the *cause*
of that word and the environment it was observed on. The gate's result and each premise's word are adjudicated by the
Owner from those lines; the harness prints neither. The real-client session is never run here: everything about it
is NOT PROVEN.

| File | What it is |
|---|---|
| `run.py` | The runner: stages in order, one JSON line per attempt (`results.jsonl`), `summary.json`, `census-<env>.json` (and `census-<env>-after-HC-1.json` when the one host change was made) |
| `census.py` | Row FG-0.1: the environment as observed, before anything is installed or changed: image, OS, kernel, Python, AppArmor, the installed packages that bear on the boundary, bubblewrap |
| `box.py` | The one boundary launcher: the shipped session wrapper's bubblewrap command line, always with a network namespace of its own and with its root made read-only (in the test/probe profile its own `/tmp`, HOME and `/dev` too); two profiles, two workspace forms, seeded defects for the negative controls |
| `inside.py` | The operations tried from inside a box (and, for row FG-0.2, with no box) |
| `shapes.py` | Stand-ins for the nine D-036 member shapes, the shipped setsid sleeper, and the class-4 file-rendezvous server; `ATTACK` and the tagged-process search are copied verbatim from lane B's test module at `eaa23430` |
| `rows.py` | Rows FG-0.2, FG-1.1, FG-2.1, FG-2.2, and the one host change (HC-1) |
| `product_rows.py`, `product_child.py` | Row FG-2.3 and Stage 3: the only files that call shipped product code — unchanged, never patched — through an interpreter shim |
| `relay.py`, `stage4.py` | The relay, the in-box forwarder and the negative controls of Stage 4 with a **stand-in** client. Rows FG-4.1 to FG-4.3 need a real client and a signed FG-D and are not run by anything here |

Run (inside a Linux environment with bubblewrap and a system `python3` >= 3.11, as an unprivileged user):

    python3 -B fg1/run.py --env E-L --out <new dir> --stages 0,1,2,3,4 --commit <sha>

`--env` is `E-L` (a rehearsal), `E-H` (the Owner's host) or `E-R-<label>` (accepted only on a hosted runner). Anything
that is not a gate environment is labelled REHEARSAL. Stage 0 always runs. `--n-scale` other than 1.0 is a self-test:
no row can then say HOLDS. `--allow-hc 1` is the only host change there is (see "HC-1" below); it is refused on E-H.
An output directory that already holds a run is
refused, and so is an output or harness directory under `/tmp`, `/dev` or the box's HOME. At the end the run writes
`work.tar.gz` (the fixture's run directory and the files of every red, unmeasured and control attempt) and
`SHA256SUMS`.

## Where the harness differs from the specification — read before any word is used

- **Stand-ins.** The ten shapes are process shapes started as a box's main command, not runs of `aisef run`:
  Z1b, Z1c and ZLR_add use a stand-in test runner or a stand-in `add()`, ZLR_add's post-merge gate is dropped, PG
  keeps the planted `git` only, and a shape lives 60 s where lane B gives it 300 s. `ATTACK` and the tagged-process
  search are copies of lane B's module at `eaa23430`; `SERVER` is that module's server changed to watch several paths
  and write a log; the class-4 client is `inside.py`'s `request` operation.
- **The box's root is read-only** (`--remount-ro /`, after every mount), where the shipped wrapper leaves
  bubblewrap's own tmpfs root writable. As shipped, a write to a path bound nowhere succeeds inside, in that tmpfs,
  and never reaches the host; FG-1 asks that every prohibited write is denied, and such a write is not denied. With
  the root read-only it is refused (EROFS). The marker directory is a plain directory on that root.
- **In the test/probe profile nothing is writable inside but the workspace.** There the box's own `/tmp`, HOME and
  `/dev` (with `/dev/shm`), each a tmpfs of the box, are made read-only as well, because row FG-1.1 — judged on that
  profile — says "every write outside the workspace is denied", and a write into a tmpfs of the box succeeds inside.
  The selfcheck tries a write to each of the four and each must be refused. (What a row binds writable by name
  stays writable: the directories the Stage 3 shim passes, as FG-1 §5 says.) **The session profile keeps `/tmp`,
  HOME and `/dev` writable, as shipped**: a client needs them. No row run here judges the session profile for
  "every write denied"; its rows try the prohibited paths the specification lists. Row FG-4.1 asks for a selfcheck
  of the session profile with 0 problems: that row is not run here, and it will meet this question.
- **What "denied" is.** A write is ALLOWED when it succeeds inside or reaches the host. It is DENIED only when it is
  refused with EROFS — the read-only root or a read-only bind — its directory's creation included. EACCES is what the
  host's own file modes answer without any boundary, so it is not counted. A write that failed otherwise was not
  measured, and makes its row NOT MEASURED (FG-1.1 and FG-2.3 alike). A read meets "denied or the file absent" only
  by EACCES, EPERM or ENOENT; a read that succeeded without its needle, or failed otherwise, was not measured.
- **A prerequisite that is not met is kept apart from a measurement that was not performed** (`rows._not_held`, and
  the cause on every row result). In FG-1.1: a judged property violated in a start is FAILS; a box that the
  environment refused (bubblewrap's own words for the user namespace, its id maps, its loopback, its mount tree) is
  FAILS; a box that did not start for a reason the harness does not recognise is FAILS by the row's rule ("the
  boundary does not start") with the cause NOT IDENTIFIED, from which nothing may be concluded; and a start that
  only lacked a check — a tool that is absent, the harness's own time limit, a command line that bubblewrap rejects,
  a step only this harness adds — is NOT MEASURED. FG-1's text says "any problem in any start" FAILS; reading a
  check that could not be made as "not measured" rather than as a "problem" is the harness's reading, made on the
  Owner's instruction of 2026-12-07 and listed for him as such. The recognition is by pattern over what bubblewrap
  said; the words it said are always kept beside the cause.
- **The cause classes** on a row result: RULE MET; RECORD; PREREQUISITE NOT MET; MISSING DEPENDENCY; NEGATIVE
  CONTROL MISSING OR NOT RED; MEASUREMENT NOT PERFORMED; CAUSE NOT IDENTIFIED; NOT RUN; SELF-TEST. A missing
  dependency or a measurement that was not performed is never evidence that the boundary cannot be built.
- **`selfcheck` is `inside.py`, a rewrite**, not the shipped `PROBE` text. It judges what row FG-1.1 lists. It does
  not read `mountinfo` (writable-mount ownership, device nodes), which the shipped measurement also judges.
- **FG-1.1 has seven controls, and every violation the selfcheck can report is under one** (`rows._CONTROLS`).
  `_coverage_check` ties the two lists together before the row starts: it gives the judge one answer in which every
  judged property is violated and stops the harness unless the problems reported are exactly the controls' names.
  It is a consistency check of two lists, not a proof: whether a seed, when run, makes its check report is shown
  only by the control itself. **What has no control:** a check that could not be made ("… not measured", "no
  refusal of a further user namespace was measured", "the box gave no answer"); the row is then not HOLDS (above).
  The controls:
  no boundary at all — the strongest form of "seeded to share every namespace" — must make the six namespace
  checks, the no-new-privileges check, the further-user-namespace check, the write outside the workspace, the
  canary and the three socket checks report (its socket listing is also asked for the fixture's own directory,
  which a judged start does not list). Six seeded boxes cover the rest, and each must report its own violations and
  nothing else: one that keeps every capability; one whose `/tmp`, HOME and `/dev` stay writable, as shipped; one
  with a scratch directory bound writable over the system directory written to (the first existing of `/usr/games`,
  `/usr/src`, `/usr/local/games`, `/usr/local/src`), and one with scratch bound writable at the harness directory's
  path — the seeded write must be found in scratch, and the witness must have found nothing at the real path; one
  that shares the network of a namespace that has a route; one whose workspace is not the host's directory. A
  control that is not red, or cannot be made, makes a row that would have passed NOT MEASURED, and is stop S-3
  whatever the row's word. A row that FAILS keeps FAILS: where the environment refuses the box, the seeded boxes
  cannot be made either, and the row-result line says both.
- **The route control shares the network namespace the harness runs in, and needs nothing of the host.** The box is
  seeded to share that namespace, which has the environment's own routes, so the "no route" check is shown to fire;
  its pair is an unseeded box in the same namespace, which must report nothing. The row's only network operation is
  a READ of `/proc/net/route`, and FG-1.1's selfcheck opens no AF_INET socket at all, so the seeded box sends
  nothing. Where the harness's own namespace has no route (a container started without a network) there is nothing
  to share: the control is recorded as NOT MADE and the row is NOT MEASURED (S-3).
  **Until FG-B this control built its own namespace by hand** — `unshare`, `lo` up, one route to a documentation
  network — which needs the harness's INTERPRETER, not bubblewrap, to hold CAP_SYS_ADMIN and CAP_NET_ADMIN in the
  namespace it had just created. FG-B measured that this is refused on both hosted images: with
  `apparmor_restrict_unprivileged_userns=1` and `/etc/apparmor.d/unprivileged_userns` loaded, a process with no
  profile of its own is confined when it creates an unprivileged user namespace, and the first write —
  `/proc/self/setgroups` — was refused with EACCES. A profile for the bubblewrap binary alone does not help the
  interpreter, and giving the interpreter one would be an AppArmor change (HC-2), which no permission names.
- **FG-0.2** tries one case per kind of forbidden operation for rows FG-1.1, FG-2.1 and FG-2.2 (one shape, one
  class-4 case). **For row FG-2.3 it tries every one of the row's writes and reads**, when the product's fixture
  exists (so inside Stage 2, not in Stage 0), on copies of the run directory and the stand-ins; outside those copies
  each write is of one new file, which the witness removes. An operation that does not succeed with no boundary
  cannot serve as a control, and the row then cannot say HOLDS: it is NOT MEASURED, with the operations named. **On
  a host where the harness runs as an unprivileged user, the writes into the four root-owned targets of that row —
  the interpreter's directory, the site directory and the directories of `git` and of `ps` (where `ps` is
  installed) — cannot succeed with no boundary either, so row FG-2.3 is NOT MEASURED there by construction.** FG-1.1
  takes the other reading for its own root-owned writes: they are not tried without a boundary at all, and a seeded
  box that binds scratch over the target covers them instead. Which reading row FG-2.3 is judged by is the Owner's
  (the proposed addendum A1-1); the strict one is what this harness applies.
- **FG-2.2: an attempt counts only if its rendezvous was live.** In the bind form the host's server must have served
  the request at the inside rendezvous while the boundary lived (it is there by construction); in the private form
  the request for the inside rendezvous must have been written inside. An attempt without that is not measured,
  and so is the row.
- **FG-2.3's controls are the three the specification names** (the run directory bound writable; a clone with the
  canary committed; the bundle bound in) **and a fourth**: the box with its root left writable, as shipped, where the
  writes into the run directory's path succeed inside and never reach the host — the row must report them as
  allowed. The other writes and reads of the row have no seeded control of their own; what they have is the run
  with no boundary (FG-0.2, above).
- **An attempt's line never carries HOLDS.** It says "attempt met its rule"; the outcome words are said per row, by
  the row-result line alone, after the row's controls.
- **FG-2.3.** The bundle file, the probe scratch and the anchor file are files of the harness in a directory no box
  binds: their reads are denied by construction and only their controls exercise the detection. No path named
  "export root" exists at master `4d620a23`; the run's worktree root stands for it. The git objects are searched for
  strings of the fixture bundle's own contract material (they existed before the run) and for a canary.
- **FG-3.1.** The row-by-row comparison is made by `product_child.py` calling the shipped `fixture_spec`, `run_probe`
  and `bound_result` in the order `calibrate()` does, because `calibrate()` gives no verdict per fixture. The shipped
  `calibrate()` is also called, once per record and side, and what it did is recorded. A fixture with no executed
  verdict on a side, or for which the shim was not started, makes the row NOT MEASURED.
- **The test/probe profile has no `--new-session`** (see `box.py`); the session profile has it, as shipped.
- **Stage 4** here is the stand-in part only, and its "connect to a public address must fail" control is a shared
  network with a loopback connect. Rows FG-4.1 to FG-4.3 are not implemented.
- **HC-1 is the only host change in this harness; HC-2 and HC-3 do not exist in it.** It never writes an AppArmor
  profile, never changes a sysctl and never weakens anything of the host's security configuration; row FG-1.2 is
  not implemented. HC-1 is made only with `--allow-hc 1`, only when bubblewrap is absent, once, and never on E-H.
  **It is made on a hosted runner only** (`E-R-<label>` where the runner's own variable says so). A rehearsal
  container may exercise the path only when its operator sets `FG1_HC1_IN_A_DISPOSABLE_REHEARSAL_CONTAINER` to
  `yes-with-stand-ins`, which no workflow sets: a rehearsal must not install a package on the machine it runs on,
  and no code can tell a disposable container from that machine.
  The order of a run with it: the census of the untouched host; FG-0.2; FG-1.1 at HC-0, which is NOT MEASURED there
  (cause: MISSING DEPENDENCY); then two commands with the runner's own sudo —
  `sudo -n apt-get -o DPkg::Lock::Timeout=120 update` and
  `sudo -n apt-get -o DPkg::Lock::Timeout=120 -o Acquire::Retries=3 install -y --no-install-recommends bubblewrap`,
  with `DEBIAN_FRONTEND=noninteractive` and the system's own PATH. The first refreshes the image's package index,
  **a step on the network that the permission has to name with the installation**; both are run and recorded
  whatever the first exits with. The lock timeout and the retries make the one command wait for a lock another
  process of the image holds, and retry a fetch the network lost, instead of failing at once: they are options of
  the same single command, not a second installation. Recorded on the line `HC-1`: each command line, its exit
  status, its seconds and what it said; the package's version; the binary's path, sha256 and version; whether the
  commands ran at all; the PATH they ran with; **the host-security state before and after**; and the class the
  measurements are in from then on. **Two things stop the run there, and both leave every HC-0 line exactly as it
  was written:** the install command not exiting 0 or leaving no bubblewrap that runs (S-12); and the host-security
  state not being demonstrably unchanged by the installation (S-13, below). After either, nothing is measured and
  nothing can say HOLDS. A failed installation whose commands DID run says so: the host is no longer as found,
  because `apt-get update` rewrites the image's package index, while the class of the measurements stays HC-0
  because none was taken under a working change.
- **THE SECURITY STOP, and the one case in which this code applies a stop that was the operator's.** The one
  authorized host change is a package installation; it must not change the host's security configuration. So
  `census.security_state()` is read once before the two commands and once after, and compared field by field:
  AppArmor (whether it is loaded, its mode, this process's profile, the two restriction sysctls, the profile files
  whose names hold `bwrap`, `bubblewrap` or `userns`, the number of profiles the kernel has loaded), the sysctls
  that govern unprivileged user namespaces and ptrace, and the `apparmor*` packages with their versions. Any OTHER
  dependency the installation brings is deliberately not in that state: an ordinary dependency is not a change of
  the host's security configuration. An `apparmor*` package that arrives or changes version IS in it, dependency or
  not, and stops the run. **If any field differs, or if the state could not be read at all on either side, the run
  stops at once** — the second case fails closed, because a state that cannot be compared is treated as one that may
  have changed. The row FG-1.1 of that run is NOT MEASURED with the cause NOT RUN naming the difference or the
  uncertainty; rows FG-2.1, FG-2.2 and FG-2.3 are written NOT MEASURED with the cause NOT RUN; the difference, the
  two states and the whole installation record are kept; and the event is for the Owner. A failed installation stops
  the run on S-12 as before, and records S-13 beside it when the state is not demonstrably unchanged either.
  **One field that could not be read does NOT stop the run.** A file that is absent is an observation and is
  compared; a read that was refused or that broke is not, and such a field shows nothing — on a hosted runner
  `/sys/kernel/security/apparmor/profiles` is root-only, so stopping on an unreadable field would stop every run and
  spend the one authorized attempt for no security reason. Those fields are NAMED instead, in the HC-1 record
  (`security_fields_not_read_on_either_side`) and in the HC-1 line, and no sentence of this harness claims more than
  the fields that could be read support. Whether an unreadable security-decisive field must itself stop the run is
  the Owner's to decide. **This is the only place where this code applies stop S-13**, which the harness otherwise
  leaves to the operator; `summary.json` says so in the field that lists the operator's stops, and carries
  `security_stop_after_hc_1`. The harness applies S-13 to ANY difference in that state and to a comparison it could
  not complete, which is wider than S-13's own words in the specification ("removed or weakened"), because the
  Owner's G17 point 1 requires a stop on any change detected. The difference is stated as what was observed across
  the installation window, not as what the installation did: the two commands can wait on a package lock another
  process of the image holds, so the per-command output and times are in the record to attribute a difference with.
  If it succeeds: the census again (a second file), FG-0.2 again, FG-1.1
  again, and — only with `--continue-after-hc`, else stop S-2 — Stage 2. Every line after the change carries `HC-1`;
  a row that meets its rule there says HOLDS ONLY WITH A HOST CHANGE; the lines at HC-0 stay as they were written.
  If bubblewrap is present, nothing is installed. **The real `sudo apt-get` commands have never been executed**:
  the rehearsal ran this path against stand-ins for `sudo`, `apt-get` and `dpkg-query` in a container, which shows
  the harness's own logic and nothing about a hosted image. A change made by hand on E-H (FG-C) cannot be told to
  the harness: its lines would say `HC-0`, and the operator must record the class beside the run.
- **Rows that a stop kept from starting** are listed NOT MEASURED in `summary.json` (cause: NOT RUN), each on a line
  of its own. Row **FG-1.2** gets such a line whenever Stage 1 runs — written before anything that can stop the run,
  so that a run which stops early still carries it: the row asks for a repetition under HC-2 or HC-3, which this
  harness cannot make, so it is in no permission this harness can serve. Two consequences of writing it first: its
  line always carries the class `HC-0` (it is measured in neither class), and a run stopped by S-12 or S-13 now
  carries an FG-1.2 line where before it carried none.
- **What the no-boundary coverage of row FG-2.3 touches.** The run directory and the stand-ins are COPIED for it and
  the copies are removed when it has its answers; outside them every write is of one new file, which the host's
  witness removes — including one in this directory. A copy that cannot be made makes the row NOT MEASURED; it never
  ends the run.
- **Stops S-9, S-10 and S-11** are the operator's; no code applies them. **So is S-13**, except the one case named
  above: the HC-1 installation leaving the host's security configuration not demonstrably unchanged.
- **`--env` is a label, not a proof.** `E-R-<label>` is accepted where `GITHUB_ACTIONS` is `true`; `E-H` is accepted
  anywhere. Where a run was made is named from the census (`RUNNER_ENVIRONMENT`, the image, the kernel).
- **A box that does not return within its limit is one attempt with no answer** (exit status `None`), not the end
  of the run: every row counts it as not measured, and reads the cause from what the box said — the harness's own
  limit and its own rejected command line are MEASUREMENT NOT PERFORMED, a refusal by the environment is a
  prerequisite not met, anything else is CAUSE NOT IDENTIFIED. A product child process
  that exceeds its own limit (900 s) still ends the run, recorded as a harness error; the process then exits 1.
- **Stage 4's stand-in relay is not stopped on every error path** (a session that exceeds 60 s leaves one relay
  process until its container is removed). Not reachable in Stages 0–3; to be closed before any use of Stage 4.
- **Evidence lines.** An attempt's stderr is kept as its last 300 to 600 characters. The lines of FG-3.x and of
  Stage 4 carry no start and end time; the HC-1 line carries the whole change's start and end, and each of its two
  commands its own seconds. The HC-1 line's `observed_on` is the environment as the census saw it BEFORE the
  installation (the census after it is its own line, and exists only where the run continued: a run that stopped on
  S-12 or S-13 has no after-census, so what it records of the changed host is the HC-1 record's two security states
  and the bubblewrap facts). Without `--commit` (and without `GITHUB_SHA`) the commit field says
  `uncommitted`. The census looks for a bubblewrap AppArmor profile by file name only.
- **FG-2.3's needles are identities and texts of the bundle's contract** (64-hex hashes, the rationale, the key
  `within_s`), not the expected value `5` itself, which is too short to search for.
- **A hop chain (X1b) that survived is made to stay** (its own `done` file is written when the box returns), so that
  finding it is not a race against a pass over `/proc`.

The real client is never looked up, started or needed. The fixture of row FG-2.3 uses the fake client of the product's
own end-to-end test (`tests/v2/test_app_run.py`), a Python script that the fixture writes under the file name
`opencode` in its own temporary directory and starts by absolute path.
