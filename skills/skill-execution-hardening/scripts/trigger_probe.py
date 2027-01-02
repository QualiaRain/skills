#!/usr/bin/env python3
"""Windows-compatible skill-triggering probe (drop-in for skill-creator's broken run_eval.py).

skill-creator's run_eval.py uses select.select() on the claude -p subprocess pipe, which only
works on sockets on Windows (WinError 10038) -> every query errors and reads 0 triggers. This is a
thread-reader replacement: spawn `claude -p <query>` with stream-json, read its stdout on a
background thread (no select), decide from the FIRST tool_use whether the skill triggered, then kill
the process early (so a real trigger doesn't run the whole task).

Tests the REAL installed skill by name (no synthetic command, no moving the skill). Launch it from
anywhere: every probe runs in an empty temp dir, so the project you are in takes no part in the decision.

Usage: python trigger_probe.py --eval-set FILE --skill-name NAME [--runs 3] [--workers 6]
                               [--model MODEL_ID] [--timeout 70] [--only-id N]
  eval-set: JSON list of {"query": "...", "should_trigger": true|false}
  Tip: set PYTHONUTF8=1 on Windows so any UTF-8 reads/writes don't crash under cp1252.
"""
import argparse
import atexit
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path


class ProbeError(RuntimeError):
    """The run ended before the model's first action was known -- auth or API error, timeout, crash.

    This exists because a dead subprocess used to be indistinguishable from a genuine
    non-trigger: both surfaced as hits=0. An expired CLI login once made every probe fail and
    the run was misread as "the skill never fires". Never let a failed
    run be silently counted as a negative.
    """


_NEUTRAL_DIR = []
_STOP = threading.Event()  # set on Ctrl-C: running probes stop, queued ones never start
PREFLIGHT_TIMEOUT = 120


def claude_exe():
    """Full path to the claude CLI, or None.

    Resolved with shutil.which so a Windows npm install (claude.cmd shim) is found -- a bare
    "claude" in Popen without a shell only matches claude.exe on Windows.
    """
    # Prefer a real executable: a .cmd/.bat shim runs through cmd.exe, which re-parses the
    # arguments (& | % ^ ...) in ways Python's quoting does not guard against.
    if os.name == "nt":
        return shutil.which("claude.exe") or shutil.which("claude")
    return shutil.which("claude")


# Characters cmd.exe treats specially even inside the quotes Python adds for a .cmd/.bat target.
_CMD_META = re.compile(r'[&|<>^%!"\r\n]')


def batch_shim(exe):
    """True when exe is a Windows batch shim (claude.cmd from an npm install)."""
    return bool(exe) and exe.lower().endswith((".cmd", ".bat"))


def unsafe_for_shim(evals):
    """1-based indexes of queries that cmd.exe would re-parse when run through a batch shim."""
    return [i for i, e in enumerate(evals, 1) if _CMD_META.search(e.get("query", ""))]


def names_skill(text, skill_name, complete=True):
    """True when text (a Skill or Read tool input, possibly partial JSON) names skill_name exactly.

    A plain substring test miscounts neighbours: "hook" would match "hook-engineering", and
    "engineering" would match it too. The name must not touch another name character on either
    side, so "plugin:NAME", "/NAME/SKILL.md" and "NAME" all count. While the input is still
    streaming (complete=False) the name must be followed by a delimiter, because the next delta
    could extend it ("hook" + "-engineering").
    """
    end = r"(?![\w-])" if complete else r"(?=[^\w-])"
    return re.search(r"(?<![\w-])" + re.escape(skill_name) + end, text) is not None


def consults_skill(tool, text, skill_name, complete=True):
    """True when a Skill or Read input (JSON text, possibly partial) targets skill_name.

    Only the field that picks the target counts: Skill(skill="other", args="... NAME ...") consults
    "other". For a Read, NAME must be a folder in the path: /tmp/report.pdf is not the skill "pdf".
    """
    field = "skill" if tool == "Skill" else "file_path"
    m = re.search(r'"%s"\s*:\s*"((?:[^"\\]|\\.)*)("?)' % field, text)
    if not m:
        return False
    value, quote = m.groups()
    if tool == "Read":
        return skill_name in re.split(r"[\\/]+", value)[:-1]
    return value.endswith(skill_name) and names_skill(value + quote, skill_name, complete)


def neutral_cwd():
    """One empty temp dir, reused for every subprocess in the run and removed at exit."""
    if not _NEUTRAL_DIR:
        _NEUTRAL_DIR.append(tempfile.mkdtemp(prefix="skilltrig-"))
        atexit.register(shutil.rmtree, _NEUTRAL_DIR[0], ignore_errors=True)
    return _NEUTRAL_DIR[0]


def kill_tree(p):
    """Stop the probe AND its children.

    On Windows an npm install resolves to claude.cmd, a wrapper that starts the real CLI as a
    child. p.kill() is TerminateProcess, which does not reach children: the CLI would keep running
    the task (spending tokens) and keep the stderr pipe open, so the read below would hang.
    """
    if os.name == "nt":
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if p.poll() is not None:
            return
    p.kill()


def probe_once(query, skill_name, model, timeout):
    """Run one claude -p and return True if the FIRST tool action consults skill_name."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    # Neutral cwd, ENFORCED: the docstring asked the operator to run from a
    # directory with no project CLAUDE.md, but nothing made it true -- the subprocess
    # inherited whatever cwd the caller had. That silently changes what the probe measures:
    # a project CLAUDE.md is extra instruction the model reads, and project settings can carry
    # `skillOverrides` ("off" / "name-only") or a small `skillListingBudgetFraction`, either of
    # which removes skill DESCRIPTIONS from the listing -- exactly the text under test. Running the probe from
    # a project folder with that setting would score every should-trigger query as a miss and
    # look like a bad description. A temp dir has neither.
    cmd = [claude_exe() or "claude", "-p", query, "--output-format", "stream-json",
           "--verbose", "--include-partial-messages"]
    if model:
        cmd += ["--model", model]
    p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env, cwd=neutral_cwd(), text=True, encoding="utf-8",
                         errors="replace", bufsize=1)
    q = queue.Queue()

    def reader():
        try:
            for line in p.stdout:
                q.put(line)
        except Exception:
            pass
        q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    err_lines = []

    def err_reader():
        # Drained while the CLI runs: a full stderr pipe would block it before its first action.
        try:
            for line in p.stderr:
                err_lines.append(line)
        except Exception:
            pass

    err_thread = threading.Thread(target=err_reader, daemon=True)
    err_thread.start()

    triggered = False
    decided = False  # True once the stream showed what the first action was
    failure = ""
    saw_model_output = False
    raw_noise = []
    pending = None
    acc = ""
    deadline = time.time() + timeout
    try:
        while time.time() < deadline and not _STOP.is_set():
            try:
                line = q.get(timeout=1.0)
            except queue.Empty:
                if p.poll() is not None:
                    break
                continue
            if line is None:
                break
            line = line.strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                if line.strip():
                    raw_noise.append(line.strip())
                continue
            if not isinstance(ev, dict):
                raw_noise.append(line)
                continue
            et = ev.get("type")
            if et in ("stream_event", "assistant"):
                saw_model_output = True
            if et == "stream_event":
                se = ev.get("event", {})
                st = se.get("type", "")
                if st == "content_block_start":
                    cb = se.get("content_block", {})
                    if cb.get("type") == "tool_use":
                        nm = cb.get("name", "")
                        if nm in ("Skill", "Read"):
                            pending = nm
                            acc = ""
                        else:
                            decided = True
                            break
                elif st == "content_block_delta" and pending:
                    d = se.get("delta", {})
                    if d.get("type") == "input_json_delta":
                        acc += d.get("partial_json", "")
                        if consults_skill(pending, acc, skill_name, complete=False):
                            triggered = decided = True
                            break
                elif st in ("content_block_stop", "message_stop"):
                    if pending:
                        triggered = consults_skill(pending, acc, skill_name)
                        decided = True
                        break
                    if st == "message_stop":
                        decided = True
                        break
            elif et == "assistant":
                if ev.get("error"):
                    failure = "API error ended the turn: %s" % ev["error"]
                    break
                msg = ev.get("message", {})
                for ci in msg.get("content", []):
                    if ci.get("type") != "tool_use":
                        continue
                    nm = ci.get("name", "")
                    if nm in ("Skill", "Read"):
                        triggered = consults_skill(nm, json.dumps(ci.get("input", {})), skill_name)
                    decided = True
                    break
                if decided:
                    break
            elif et == "result":
                # An API error keeps subtype "success" and sets is_error.
                subtype = str(ev.get("subtype") or "")
                if ev.get("is_error") or subtype.startswith("error"):
                    failure = "error result: %s" % (ev.get("result") or ev.get("errors") or subtype)
                else:
                    decided = True  # the model just answered
                break
        else:
            failure = ("timed out after %ds before the first tool call or the end of the answer "
                       "(raise --timeout or lower --workers)" % timeout)
    finally:
        if p.poll() is None:
            kill_tree(p)
            try:
                p.wait(timeout=5)
            except Exception:
                pass
    # A negative is only trustworthy if the run got as far as a decision. A GENUINE non-trigger
    # produces model output (the model acts or just answers); a failed run prints a parseable JSON
    # event or two and dies, so "we saw events" proves nothing. When in doubt, void rather than report.
    if triggered or (decided and saw_model_output):
        return triggered
    # The reason is on stderr, or PLAIN TEXT on stdout, which the JSON reader above skips into
    # raw_noise. The join is bounded because a helper the CLI left behind can hold the pipe open.
    err_thread.join(timeout=5)
    err = chr(10).join([ln for ln in "".join(err_lines).splitlines()
                   if ln.strip() and not ln.strip().startswith("Warning:")]).strip()
    detail = failure or err or (raw_noise[0] if raw_noise else "")
    if not detail:
        detail = ("claude exited before its first action" if saw_model_output
                  else "no model output from claude")
    raise ProbeError(detail[:200])


def preflight(model):
    """Prove the CLI can answer at all before probing anything.

    Per-run failure detection turned out to be unreliable: on an expired OAuth session the CLI
    still emits a plausible-looking event stream, so a dead run is very hard to tell apart from a
    genuine non-trigger, and every query reports 0 hits. That reads as "the skill never fires"
    and is completely wrong. A single up-front health check is cheap and unambiguous -- if the
    CLI cannot answer a trivial prompt, no probe result below means anything.
    """
    exe = claude_exe()
    if not exe:
        return False, "the claude CLI is not on PATH (shutil.which found nothing)"
    env = {k: v for k, v in os.environ.items() if k != "CLAUDECODE"}
    cmd = [exe, "-p", "reply with the single word READY"]
    if model:
        cmd += ["--model", model]
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8",
                             errors="replace", env=env, cwd=neutral_cwd())
    except Exception as ex:
        return False, "could not run claude: %s" % ex
    try:
        stdout, stderr = p.communicate(timeout=PREFLIGHT_TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, "claude did not answer within %d s" % PREFLIGHT_TIMEOUT
    finally:
        # Not subprocess.run(timeout=): on Windows it kills only the claude.cmd wrapper, then waits
        # with no limit for the real CLI to close the pipes.
        if p.poll() is None:
            kill_tree(p)
    out = stdout + stderr
    # Exit 0 and an answer that is READY and nothing else, give or take punctuation or markdown
    # ("READY.", "**READY**"). Still rejects "Already running", "not ready" and stderr-only text.
    if p.returncode == 0 and re.fullmatch(r"\W*READY\W*", stdout.strip().upper()):
        return True, ""
    first = next((ln.strip() for ln in out.splitlines()
                  if ln.strip() and not ln.strip().startswith("Warning:")), "no output")
    return False, first


def load_evals(path):
    """The eval set, or SystemExit with a one-line reason: checked before any session is paid for."""
    try:
        evals = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as ex:
        raise SystemExit("cannot read --eval-set %s as UTF-8 JSON: %s" % (path, ex))
    if not isinstance(evals, list) or not evals:
        raise SystemExit("--eval-set %s must be a non-empty JSON list" % path)
    for i, e in enumerate(evals, 1):
        if not (isinstance(e, dict) and isinstance(e.get("query"), str) and e["query"].strip()
                and isinstance(e.get("should_trigger"), bool)):
            raise SystemExit('--eval-set %s: entry %d must be {"query": "...", "should_trigger": '
                             'true|false}' % (path, i))
    return evals


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-set", required=True)
    ap.add_argument("--skill-name", required=True)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--model", default=None)
    ap.add_argument("--timeout", type=int, default=70)
    ap.add_argument("--only-id", type=int, default=None, help="run just one eval (1-based index)")
    args = ap.parse_args()
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):  # a query with a letter that a cp1252 console lacks must not lose the results
            stream.reconfigure(errors="backslashreplace")

    if args.runs < 1 or args.workers < 1:
        raise SystemExit("--runs and --workers must be at least 1")
    evals = load_evals(args.eval_set)
    tasks = list(enumerate(evals))
    if args.only_id is not None:
        if not 1 <= args.only_id <= len(evals):
            raise SystemExit("--only-id must be between 1 and %d" % len(evals))
        tasks = [tasks[args.only_id - 1]]
    if batch_shim(claude_exe()):
        bad = [i for i in unsafe_for_shim(evals) if args.only_id in (None, i)]
        if bad:
            raise SystemExit(
                "claude resolves to a batch shim (%s), which runs through cmd.exe and would mangle "
                "queries containing & | < > ^ %% ! or quotes (evals %s). Install the native claude.exe, "
                "or rephrase those queries." % (claude_exe(), ", ".join(map(str, bad))))

    ok, why = preflight(args.model)
    if not ok:
        print("PREFLIGHT FAILED -- refusing to run, because every probe would return 0 hits")
        print("and that is indistinguishable from 'the skill never fires'.")
        print("  reason: %s" % why)
        print("  If claude is installed and on PATH, a common cause is an expired CLI login --")
        print("  run `claude` once interactively to re-authenticate, then repeat this probe.")
        raise SystemExit(2)

    results = {idx: [0, 0, ""] for idx, _ in tasks}  # hits, errors, last error

    def run_once(idx, e):
        if _STOP.is_set():
            return idx, False, ""
        try:
            return idx, probe_once(e["query"], args.skill_name, args.model, args.timeout), ""
        except ProbeError as ex:
            return idx, False, str(ex)

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        try:
            futs = [ex.submit(run_once, idx, e) for idx, e in tasks for _ in range(args.runs)]
            for f in as_completed(futs):
                idx, hit, err = f.result()
                results[idx][0] += hit
                if err:
                    results[idx][1] += 1
                    results[idx][2] = err
        except KeyboardInterrupt:
            _STOP.set()  # or leaving the pool would run every queued probe, each a billed session
            print("\nInterrupted: no results. Stopping the running probes.")
            raise SystemExit(130)

    passed = 0
    total_errors = 0
    first_err = ""
    out = []
    for idx, e in tasks:
        hits, errors, last_err = results[idx]
        total_errors += errors
        if last_err and not first_err:
            first_err = last_err
        # A failed run says neither yes nor no, so a query that had one gets no verdict.
        fired = None if errors else hits / args.runs >= 0.5
        ok = None if errors else fired == e["should_trigger"]
        passed += bool(ok)
        out.append({"id": idx + 1, "should_trigger": e["should_trigger"],
                    "hits": hits, "runs": args.runs, "errors": errors,
                    "fired": fired, "pass": ok,
                    "query": e["query"]})
        print("  [%s] %d/%d fired=%s expected=%s: %s"
              % ("VOID" if errors else "PASS" if ok else "FAIL", hits, args.runs, fired,
                 e["should_trigger"], e["query"][:64]))
    print("\nResults: %d/%d passed" % (passed, len(tasks)))
    if total_errors:
        print("")
        print("*** RESULTS VOID: %d probe run(s) ended before the model's first action. ***"
              % total_errors)
        print("*** First error: %s" % (first_err or "unknown"))
        print("*** A failed run is NOT a non-trigger. Fix the cause and re-run.")
        print("*** Check the first error above. A common cause is an expired CLI login -- run")
        print("*** `claude` once interactively to re-authenticate, then repeat this probe.")
    print(json.dumps({"passed": passed, "total": len(tasks), "errors": total_errors,
                      "valid": total_errors == 0, "first_error": first_err,
                      "results": out}, indent=2))
    if total_errors:
        raise SystemExit(3)


if __name__ == "__main__":
    main()
