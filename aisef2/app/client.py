"""The client: one OpenCode session at a time, inside the kernel's owned process range, on the fixed route, with a built
environment, under the run's budget and a per-session turn cap. A session with any of those unbound is refused before
the client is looked up (V2.0 release charter §6).

The budget keeps no counter of its own: what was spent is re-derived, each time it is asked, from the evidence — the
preflight's accounting, the journal's provider/request events and the session streams (one file each). A provider
request is one session the run starts or one request of the preflight; a turn is a finished step; input counts prompt
and cached tokens together, output counts completion and reasoning tokens together, as the client reports them.
Anything that cannot be accounted for ends the run like a reached ceiling."""

from __future__ import annotations

import json
import os
import pathlib
import re
import shutil
import subprocess
import time

from aisef2.app import confine as confinement
from aisef2.app import tripwire
from aisef2.runtime import containment, orphan_scan
from aisef2.runtime.process_range import Proc, ProcessRange, ProcessTableError, RangeEscaped, pid_alive, process_table

POLL_S = 5.0
#: PL-7: a process that left a session's range (setsid) can be caught mid-exit at release(); a session is not refused for
#: one that is gone within this grace. Polled (returns as soon as all are gone), so it only elapses for one that stays
#: alive — a developer process that could still write, which must refuse the session. Nothing is ever signalled here.
ESCAPEE_GRACE_S = 60.0


def _is_gone(pid: int, proc) -> bool:
    """Whether an escapee that left the range is PROVABLY gone — in the parent's PID namespace, at this moment. A
    pid merely absent from a table read that could itself have failed proves nothing (an unreadable `/proc` row is
    not an exit, and neither is a `ps` that exits non-zero — FINDING-WIN-OSKILL-001 H1); a success or an EPERM from the
    existence probe does not prove it gone; a pid back under a different start time was reused, so the escapee is gone.
    When nothing proves it gone it is treated as still alive, and the caller refuses the session. Never signals the
    process: the probe is read-only on both platforms — `os.kill(pid, 0)` on POSIX, an `OpenProcess` limited-query
    handle on Windows, where signal 0 would terminate it (FINDING-WIN-OSKILL-001 H2). This serves the range's teardown
    contract (P4-LIFETIME-SEMANTICS §3); it is not a proof that a sandbox contained it."""
    try:
        present = process_table().get(pid)
    except (ProcessTableError, OSError, UnicodeDecodeError, subprocess.SubprocessError):
        present = None   # a table read that failed (a torn row, or a `ps` that exits non-zero: H1) proves nothing: probe the pid
    if present is not None:
        # same start time (or none to compare on) -> still the escapee; a different one -> the pid was reused -> gone
        return not (proc.created is None or present.created is None or present.created == proc.created)
    # D-036: under the armed controller (a child subreaper) an escapee that ended is ITS zombie until it exits, and
    # `kill(pid, 0)` answers for a zombie. Ended means the whole thread group (one read of its stat: the leader Z or X
    # and one thread or none): a zombie LEADER with a live thread still writes.
    if containment.LINUX and containment.ended(pid):
        return True
    return not pid_alive(pid)   # read-only existence probe; provably absent -> gone, anything else -> conservatively not gone


def _release_session(r: ProcessRange, watch: orphan_scan.Watch | None = None) -> list[int]:
    """release() the session's range. RangeNotEmpty (the range would not empty) propagates — a genuine residual. For
    RangeEscaped (something left the range and was seen alive at release), re-check each named process over
    ESCAPEE_GRACE_S with `_is_gone` (positive confirmation, matched by start time so a reused pid does not count and an
    unreliable read is never taken for an exit): when all are proved gone the session keeps its outcome and the gone
    pids are returned (named on the result, never silent); when one is not proved gone within the grace RangeEscaped is
    re-raised — a structured refusal — and the session is refused (a live developer process could still write). This is
    the range's teardown contract (P4-LIFETIME-SEMANTICS §3), not a wider timeout, not a suppressed leak, and not a
    claim about the sandbox boundary (the confinement is measured separately, app/confine and the S3t/S3c probe).

    `watch` (macOS, which has no child subreaper: `orphan_scan.watch`): once the range is disposed, and again after each
    re-check of the grace, what the session's token or directory still ties to it (`orphan_scan.find`: an escapee
    orphaned to launchd, which release() cannot see) joins what release() named — re-checked the same way, named with
    the rule that found it, never signalled. The host is read after the re-check, so what a named escapee started
    before it went (a successor it handed off to) is seen when that successor is alive at a reading, and the session is
    not kept on the strength of the escapee alone being gone. A hand-off chain whose processes each live a few ms is
    alive at no reading and is not seen (X1b, measured PASS / COMMIT: an open P1 release blocker, Owner ruling
    2026-12-04 B-3). A host that cannot be read there refuses the session (fail closed). None (Linux, Windows): exactly
    as before — a named escapee that starts a successor and exits within the grace is not followed there (a DECLARED
    LIMIT on Linux of this function alone, tests/v2/p4/test_orphan_scan.py).

    S1 (D-036, aisef2/runtime/containment): once all of that is proved gone, the armed controller reads the host for
    anything else of the run still alive — every descendant on Linux, every process carrying the run's mark on macOS,
    whatever its directory, environment or command line, and a successor handed off to while it is alive at a reading
    (a hand-off chain alive at no reading only on Linux, by the controller's zombies it leaves; on macOS not: X1b, the
    open P1 above) — and re-checks it the same way for the same grace: gone, it is named with the rest; alive,
    RangeEscaped. Not armed (an in-process call): nothing more is read, exactly as before."""
    escaped = None
    try:
        r.release()
    except RangeEscaped as e:
        escaped = e
    left = {p.pid: p for p in r.left_the_range()} if escaped is not None else {}
    if escaped is not None and not left:
        raise escaped   # nothing named to re-check: the refusal stands as release() made it
    how: dict[int, str] = {}
    deadline = time.monotonic() + ESCAPEE_GRACE_S
    while True:
        still = {pid: p for pid, p in left.items() if not _is_gone(pid, p)}
        if watch is not None:   # read after the re-check: nothing that was alive when an escapee went is missed
            try:
                found = orphan_scan.find(watch)
            except orphan_scan.Unreadable as e:
                raise RangeEscaped(f"{r.name}: the host could not be read ({e}): a process that left the range and was "
                                   f"orphaned cannot be ruled out" + (f"; {escaped}" if escaped is not None else "")) from None
            for pid, (ppid, group, rule) in found.items():
                if pid not in left:
                    left[pid] = still[pid] = Proc(pid, ppid, group, None)
                    how[pid] = rule
        if not still:   # S1 (D-036): nothing else the run started may be alive now (no-op when not armed)
            return sorted(set(left) | set(containment.settle(r.name, ESCAPEE_GRACE_S, POLL_S, known=left)))
        if time.monotonic() >= deadline:
            named = {pid: how[pid] for pid in sorted(still) if pid in how}
            raise RangeEscaped(f"{r.name}: processes left the range and were not proved gone {ESCAPEE_GRACE_S:g}s "
                               f"after release: {sorted(still)}"
                               + (f"; orphaned, not signalled, identified by: {named}" if named else "")) from None
        time.sleep(POLL_S)
#: what the client's telemetry cannot show (recorded with every account of the budget)
LIMITATION = ("spend is what the client reports per finished step: an HTTP request that finishes no step (a client "
              "retry, a failed request, the one in flight when a stop is issued) is not in the telemetry, and a stop is "
              "issued at the first reading that shows a ceiling reached, so totals can pass a ceiling by the steps "
              "finished since the reading before")


class SessionRefused(Exception):
    """A session that is not fully bound never starts."""


def events(log: pathlib.Path) -> list[dict]:
    """The events a session's stream holds, in order — the one reading of it (the budget's and the usage account's).
    A record of a JSON-lines stream ends at a line feed and nowhere else: U+2028, U+2029 and U+0085 are legal raw
    inside a JSON string (JavaScript's JSON.stringify writes them so), and `str.splitlines()` — like text mode, which
    also makes a carriage return a line end — cut such a record in two, neither half parsed, and the event was lost
    without a word (a model's text, a finished step's tokens). A line that is not a JSON object — the torn last line
    of a stream that was stopped mid-write, a line of the client's own, one nested past the parser's depth (a
    `RecursionError`: a tool call's arguments are the model's) — is no event and is skipped."""
    out = []
    for line in log.read_bytes().decode("utf-8", "replace").split("\n"):
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except (ValueError, RecursionError):
                pass
    return out


def read_session(log: pathlib.Path) -> dict:
    """What a session's event stream says so far: its text, its error, its turns, its tokens, and how many finished
    steps carry no token report."""
    text, error, turns, tokens, blind = [], None, 0, {"input": 0, "output": 0}, 0
    for ev in events(log):
        part = ev.get("part") or {}
        if ev.get("type") == "text":
            text.append(str(part.get("text") or ""))
        elif ev.get("type") == "error":
            info = ev.get("error") or {}
            data = info.get("data") or {}
            error = f"{info.get('name') or 'error'}: {str(data.get('message') or '')[:200]}" + (
                f" (HTTP {data['statusCode']})" if data.get("statusCode") else "")
        elif ev.get("type") == "step_finish":
            turns += 1
            tk = part.get("tokens")
            if not isinstance(tk, dict) or not all(isinstance(tk.get(k), int) for k in ("input", "output")):
                blind += 1
                continue
            cache = tk.get("cache") or {}
            tokens["input"] += tk["input"] + int(cache.get("read") or 0) + int(cache.get("write") or 0)
            tokens["output"] += tk["output"] + int(tk.get("reasoning") or 0)
    return {"error": error, "text": "".join(text), "turns": turns, "tokens": tokens, "steps_without_tokens": blind}


class Budget:
    KEYS = ("provider_requests", "turns", "input_tokens", "output_tokens")

    def __init__(self, limits: dict, base: dict, logs: pathlib.Path, requests=lambda: 0, inherited: dict | None = None,
                 prices: dict | None = None, max_cost: float | None = None) -> None:
        if sorted(limits) != sorted(self.KEYS) or sorted(k for k in base if k in self.KEYS) != sorted(self.KEYS):
            raise ValueError("a budget has the four ceilings, and a base that accounts for each of them")
        self.limits, self.base, self.logs, self.requests = dict(limits), {k: int(base[k]) for k in self.KEYS}, logs, requests
        #: ROADMAP-2.2 C2: the live dollar ceiling and the price table it is computed with. max_cost None (settings gives
        #: none) ⇒ no cost key is added and the ceiling is the four counters, byte for byte — 2.0.0's budget.
        self.prices, self.max_cost = prices, max_cost
        #: V2.1: what the lineage this run continues spent (app/lineage) — continuing never resets a ceiling
        self.inherited = {k: int((inherited or {}).get(k, 0)) for k in self.KEYS}
        #: what the lineage's account lists as unknown and the operator accepted by name: the ceilings are then
        #: enforced against the known part — the account says so (`account`), it is never a total
        self.inherited_unaccounted = [str(u) for u in (inherited or {}).get("unaccounted") or []]
        #: what the lineage's account lists as unread (evidence there that cannot be read, or that the run's own record shows
        #: and is gone): the ceilings are never enforced against the known part of such a lineage — cap - total is a
        #: remaining only when no part is unread; with one, all work stops. The gate refuses before a budget is built (run.execute); one built
        #: anyway reports it unaccounted, as it does a session that finished no step: all work stops
        self.inherited_unread = [str(u) for u in (inherited or {}).get("unread") or []]

    def spend(self, live: pathlib.Path | None = None) -> dict:
        logs = sorted(self.logs.glob("*.jsonl")) if self.logs.is_dir() else []
        seen = {p: read_session(p) for p in logs}
        recorded = int(self.requests())
        unaccounted = [f"{len(logs)} sessions were started but {recorded} provider requests are recorded"] if len(logs) > recorded else []
        unaccounted += [f"the lineage's evidence cannot be read, or is gone: {u}" for u in self.inherited_unread]
        for p, x in seen.items():
            if x["steps_without_tokens"]:
                unaccounted.append(f"{p.name}: {x['steps_without_tokens']} finished steps report no tokens")
            if p != live and not x["turns"]:
                unaccounted.append(f"{p.name}: a session that started finished no step — what it sent is unknown")
        inh = self.inherited
        out = {"provider_requests": self.base["provider_requests"] + inh["provider_requests"] + recorded,
               "turns": self.base["turns"] + inh["turns"] + sum(x["turns"] for x in seen.values()),
               "input_tokens": self.base["input_tokens"] + inh["input_tokens"] + sum(x["tokens"]["input"] for x in seen.values()),
               "output_tokens": self.base["output_tokens"] + inh["output_tokens"] + sum(x["tokens"]["output"] for x in seen.values()),
               "sessions_started": len(logs), "requests_recorded": recorded, "unaccounted": unaccounted}
        if self.max_cost is not None:   # C2: the dollar figure the ceiling is read against — only when the operator set one
            out["cost"], out["max_cost"] = self._cost(logs, live), self.max_cost
        return out

    def _cost(self, logs: list, live: pathlib.Path | None) -> float | None:
        """The run's spend in money (base + inherited + the sessions), computed from the five token classes against the
        price table — the SAME reading as the account (`usage.session_tokens`/`_usd`). None when a session's cost is
        unknown (a finished step reported no tokens, or a session finished no step): that session is also `unaccounted`,
        so the run stops regardless (fail-closed); the figure is None so no partial number is mistaken for the total.
        The preflight and the inherited lineage are priced as input/output (no cache class is recorded for them), as
        the account prices the preflight."""
        from aisef2.app import usage
        total = dict.fromkeys(usage.CLASSES, 0)
        known = True
        for p in logs:
            s = usage.session_tokens(p)
            for k in usage.CLASSES:
                total[k] += s["tokens"][k]
            if s["steps_without_tokens"] or (p != live and s["steps"] == 0):
                known = False
        if not known:
            return None
        pre_inh = {"input": self.base["input_tokens"] + self.inherited["input_tokens"], "cache_read": 0, "cache_write": 0,
                   "output": self.base["output_tokens"] + self.inherited["output_tokens"], "reasoning": 0}
        return round(usage._usd(total, self.prices) + usage._usd(pre_inh, self.prices), 6)

    def reached(self, live: pathlib.Path | None = None, in_progress: bool = False) -> str | None:
        """Why the run must end now — a ceiling reached, or spend that cannot be accounted for — or None. While a
        request is in progress (already recorded) the request ceiling ends the run only when EXCEEDED."""
        spent = self.spend(live)
        if spent["unaccounted"]:
            return "unaccounted: " + "; ".join(spent["unaccounted"])
        for k in self.KEYS:
            if spent[k] > self.limits[k] or (spent[k] == self.limits[k] and not (in_progress and k == "provider_requests")):
                return f"max_{k}: {spent[k]} of {self.limits[k]}"
        if self.max_cost is not None and spent.get("cost") is not None and spent["cost"] >= self.max_cost:
            return f"max_cost: {spent['cost']} of {self.max_cost}"   # at or past the dollar ceiling: no more work starts
        return None

    def exceeded(self) -> str | None:
        """Spend PAST a ceiling, or spend that cannot be accounted for: the run broke its budget. Spend exactly AT a
        ceiling is not that (review IR-02) — it only keeps more work from starting (`reached`)."""
        spent = self.spend()
        if spent["unaccounted"]:
            return "unaccounted: " + "; ".join(spent["unaccounted"])
        for k in self.KEYS:
            if spent[k] > self.limits[k]:
                return f"max_{k} exceeded: {spent[k]} of {self.limits[k]}"
        if self.max_cost is not None and spent.get("cost") is not None and spent["cost"] > self.max_cost:
            return f"max_cost exceeded: {spent['cost']} of {self.max_cost}"
        return None

    def account(self) -> dict:
        return {"limits": dict(self.limits), "preflight": dict(self.base), "spent": self.spend(), "reached": self.reached(),
                "limitation": LIMITATION, **({"inherited": dict(self.inherited)} if any(self.inherited.values()) else {}),
                **({"inherited_unaccounted": list(self.inherited_unaccounted)} if self.inherited_unaccounted else {})}


def environment(names: tuple[str, ...], overlay: dict, xdg_home: str | None = None) -> dict:
    """The client's whole environment, built: the operator's PATH, HOME and locale, the variables the settings name,
    and the configuration overlay that fixes the route — nothing else of the caller's environment. `xdg_home`
    (ROADMAP-2.2 G2, settings client_fence.xdg "run-scoped"): the client's data, state and cache land under it
    instead of the operator's own — never its CONFIG, which resolves the provider endpoint and key
    (`configured_provider`); None is 2.0.0's environment, byte for byte."""
    keep = ("PATH", "HOME", "USERPROFILE", "SYSTEMROOT", "SystemRoot", "WINDIR", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP",
            "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME", *names)
    out = {**{k: os.environ[k] for k in keep if k in os.environ}, "OPENCODE_CONFIG_CONTENT": json.dumps(overlay, sort_keys=True)}
    if xdg_home is not None:
        for name, sub in (("XDG_DATA_HOME", "data"), ("XDG_STATE_HOME", "state"), ("XDG_CACHE_HOME", "cache")):
            out[name] = os.path.join(xdg_home, sub)
    return out


def overlay(route: str, model_limit: dict | None = None) -> dict:
    """The client configuration overlay: the model and the small model are the one fixed route, and the route's model
    is declared to its provider with its limits (as the attempt-4 harness did: a provider's configuration need not
    list the model)."""
    provider, model = route.split("/", 1)
    return {"model": route, "small_model": route,
            "provider": {provider: {"models": {model: {"name": model, **({"limit": dict(model_limit)} if model_limit else {})}}}}}


def configured_provider(name: str, environ=None) -> tuple[str | None, str]:
    """(endpoint, key) of provider `name` in the client's own configuration (XDG_CONFIG_HOME or ~/.config,
    opencode/opencode.json): the endpoint the client's sessions go to, and its key — a literal or `{env:VAR}`. The key
    is never printed or recorded. (None, "") when the configuration does not define the provider."""
    environ = os.environ if environ is None else environ
    base = pathlib.Path(environ.get("XDG_CONFIG_HOME") or pathlib.Path(environ.get("HOME", "~")).expanduser() / ".config")
    try:
        opts = (json.loads((base / "opencode" / "opencode.json").read_text(encoding="utf-8")).get("provider") or {})[name]["options"]
    except (OSError, ValueError, KeyError, TypeError):
        return None, ""
    key = str(opts.get("apiKey") or "")
    m = re.fullmatch(r"\{env:([A-Za-z0-9_]+)\}", key)
    if m:
        key = environ.get(m.group(1), "")
    endpoint = str(opts.get("baseURL") or opts.get("baseUrl") or "").rstrip("/")
    return endpoint or None, key


def wait_within(r, log: pathlib.Path, timeout_s: float, budget: Budget, turn_cap: int) -> tuple[int | None, str | None]:
    deadline, code, stopped = time.monotonic() + timeout_s, None, None
    while code is None and not stopped and time.monotonic() < deadline:
        code = r.wait(min(POLL_S, max(0.0, deadline - time.monotonic())))
        if code is None:
            stopped = budget.reached(log, in_progress=True)
            if not stopped and read_session(log)["turns"] >= turn_cap:
                stopped = f"session turn cap: {turn_cap} turns"
    return code, stopped


REDACTED = b"[REDACTED]"


def redact(log: pathlib.Path, secrets) -> int:
    """Every occurrence of a secret value in the session's stream replaced (a tool the model ran may print its
    environment); how many. The stream stays JSON: the values are replaced inside their strings."""
    if not log.exists():
        return 0
    data = log.read_bytes()
    count = 0
    for s in sorted({x.encode("utf-8") for x in secrets if x}, key=len, reverse=True):
        count += data.count(s)
        data = data.replace(s, REDACTED)
    if count:
        log.write_bytes(data)
    return count


def session(name: str, prompt: str, cwd: str, log: pathlib.Path, timeout_s: float, *, model: str | None = None,
            env: dict | None = None, budget: Budget | None = None, turn_cap: int | None = None, exe: str | None = None,
            secrets: tuple[str, ...] = (), confine: dict | None = None, workspace_writable: bool = True,
            fence: dict | None = None, pin_sha256: str | None = None, needles: dict | None = None) -> dict:
    """One `opencode run --format json` session in a process range of its own; its event stream goes to `log`. Nothing
    starts when anything is unbound, when the evidence shows the budget reached or spend unaccounted, or when `log`
    exists (a session's evidence is never overwritten); the range is released when the budget or the turn cap is
    reached while it runs. `confine` (V2.1, app/confine): the session runs under bubblewrap, confined to `cwd` (bound
    read-only when not `workspace_writable`: the model reviewer's); a host that cannot confine refuses it before
    anything starts."""
    unbound = [k for k, v in (("model", model), ("env", env), ("budget", budget), ("turn_cap", turn_cap)) if v is None]
    if unbound:
        raise SessionRefused(f"a model session needs a fixed route, a built environment, a budget and a turn cap; "
                             f"unbound: {', '.join(unbound)}")
    started = time.monotonic()
    stopped = f"{log.name} exists: a session's evidence is never overwritten" if log.exists() else budget.reached(in_progress=True)
    code = None
    if not stopped:
        exe = exe or shutil.which("opencode", path=env.get("PATH"))
        if not exe:
            raise SessionRefused("the client (opencode) is not on the PATH the run gives it")
        if pin_sha256 is not None:      # ROADMAP-2.2 D4: the pin, re-checked at the moment of use (the OCR pattern)
            from aisef2.app.review_ocr import pinned
            why = pinned(exe, pin_sha256)
            if why is not None:
                raise SessionRefused(f"client_pin at the moment of use: {why}")
        if needles:                     # ROADMAP-2.2 G1: nothing served to a session carries the sealed content
            found = tripwire.scan_text(prompt, needles) \
                + [h for v in env.values() for h in tripwire.scan_text(str(v), needles)]
            if found:
                raise SessionRefused(tripwire.refusal(found, f"session {name}"))
        fenced = None
        if fence is not None:           # ROADMAP-2.2 G2: limits DECLARED to the client through its environment —
            env = dict(env)             # enforcement is the client's own, not measured here (the result says so)
            said = []
            if fence.get("external_directory") == "workspace-only":
                allow: dict = {"*": "deny", cwd: "allow", f"{cwd}/**": "allow"}
                for root in fence.get("allow", ()):
                    allow[str(root)] = "allow"
                    allow[f"{root}/**"] = "allow"
                env["OPENCODE_PERMISSION"] = json.dumps({"external_directory": allow}, sort_keys=True)
                said.append("external_directory=workspace-only")
            if fence.get("xdg") == "run-scoped":
                said.append("xdg=run-scoped")       # the environment itself was built run-scoped (environment())
            if fence.get("output_token_max"):
                env["OPENCODE_EXPERIMENTAL_OUTPUT_TOKEN_MAX"] = str(int(fence["output_token_max"]))
                said.append(f"output_token_max={int(fence['output_token_max'])}")
            fenced = " ".join(said) + " (declared to the client via its environment; enforcement is the client's " \
                                      "own and is NOT measured by this run)"
        argv = [exe, "run", "--format", "json", "--model", model, "--title", name, "--dir", cwd, prompt]
        if confine is not None:
            try:
                argv, env = confinement.wrap(confine, argv, env, cwd, exe, writable=workspace_writable)
            except confinement.Unavailable as e:
                raise SessionRefused(str(e)) from None
        log.parent.mkdir(parents=True, exist_ok=True)
        left_gone: list[int] = []
        try:
            with log.open("w", encoding="utf-8") as fh:
                w = orphan_scan.watch(cwd)   # macOS: what this session's orphans are found by; None elsewhere
                r = ProcessRange(name, argv, cwd=cwd, env=env if w is None else w.env(env), output=fh)
                r.start()
                try:
                    code, stopped = wait_within(r, log, timeout_s, budget, turn_cap)
                finally:
                    left_gone = _release_session(r, w)   # PL-7: gone-within-grace escapees are named, not a refusal
        finally:    # however the session ends — an interrupt, a budget read that fails — its stream is redacted (V2.1)
            redacted = redact(log, secrets)
        seen = read_session(log)
        return {"exit": code, "timed_out": code is None and not stopped, "stopped": stopped, "started": True,
                "error": seen["error"], "text": seen["text"], "turns": seen["turns"], "tokens": seen["tokens"],
                "seconds": round(time.monotonic() - started, 1), "log": log.name, "redacted": redacted,
                **({"left_range_gone": left_gone} if left_gone else {}),
                **({"fence": fenced} if fenced else {}),
                **({"pinned_sha256": pin_sha256} if pin_sha256 is not None else {}),
                **({"confinement": f"bwrap network={confine['network']}" + ("" if workspace_writable else " workspace=read-only")}
                   if confine is not None else {})}
    return {"exit": None, "timed_out": False, "stopped": stopped, "started": False, "error": stopped, "text": "", "turns": 0,
            "tokens": {"input": 0, "output": 0}, "seconds": 0.0, "log": None}
