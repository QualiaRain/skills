#!/usr/bin/env python3
"""Offline self-test for ghsafe - no network; `gh` is replaced by a fake.

Covers the two real-world corruptions (CRLF doubling, cp1252 mojibake), the
normalize/compose paths that feed every PATCH, file decoding (BOM, UTF-16), the
pre-write guards, the round-trip verify, every CLI sub-command, and gh failure paths.
Run: python test_ghsafe.py
"""
import contextlib
import io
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
                    ("UTF-16 hiding NULs", b"\xff\xfe" + "hi".encode("utf-32-le")),
                    ("BOM-less UTF-16", "hi".encode("utf-16-le"))):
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
check("find_mojibake ignores German/French typography", all(ghsafe.find_mojibake(s) == [] for s in (
    "Das macht \u201eSpa\u00df\u201c, oder?", "Viel Spa\u00df\u2026", "\u00bbSpa\u00df\u00ab",
    "\u00ab c'est r\u00e9gl\u00e9\u00a0\u00bb", "\u00ab\u00a0Et voil\u00e0\u00a0\u00bb",
    "R\u00c9SUM\u00c9\u00a0: ...", "BEYONC\u00c9\u2019S tour", "CAF\u00c9\u2014bar",
    "PAS\u00d3\u00bb", "PER\u00da\u2026", "PER\u00d2\u2026", "PI\u00d9\u2026", "GEN\u00c7\u2026", "\u201eMEN\u00dc\u201c")))


def mangle(text):
    """UTF-8 read as Windows-1252 the way .NET does it: the five bytes the code page leaves
    undefined (which Python's codec refuses) come out as C1 control characters."""
    return "".join(chr(b) if b in (0x81, 0x8D, 0x8F, 0x90, 0x9D) else bytes([b]).decode("cp1252")
                   for b in text.encode("utf-8"))


still_flagged = ["\u2014", "\u201c", "\u2019", "\u2026", "\u00e9", "c\u0153ur", "\u00e0 la", "\u00bb", "\u00a0",
                 "\u0142", "\u00d3", "\u00d7", "\u2116", "\u2502", "\ufeff", "\u0394",
                 "\u043f\u0440\u0438\u0432\u0435\u0442", "\u97f3",
                 # single characters whose mangled form looks like letter + punctuation
                 "Hawai\u02bbi", "e\u0302tre", "Ma\u0304ori", "/\u0254/", "the \u3092 particle",
                 "kanji \u4ed6 here", "Nguy\u1ec5n", "t\u1eeb", "H\u1ed3"]
still_flagged += ("O\u02bbzbekiston", "HAWAI\u02bbI")  # the letter goes on: no closing guillemet
missed = [s for s in still_flagged if ghsafe.find_mojibake(mangle(s)) == []]
check("find_mojibake still flags mangled text of every kind" + (" (missed %r)" % missed if missed else ""),
      not missed)
check("find_mojibake flags C1-control mojibake",
      ghsafe.find_mojibake("say \u00e2\u20ac\u009d ok") != [] and ghsafe.find_mojibake("\u00c3\u0081ngel") != []
      and all(ghsafe.find_mojibake(mangle(s)) != [] for s in ("\u201d", "\u00cd\u00f1igo", "\u044f", "\u0441")))
console = ["a \u2014 b".encode("utf-8").decode(cp) for cp in ("cp437", "cp850")]   # PowerShell capture of gh output
check("find_mojibake flags punctuation mangled by a console code page",
      all(ghsafe.find_mojibake(s) != [] for s in console))
check("find_mojibake ignores box drawing, Greek and accented words",
      all(ghsafe.find_mojibake(s) == [] for s in (
          "\u2554\u2557\u2554\u2557 \u251c\u2524 \u250c\u2510", "\u0393\u03b5\u03b9\u03ac \u03c3\u03b1\u03c2", "C\u00d4T\u00c9 \u00c7A",
          "v\u00ed\u00f0\u00e1tta \u00de\u00f3r\u00f0ur")))
check("find_mojibake ignores real accented capitals", ghsafe.find_mojibake("\u00c1ngel \u00cd\u00f1igo") == [])

# --- CLI separator: a typed \n becomes a real newline ---
check("_sep turns literal \\n into newline", ghsafe._sep("\\n\\n---\\n\\n") == "\n\n---\n\n")

# --- _join drops only the newlines the separator supplies ---
check("_join default sep dedupes blank lines", ghsafe._join("a\n\n", "\n\n", "\nb") == "a\n\nb")
check("_join empty sep keeps line boundaries", ghsafe._join("```\n", "", "After") == "```\nAfter")


# --- fake gh: exercise the write + verify paths with no network ---
class FakeGh:
    """Stands in for ghsafe._gh. Stores bodies by API path; `store` can mangle on write;
    `fail_get=N` makes the Nth read fail (1 = the fetch before a write, or the re-fetch of a set)."""
    def __init__(self, bodies=None, store=lambda b: b, fail_on=None, fail_get=None):
        self.bodies = dict(bodies or {})
        self.store, self.fail_on, self.calls, self.next_id = store, fail_on, [], 900
        self.fail_get, self.gets = fail_get, 0

    def wrote(self):
        return any("-X" in c[0] for c in self.calls)

    def sent(self, n=-1):
        """The body of the nth write call, exactly as ghsafe put it on gh's stdin."""
        writes = [c for c in self.calls if "-X" in c[0]]
        return json.loads(writes[n][1].decode("utf-8"))["body"]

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
        self.gets += 1
        if self.gets == self.fail_get:
            raise ghsafe.GhError("gh api %s failed (1): HTTP 502: Bad Gateway" % args[1])
        # raw UTF-8 like the real gh: \\u escapes would decode the same under any codec
        return json.dumps({"body": self.bodies.get(args[1])}, ensure_ascii=False).encode("utf-8")


def run_cli(argv):
    """Run ghsafe.main(argv); return (exit code, stdout text, stderr text)."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="utf-8", newline="")   # `get` writes to .buffer
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = ghsafe.main(argv)
        except SystemExit as e:     # argparse: usage errors and -h
            rc = e.code
    out.flush()
    return rc, out.buffer.getvalue().decode("utf-8"), err.getvalue()


made = []
def tmpfile(data=b""):
    fd, path = tempfile.mkstemp(suffix=".md")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    made.append(path)
    return path


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    except Exception:
        return False
    return False


COMMENT = "repos/o/r/issues/comments/1"
ARGS = ["--repo", "o/r", "--kind", "comment", "--id", "1"]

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
    raw = [c for c in fake.calls if "POST" in c[0]][-1][1]
    check("payload round-trips utf-8 (em-dash intact)", "\u2014" in json.loads(raw.decode("utf-8"))["body"])
    check("payload body is CR-free", b"\r" not in raw and "\r" not in fake.sent())

    fake = FakeGh({COMMENT: "old \u2014 body"})
    ghsafe._gh = fake
    ghsafe.append("o/r", "comment", "1", "tail\n")
    check("a live non-ASCII body survives get -> append", fake.bodies[COMMENT] == "old \u2014 body\n\ntail\n")

    # an empty separator must not glue text onto a closing fence
    fake = FakeGh({COMMENT: "```\ncode\n```\n"})
    ghsafe._gh = fake
    ghsafe.append("o/r", "comment", "1", "After", sep="")
    check("append with an empty sep keeps the fence on its own line", fake.sent() == "```\ncode\n```\nAfter")
    fake = FakeGh({COMMENT: "\nbody"})
    ghsafe._gh = fake
    ghsafe.prepend("o/r", "comment", "1", "Note\n", sep="")
    check("prepend with an empty sep keeps both line boundaries", fake.sent() == "Note\n\nbody")

    fake = FakeGh({COMMENT: "orig\r\r\nbody"})
    ghsafe._gh = fake
    ghsafe.prepend("o/r", "comment", "1", "EDIT NOTE\r\n")
    check("composed prepend has 0 CR", "\r" not in fake.sent())
    check("composed prepend keeps note + body", fake.sent() == "EDIT NOTE\n\n---\n\norig\nbody")

    # --if-absent compares on normalized text: a multi-line marker still matches a CRLF-stored body
    fake = FakeGh({COMMENT: "**Edit:** x\r\n\r\n---\r\n\r\nbody"})
    ghsafe._gh = fake
    check("prepend --if-absent matches a multi-line marker in a CRLF body",
          ghsafe.prepend("o/r", "comment", "1", "**Edit:** x\n", if_absent="**Edit:** x\n\n---") is None
          and not fake.wrote())
    check("prepend --if-absent still prepends when the marker is absent",
          ghsafe.prepend("o/r", "comment", "1", "**Edit:** y\n", if_absent="**Edit:** y\n\n---") is not None
          and fake.sent().startswith("**Edit:** y\n\n---\n\n**Edit:** x\n"))

    fake = FakeGh({COMMENT: "keep me"})
    ghsafe._gh = fake
    check("prepend refuses a whitespace-only note before writing",
          raises(ValueError, lambda: ghsafe.prepend("o/r", "comment", "1", " \r\n")) and not fake.wrote())
    check("append refuses whitespace-only text before writing",
          raises(ValueError, lambda: ghsafe.append("o/r", "comment", "1", " \r\n")) and not fake.wrote())
    check("prepend refuses a mangled note before writing",
          raises(ValueError, lambda: ghsafe.prepend("o/r", "comment", "1", "bad " + mangled))
          and not fake.wrote())
    check("append refuses mangled text before writing",
          raises(ValueError, lambda: ghsafe.append("o/r", "comment", "1", "bad " + mangled))
          and not fake.wrote())
    fake = FakeGh()
    ghsafe._gh = fake
    check("post refuses an empty body before writing",
          raises(ValueError, lambda: ghsafe.post_comment("o/r", 7, " \r\n")) and not fake.calls)
    check("post refuses mojibake before writing",
          raises(ValueError, lambda: ghsafe.post_comment("o/r", 7, "bad " + mangled)) and not fake.calls)
    check("post allow_mojibake lets mangled text through",
          ghsafe.post_comment("o/r", 7, "bad " + mangled, allow_mojibake=True) == 901
          and fake.sent() == "bad " + mangled)
    check("a null body reads as an empty string", ghsafe.get_body("o/r", "issue", "99") == "")

    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b.replace("\n", "\r\n"))
    check("verify catches CRs stored by the server",
          raises(ghsafe.VerifyError, lambda: ghsafe.set_body("o/r", "pr", "5", "a\nb")))
    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b + " tampered")
    check("verify catches a content mismatch",
          raises(ghsafe.VerifyError, lambda: ghsafe.set_body("o/r", "pr", "5", "a\nb")))
    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b.strip("\n"))   # GitHub does this
    check("verify tolerates a stripped trailing newline",
          ghsafe.set_body("o/r", "pr", "5", "body text\n") == "body text\n")
    ghsafe._gh = FakeGh({"repos/o/r/pulls/5": "x"}, store=lambda b: b.replace("line B", "line X"))
    check("verify still rejects a real interior diff",
          raises(ghsafe.VerifyError, lambda: ghsafe.set_body("o/r", "pr", "5", "line A\nline B")))
    ghsafe._gh = FakeGh(store=lambda b: b + " tampered")
    check("post verifies the stored comment",
          raises(ghsafe.VerifyError, lambda: ghsafe.post_comment("o/r", 7, "hello")))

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

    # --- every sub-command through main(): what it prints and what reaches gh ---
    fake = FakeGh({COMMENT: "line1\r\nx \u2014 y"})
    ghsafe._gh = fake
    rc, out, err = run_cli(["get"] + ARGS)
    check("CLI get prints the stored body byte for byte", (rc, out, err) == (0, "line1\r\nx \u2014 y", ""))
    dest = tmpfile(b"stale")
    rc, out, err = run_cli(["get"] + ARGS + ["--out", dest])
    with open(dest, "rb") as f:
        saved = f.read()
    check("CLI get --out writes the body to the file as UTF-8 bytes",
          rc == 0 and saved == "line1\r\nx \u2014 y".encode("utf-8") and "\u2014" not in out)

    note_file, more_file = tmpfile(b"**Edit:** fixed\r\n"), tmpfile(b"tail\n")
    fake = FakeGh({COMMENT: "body"})
    ghsafe._gh = fake
    rc, out, err = run_cli(["prepend"] + ARGS + ["--note-file", note_file, "--if-absent", "**Edit:**",
                                                 "--sep", "\\n--\\n"])
    check("CLI prepend reports a verified write and turns a typed \\n in --sep into a newline",
          rc == 0 and out.startswith("prepend OK") and fake.bodies[COMMENT] == "**Edit:** fixed\n--\nbody")
    rc, out, err = run_cli(["prepend"] + ARGS + ["--note-file", note_file, "--if-absent", "**Edit:**"])
    check("CLI prepend reports a skip when the marker is present",
          rc == 0 and out.startswith("prepend skipped") and len([c for c in fake.calls if "-X" in c[0]]) == 1)
    fake = FakeGh({COMMENT: "body"})
    ghsafe._gh = fake
    rc, out, err = run_cli(["append"] + ARGS + ["--text-file", more_file, "--sep", "\\n--\\n"])
    check("CLI append turns a typed \\n in --sep into a newline",
          rc == 0 and out.startswith("append OK") and fake.bodies[COMMENT] == "body\n--\ntail\n")
    rc, out, err = run_cli(["append"] + ARGS + ["--text-file", more_file, "--sep=---"])
    check("CLI append accepts --sep=--- (equals form)", rc == 0 and fake.bodies[COMMENT].endswith("tail\n---tail\n"))
    rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", more_file])
    check("CLI post prints the new comment id", rc == 0 and "id=901" in out
          and fake.bodies["repos/o/r/issues/comments/901"] == "tail\n")

    # --- --allow-mojibake reaches every write sub-command ---
    bad_file = tmpfile(("bad " + mangled + "\n").encode("utf-8"))
    for cmd, argv in (("set", ARGS + ["--body-file", bad_file]),
                      ("prepend", ARGS + ["--note-file", bad_file]),
                      ("append", ARGS + ["--text-file", bad_file]),
                      ("post", ["--repo", "o/r", "--issue", "7", "--body-file", bad_file])):
        fake = FakeGh({COMMENT: "body"})
        ghsafe._gh = fake
        rc, out, err = run_cli([cmd] + argv)
        check("CLI %s refuses a mangled file with exit 1 and no write" % cmd,
              rc == 1 and "mojibake" in err and not fake.wrote())
        rc, out, err = run_cli([cmd] + argv + ["--allow-mojibake"])
        check("CLI %s --allow-mojibake writes it" % cmd, rc == 0 and mangled in fake.sent())

    # --- an empty file: post must not advertise a flag it does not take ---
    empty_file = tmpfile(b"")
    fake = FakeGh({COMMENT: "body"})
    ghsafe._gh = fake
    rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", empty_file])
    check("CLI post refuses an empty file without naming --allow-empty",
          rc == 1 and not fake.calls and "empty" in err and "--allow-empty" not in err)
    rc, out, err = run_cli(["set"] + ARGS + ["--body-file", empty_file])
    check("CLI set refuses an empty file and names --allow-empty",
          rc == 1 and not fake.calls and "--allow-empty" in err and fake.bodies[COMMENT] == "body")
    rc, out, err = run_cli(["set"] + ARGS + ["--body-file", empty_file, "--allow-empty"])
    check("CLI set --allow-empty blanks the body", rc == 0 and fake.bodies[COMMENT] == "")

    # --- a failed read says whether the write had already landed ---
    fake = FakeGh({COMMENT: "original body"}, fail_get=2)
    ghsafe._gh = fake
    rc, out, err = run_cli(["append"] + ARGS + ["--text-file", more_file])
    check("a failed re-fetch after append says the write WAS applied",
          rc == 1 and "WAS applied" in err and fake.bodies[COMMENT] == "original body\n\ntail\n")
    fake = FakeGh({COMMENT: "original body"}, fail_get=2)
    ghsafe._gh = fake
    rc, out, err = run_cli(["prepend"] + ARGS + ["--note-file", note_file])
    check("a failed re-fetch after prepend says the write WAS applied",
          rc == 1 and "WAS applied" in err and fake.wrote())
    ghsafe._gh = lambda args, input_bytes=None: b"<html>proxy page</html>"
    rc, out, err = run_cli(["set"] + ARGS + ["--body-file", more_file])
    check("an unreadable re-fetch answer says the write WAS applied", rc == 1 and "WAS applied" in err)
    fake = FakeGh({COMMENT: "original body"}, fail_get=1)
    ghsafe._gh = fake
    rc, out, err = run_cli(["append"] + ARGS + ["--text-file", more_file])
    check("a failed fetch before append does not claim a write",
          rc == 1 and "GhError" in err and "WAS applied" not in err and not fake.wrote())
    fake = FakeGh(fail_on="PATCH")
    ghsafe._gh = fake
    rc, out, err = run_cli(["set"] + ARGS + ["--body-file", more_file])
    check("a failed PATCH does not claim a write", rc == 1 and "WAS applied" not in err)
    ghsafe._gh = FakeGh(store=lambda b: b + " tampered")
    rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", more_file])
    check("a post whose verify fails names the new comment id", rc == 2 and "901" in err and "901" not in out)
    ghsafe._gh = FakeGh(fail_get=1)
    rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", more_file])
    check("a post whose re-fetch fails names the new comment id and says it WAS applied",
          rc == 1 and "id=901" in err and "WAS applied" in err)

    # --- usage errors exit 1 (2 is reserved for "written, but the verify did not match") ---
    fake = FakeGh({COMMENT: "body"})
    ghsafe._gh = fake
    rc, out, err = run_cli(["set", "--repo", "o/r", "--kind", "pr", "--id", "1"])
    check("a missing required argument exits 1", rc == 1 and "ghsafe:" in err and "--body-file" in err)
    rc, out, err = run_cli(["get", "--repo", "o/r", "--kind", "discussion", "--id", "1"])
    check("an invalid --kind exits 1", rc == 1 and "ghsafe:" in err and "discussion" in err)
    rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", empty_file, "--allow-empty"])
    check("an unknown flag exits 1", rc == 1 and "--allow-empty" in err)
    check("usage errors call gh zero times", not fake.calls)
    rc, out, err = run_cli(["set", "-h"])
    check("-h still exits 0 and prints the options", rc == 0 and "--body-file" in out)
finally:
    ghsafe._gh = real_gh
    for path in made:
        os.remove(path)

# --- the exit code reaches the shell (the file is read before gh is needed) ---
proc = ghsafe.subprocess.run([sys.executable, os.path.abspath(ghsafe.__file__), "set"] + ARGS
                             + ["--body-file", os.path.join(tempfile.gettempdir(), "ghsafe-no-such-dir", "x.md")],
                             stdout=ghsafe.subprocess.PIPE, stderr=ghsafe.subprocess.PIPE)
check("the process exits 1 on a refusal", proc.returncode == 1 and proc.stderr.startswith(b"ghsafe:"))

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


# --- a gh that exits non-zero raises GhError carrying its stderr ---
class _Failed:
    returncode, stdout, stderr = 1, b"", "gh: Not Found \u2014 HTTP 404\n".encode("utf-8")
ghsafe.subprocess.run = lambda *a, **k: _Failed()
try:
    try:
        ghsafe._gh(["api", "repos/o/r/issues/1"])
        check("a non-zero gh exit raises GhError with its stderr", False)
    except ghsafe.GhError as e:
        check("a non-zero gh exit raises GhError with its stderr", "Not Found \u2014 HTTP 404" in str(e))
finally:
    ghsafe.subprocess.run = real_run


# --- gh colours its JSON even into a pipe when one of these is set, and then it cannot be parsed ---
class _Ok:
    returncode, stdout, stderr = 0, b"{}", b""
passed_on = {}
def _record(*a, **k):
    passed_on.update(k["env"] if k.get("env") is not None else os.environ)
    return _Ok()
forced = {"CLICOLOR_FORCE": "1", "GH_FORCE_TTY": "100", "GHSAFE_TEST": "kept"}
os.environ.update(forced)
ghsafe.subprocess.run = _record
try:
    ghsafe._gh(["api", "x"])
    check("gh is started without what forces colour", not {"CLICOLOR_FORCE", "GH_FORCE_TTY"} & set(passed_on))
    check("gh gets the rest of the environment", passed_on.get("GHSAFE_TEST") == "kept" and "PATH" in map(str.upper, passed_on))
finally:
    ghsafe.subprocess.run = real_run
    for name in forced:
        del os.environ[name]

# --- an answer to a POST that cannot be read does not look as if nothing was posted ---
try:
    for answer in (b"\x1b[1;37m{\x1b[m", b"<html>", b"", b"[]", b"{}"):
        ghsafe._gh = lambda args, input_bytes=None: answer
        rc, out, err = run_cli(["post", "--repo", "o/r", "--issue", "7", "--body-file", tmpfile(b"hi\n")])
        check("post with the answer %r says that it was most likely posted" % answer,
              rc == 1 and out == "" and "most likely posted" in err)
finally:
    ghsafe._gh = real_gh
    for path in made:
        if os.path.exists(path):
            os.remove(path)

print()
if fails:
    print("FAILED: " + ", ".join(fails))
    sys.exit(1)
print("ALL %d ghsafe tests passed." % count[0])
