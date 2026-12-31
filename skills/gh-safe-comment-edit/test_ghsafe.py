#!/usr/bin/env python3
"""Offline self-test for ghsafe - no network; `gh` is replaced by a fake.

Covers the two real-world corruptions (CRLF doubling, cp1252 mojibake), the
normalize/compose paths that feed every PATCH, file decoding (BOM, UTF-16), the
pre-write guards, the round-trip verify, and gh failure paths.
Run: python test_ghsafe.py
"""
import json
import sys

import ghsafe

fails = []
count = [0]


def check(name, cond):
    count[0] += 1
    print(("ok  " if cond else "FAIL") + " - " + name)
    if not cond:
        fails.append(name)


# --- normalize() collapses every line-ending variant to a single \n ---
check("normalize CRLF -> LF", ghsafe.normalize("a\r\nb") == "a\nb")
check("normalize double-CR (\\r\\r\\n) -> single LF",
      ghsafe.normalize("a\r\r\nb") == "a\nb")          # THE bug that shattered code blocks
check("normalize lone CR -> LF", ghsafe.normalize("a\rb") == "a\nb")
check("normalize is idempotent",
      ghsafe.normalize(ghsafe.normalize("a\r\r\nb\r\n")) == ghsafe.normalize("a\r\r\nb\r\n"))
check("normalize leaves clean LF untouched", ghsafe.normalize("a\nb\nc") == "a\nb\nc")

# --- a normalized body carries ZERO carriage returns (the verify invariant) ---
crlf_fenced = "intro\r\n```\r\nline1\r\nline2\r\n```\r\ntail"
clean = ghsafe.normalize(crlf_fenced)
check("normalized body has 0 CR", clean.count("\r") == 0)
check("fence count preserved by normalize", clean.count("```") == 2)

# --- the JSON payload we send is valid utf-8 and CR-free ---
note = "header with em-dash — and smart quote “"
payload = json.dumps({"body": ghsafe.normalize(note + "\r\n")}).encode("utf-8")
decoded = json.loads(payload.decode("utf-8"))["body"]
check("payload round-trips utf-8 (em-dash intact)", "—" in decoded)
check("payload body is CR-free", decoded.count("\r") == 0)

# --- prepend composition is CR-free even from CRLF inputs (compose without network) ---
composed = ghsafe.normalize("EDIT NOTE\r\n") + "\n\n---\n\n" + ghsafe.normalize("orig\r\r\nbody")
check("composed prepend has 0 CR", composed.count("\r") == 0)
check("composed prepend keeps note + body", "EDIT NOTE" in composed and "orig" in composed)

# --- verify's content comparison tolerates trailing-newline diffs (GitHub strips them) ---
def cmp(a, b):  # mirrors _verify's interior-content comparison
    return ghsafe.normalize(a).strip("\n") == ghsafe.normalize(b).strip("\n")
check("verify tolerates a stripped trailing newline", cmp("body text\n", "body text"))
check("verify still rejects a real interior diff", not cmp("line A\nline B", "line A\nline X"))

# --- _read drops a UTF-8 BOM (PowerShell 5.1 `-Encoding utf8` writes one) ---
import os
import tempfile
fd, tmp = tempfile.mkstemp(suffix=".md")
with os.fdopen(fd, "wb") as f:
    f.write(b"\xef\xbb\xbfhello \xe2\x80\x94 world\r\n")
try:
    got = ghsafe._read(tmp)
finally:
    os.remove(tmp)
check("_read strips a leading BOM", not got.startswith("\ufeff"))
check("_read keeps non-ASCII text", "\u2014" in got)

# --- _read decodes a UTF-16 file (PowerShell 5.1 `>` / Out-File default) and rejects non-UTF-8 ---
fd, tmp = tempfile.mkstemp(suffix=".md")
with os.fdopen(fd, "wb") as f:
    f.write("caf\u00e9 \u2014 ok\r\n".encode("utf-16"))  # writes a BOM
try:
    got16 = ghsafe._read(tmp)
finally:
    os.remove(tmp)
check("_read decodes UTF-16 with BOM", got16.startswith("caf\u00e9 \u2014 ok"))
fd, tmp = tempfile.mkstemp(suffix=".md")
with os.fdopen(fd, "wb") as f:
    f.write("caf\u00e9".encode("cp1252"))
try:
    try:
        ghsafe._read(tmp)
        check("_read rejects a cp1252 file", False)
    except ValueError:
        check("_read rejects a cp1252 file", True)
finally:
    os.remove(tmp)
for label, data in (("UTF-32", "hi".encode("utf-32")),
                    ("UTF-16 hiding NULs", b"\xff\xfe" + "hi".encode("utf-32-le"))):
    fd, tmp = tempfile.mkstemp(suffix=".md")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    try:
        try:
            ghsafe._read(tmp)
            check("_read rejects " + label, False)
        except ValueError:
            check("_read rejects " + label, True)
    finally:
        os.remove(tmp)
check("temp files cleaned up", not os.path.exists(tmp))

# --- mojibake detector: flags mangled text, leaves real Unicode alone ---
mangled = "\u2014".encode("utf-8").decode("cp1252")   # what trap #1 produces
check("find_mojibake flags a mangled em-dash", ghsafe.find_mojibake("a " + mangled + " b") != [])
check("find_mojibake ignores real em-dash/quotes", ghsafe.find_mojibake("a \u2014\u201c b \u00e9t\u00e9") == [])
check("find_mojibake ignores CJK", ghsafe.find_mojibake("\u65e5\u672c\u8a9e") == [])

# --- CLI separator: a typed \n becomes a real newline ---
check("_sep turns literal \\n into newline", ghsafe._sep("\\n\\n---\\n\\n") == "\n\n---\n\n")

# --- _join drops only the newlines the separator supplies ---
check("_join default sep dedupes blank lines", ghsafe._join("a\n\n", "\n\n", "\nb") == "a\n\nb")
check("_join empty sep keeps line boundaries", ghsafe._join("```\n", "", "After") == "```\nAfter")


# --- fake gh: exercise the write + verify paths with no network ---
class FakeGh:
    """Stands in for ghsafe._gh. Stores bodies by API path; `store` can mangle on write."""
    def __init__(self, bodies=None, store=lambda b: b, fail_on=None):
        self.bodies = dict(bodies or {})
        self.store, self.fail_on, self.calls, self.next_id = store, fail_on, [], 900

    def __call__(self, args, input_bytes=None):
        self.calls.append((args, input_bytes))
        if self.fail_on and self.fail_on in args:
            raise ghsafe.GhError("gh api failed (1): HTTP 404")
        if "-X" in args:
            method, path = args[args.index("-X") + 1], args[args.index("-X") + 2]
            body = json.loads(input_bytes.decode("utf-8"))["body"]
            if method == "POST":
                self.next_id += 1
                repo = "/".join(path.split("/")[1:3])   # repos/O/R/issues/N/comments
                path = "repos/%s/issues/comments/%d" % (repo, self.next_id)
                self.bodies[path] = self.store(body)
                return json.dumps({"id": self.next_id}).encode("utf-8")
            self.bodies[path] = self.store(body)
            return b"{}"
        return json.dumps({"body": self.bodies.get(args[1])}).encode("utf-8")


real_gh = ghsafe._gh
try:
    fake = FakeGh({"repos/o/r/issues/comments/1": "old\r\nbody \u2014 x"})
    ghsafe._gh = fake
    ghsafe.set_body("o/r", "comment", "1", "new\r\r\nbody \u2014 y\r\n")
    sent = json.loads(fake.calls[0][1].decode("utf-8"))["body"]
    check("set sends a CR-free payload via stdin", "\r" not in sent and fake.calls[0][0][-1] == "-")
    check("set payload keeps em-dash", "\u2014" in sent)

    ghsafe.prepend("o/r", "comment", "1", "**Edit:** fixed\n", if_absent="**Edit:**")
    check("prepend writes note above body",
          fake.bodies["repos/o/r/issues/comments/1"].startswith("**Edit:** fixed\n\n---\n\nnew"))
    n = len(fake.calls)
    check("prepend --if-absent skips when marker present",
          ghsafe.prepend("o/r", "comment", "1", "**Edit:** again", if_absent="**Edit:**") is None
          and not any("-X" in c[0] for c in fake.calls[n:]))

    ghsafe.append("o/r", "comment", "1", "tail\n")
    check("append adds text after one blank line",
          fake.bodies["repos/o/r/issues/comments/1"].endswith("y\n\ntail\n"))

    cid = ghsafe.post_comment("o/r", 7, "hello \u2014 world\r\n")
    check("post returns the new id and verifies it", cid == 901
          and fake.bodies["repos/o/r/issues/comments/901"] == "hello \u2014 world\n")

    def raises(exc, fn):
        try:
            fn()
        except exc:
            return True
        except Exception:
            return False
        return False

    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b.replace("\n", "\r\n"))
    check("verify catches CRs stored by the server",
          raises(ghsafe.VerifyError, lambda: ghsafe.set_body("o/r", "pr", "5", "a\nb")))
    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b + " tampered")
    check("verify catches a content mismatch",
          raises(ghsafe.VerifyError, lambda: ghsafe.set_body("o/r", "pr", "5", "a\nb")))

    fake = FakeGh({"repos/o/r/issues/3": "keep me"})
    ghsafe._gh = fake
    check("set refuses an empty body before writing",
          raises(ValueError, lambda: ghsafe.set_body("o/r", "issue", "3", " \r\n")) and not fake.calls)
    check("set refuses mojibake before writing",
          raises(ValueError, lambda: ghsafe.set_body("o/r", "issue", "3", "bad " + mangled))
          and not fake.calls)
    ghsafe.set_body("o/r", "issue", "3", "", allow_empty=True)
    check("--allow-empty really blanks the body", fake.bodies["repos/o/r/issues/3"] == "")

    ghsafe._gh = FakeGh(fail_on="PATCH")
    check("a failing gh call raises GhError",
          raises(ghsafe.GhError, lambda: ghsafe.set_body("o/r", "issue", "3", "x")))
    fake = FakeGh(fail_on="PATCH")
    ghsafe._gh = fake
    check("CLI maps gh failure to exit 1",
          ghsafe.main(["set", "--repo", "o/r", "--kind", "issue", "--id", "3",
                       "--body-file", __file__]) == 1
          and any("PATCH" in c[0] for c in fake.calls))
    ghsafe._gh = FakeGh({"repos/o/r/issues/3": "x"}, store=lambda b: b + " tampered")
    check("CLI maps a failed read-back to exit 2",
          ghsafe.main(["set", "--repo", "o/r", "--kind", "issue", "--id", "3",
                       "--body-file", __file__]) == 2)
finally:
    ghsafe._gh = real_gh

# --- a missing gh binary gives a clear error, not a bare FileNotFoundError ---
real_run = ghsafe.subprocess.run
def _missing(*a, **k):
    raise FileNotFoundError("gh")
ghsafe.subprocess.run = _missing
try:
    try:
        ghsafe._gh(["api", "x"])
        check("missing gh raises GhError", False)
    except ghsafe.GhError as e:
        check("missing gh raises GhError", "not found" in str(e))
finally:
    ghsafe.subprocess.run = real_run

print()
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("ALL %d ghsafe tests passed." % count[0])
